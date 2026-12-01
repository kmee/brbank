"""Sicredi, API Multipag: pagamento de boleto, de tributo e concessionaria com
codigo de barras e de Pix por chave ou por dados bancarios (OAuth2
client_credentials + mTLS).

Sem modulo Odoo de origem. Contrato lido nas referencias e guias do portal
developers.sicredi.com.br (versoes `.md` do indice `llms.txt`, lidas em
01/12/2026): `getting-started-multipag`, as paginas de aprovacao digital e de
situacao de pagamento, os guias de boletos, tributos e Pix e as referencias de
cada rota. Nada rodou contra o banco: `validado_sandbox = False`
(docs/sicredi-pagamento-duvidas.md).

Pontos do contrato:

- Paga um por vez (`LOTE_LOCAL`): nao ha rota de lote. Boleto em
  `POST /v1/pagamentos/boletos`, tributo e concessionaria em
  `POST /v1/pagamentos/tributos/barras`, Pix em `POST /v1/pagamentos/pix/chave` ou
  `/pix/dados-bancarios`. Consulta, cancelamento e comprovante sao por tipo, todos
  pelo `idTransacao` que o adapter gera.
- Nao ha TED nem Pix copia e cola: o Pix por dados bancarios faz o papel da TED.
- `idTransacao` (ate 100) e gerado pelo adapter, estavel para a mesma conta e a
  mesma linha. A documentacao nao diz se o banco recusa um `idTransacao` repetido:
  as chamadas que movem dinheiro saem sem retry automatico.
- O tipo vai junto do id no `id_banco` (`pix:<id>`, `boleto:<id>`,
  `tributo:<id>`), porque o cancelamento do contrato so recebe os ids.
- Aprovacao: os pagamentos iniciados pela API "exigem aprovacao em um canal digital
  (aplicativo ou Internet Banking)" e expiram sem acao ate a data de pagamento. Nao
  ha rota de aprovacao: `LIBERACAO` nao e declarada. Os status de aprovacao
  (AGUARDANDO_APROVACAO, APROVADO, NAO_APROVADO, EXPIRADO) nao aparecem em nenhum
  schema de resposta, so na pagina de aprovacao: o adapter os aceita se vierem no
  `status`.
- O Pix por chave exige o documento do recebedor (`documentoBeneficiario`).
- Corpo de erro sem formato documentado: o motivo sai do texto da resposta.
"""

import asyncio
import json
import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, ClassVar

import httpx

from brbank.auth import OAuth2ClientCredentials
from brbank.erros import ErroBrbank, Indisponivel, NaoSuportado, Validacao
from brbank.pagamento import (
    AdapterPagamento,
    CapacidadePagamento,
    ContaBancaria,
    DestinoPix,
    LotePagamento,
    LoteRegistrado,
    Pagamento,
    PagamentoRegistrado,
    StatusPagamento,
    TipoChavePix,
    TipoPagamento,
    status_lote_local,
)
from brbank.tempo import hoje_brasil
from brbank.transporte import (
    SEM_RETRY,
    LimitadorTaxa,
    PoliticaRetry,
    Transporte,
    contexto_tls,
)

SERVIDOR = "https://mtls-api-parceiro.sicredi.com.br"
URL_PRODUCAO = f"{SERVIDOR}/multipag"
URL_SANDBOX = f"{SERVIDOR}/sb/multipag-pagamento-sandbox"
URL_TOKEN_PRODUCAO = f"{SERVIDOR}/thirdparty/auth/token"
URL_TOKEN_SANDBOX = f"{SERVIDOR}/sb/thirdparty/auth/token"

ESCOPOS = {
    "boleto_escrita": "multipag.boleto.pagar",
    "boleto_consulta": "multipag.boleto.consultar",
    "tributo_escrita": "multipag.tributos.pagar",
    "tributo_consulta": "multipag.tributos.consultar",
    "pix_escrita": "multipag.pix.pagar",
    "pix_consulta": "multipag.pix.consultar",
}
_NAMESPACE_TRANSACAO = uuid.UUID("3d1f6c0e-8b2a-4c7e-9f15-5a0e2b9d7c41")

# Rota, escopo de escrita e de consulta por tipo do id_banco.
ROTAS = {
    "boleto": ("v1/pagamentos/boletos", "boleto_escrita", "boleto_consulta"),
    "tributo": ("v1/pagamentos/tributos/barras", "tributo_escrita", "tributo_consulta"),
    "pix": ("v1/pagamentos/pix", "pix_escrita", "pix_consulta"),
}
TIPO_DA_ROTA = {
    TipoPagamento.BOLETO: "boleto",
    TipoPagamento.GUIA: "tributo",
    TipoPagamento.PIX: "pix",
}

# Enum StatusPagamento das referencias e os status da pagina de aprovacao.
# RECEBIDO e "pagamento recebido para processamento imediato" (data de hoje).
STATUS = {
    "RECEBIDO": StatusPagamento.EM_PROCESSAMENTO,
    "AGENDADO": StatusPagamento.AGENDADO,
    "SUCESSO": StatusPagamento.PAGO,
    "CANCELADO": StatusPagamento.CANCELADO,
    "ERRO": StatusPagamento.REJEITADO,
    "AGUARDANDO_APROVACAO": StatusPagamento.AGUARDANDO_APROVACAO,
    "APROVADO": StatusPagamento.EM_PROCESSAMENTO,
    "NAO_APROVADO": StatusPagamento.CANCELADO,
    "EXPIRADO": StatusPagamento.EXPIRADO,
}

MOTIVO_NAO_ENVIADO = "NAO_ENVIADO"
MOTIVO_SEM_RESPOSTA = "SEM_RESPOSTA"


@dataclass
class SicrediPagamentoConfig:
    conta: str
    client_id: str
    client_secret: str = field(repr=False)
    # Cooperativa (4 digitos), conta e CNPJ ou CPF do associado: vao em todo corpo
    # e nos cabecalhos x-cooperativa, x-conta e x-documento das consultas.
    agencia: str
    conta_corrente: str
    documento_pagador: str
    digito_conta: str | None = None
    # O exemplo da documentacao manda `conta` "000001", sem dizer se leva o digito.
    conta_com_digito: bool = False
    ambiente: str = "producao"
    certificado_pem: bytes | None = field(default=None, repr=False)
    chave_pem: bytes | None = field(default=None, repr=False)
    # A Multipag nao publica limite de TPS.
    requisicoes_por_segundo: float | None = 2.0

    def __post_init__(self) -> None:
        if self.ambiente not in ("producao", "sandbox"):
            raise Validacao(f"ambiente Sicredi invalido: {self.ambiente!r}")
        cooperativa = "".join(c for c in self.agencia if c.isdigit())
        if not cooperativa or len(cooperativa) > 4:
            raise Validacao("Sicredi: cooperativa (agencia) deve ter ate 4 digitos")
        self.agencia = cooperativa.zfill(4)
        self.conta_corrente = "".join(c for c in self.conta_corrente if c.isdigit())
        if not self.conta_corrente:
            raise Validacao("Sicredi: conta corrente do associado obrigatoria")
        self.documento_pagador = "".join(
            c for c in self.documento_pagador if c.isalnum()
        ).upper()
        if len(self.documento_pagador) not in (11, 14):
            raise Validacao("Sicredi: documento do associado deve ser CPF ou CNPJ")
        if self.conta_com_digito and not self.digito_conta:
            raise Validacao("Sicredi: conta_com_digito exige o digito da conta")

    @property
    def url_base(self) -> str:
        return URL_SANDBOX if self.ambiente == "sandbox" else URL_PRODUCAO

    @property
    def url_token(self) -> str:
        return URL_TOKEN_SANDBOX if self.ambiente == "sandbox" else URL_TOKEN_PRODUCAO

    @property
    def conta_associado(self) -> str:
        if self.conta_com_digito:
            return self.conta_corrente + str(self.digito_conta).upper()
        return self.conta_corrente


class _Incerto(Exception):
    """Pagamento enviado sem resposta legivel: pode ter sido executado."""

    def __init__(self, id_banco: str | None = None) -> None:
        super().__init__("pagamento sem resposta")
        self.id_banco = id_banco


def _dinheiro(valor: Any) -> Decimal | None:
    if valor is None or valor == "":
        return None
    try:
        return Decimal(str(valor)).quantize(Decimal("0.01"))
    except InvalidOperation as exc:
        raise Validacao("valor monetario ilegivel na resposta do Sicredi") from exc


def _data(valor: Any) -> date | None:
    if not valor or not isinstance(valor, str):
        return None
    try:
        return date.fromisoformat(valor[:10])
    except ValueError:
        return None


def _digitos(valor: str | None) -> str:
    return "".join(c for c in (valor or "") if c.isdigit())


def _motivos_do_erro(erro: ErroBrbank) -> tuple[str, ...]:
    """O corpo do erro nao tem formato documentado: vai o texto da resposta (ja
    mascarado pelo erro), curto, depois da mensagem."""
    bruto = erro.resposta_bruta
    if isinstance(bruto, dict | list):
        bruto = json.dumps(bruto, ensure_ascii=False)
    texto = " ".join(str(bruto or "").split())[:200]
    if texto and texto not in erro.mensagem:
        return (erro.mensagem, texto)
    return (erro.mensagem,)


class SicrediPagamentoAdapter(AdapterPagamento):
    banco: ClassVar[str] = "sicredi"
    capacidades_pagamento: ClassVar[CapacidadePagamento] = (
        CapacidadePagamento.PIX
        | CapacidadePagamento.BOLETO
        | CapacidadePagamento.GUIA
        | CapacidadePagamento.RESERVA_NUMERO
        | CapacidadePagamento.LOTE_LOCAL
        | CapacidadePagamento.CANCELAMENTO
    )
    validado_sandbox: ClassVar[bool] = False

    def __init__(
        self,
        config: SicrediPagamentoConfig,
        *,
        client: httpx.AsyncClient | None = None,
        retry: PoliticaRetry | None = None,
        dormir: Callable[[float], Awaitable[Any]] = asyncio.sleep,
        hoje: Callable[[], date] = hoje_brasil,
    ) -> None:
        self._config = config
        self._hoje = hoje
        contexto = None
        if client is None and config.certificado_pem:
            contexto = contexto_tls(config.certificado_pem, config.chave_pem)
        if client is None and contexto is None:
            raise Validacao(
                "Sicredi Multipag exige certificado mTLS (tambem no sandbox)"
            )
        autenticador = OAuth2ClientCredentials(
            dormir=dormir,
            conta=config.conta,
            url_token=config.url_token,
            client_id=config.client_id,
            client_secret=config.client_secret,
            escopos=ESCOPOS,
        )
        self._transporte = Transporte(
            banco=self.banco,
            conta=config.conta,
            base_url=config.url_base,
            client=client,
            ssl_context=contexto,
            autenticador=autenticador,
            limitador=LimitadorTaxa(config.requisicoes_por_segundo, dormir=dormir),
            retry=retry,
            dormir=dormir,
        )

    async def aclose(self) -> None:
        await self._transporte.aclose()

    # -- chamadas ------------------------------------------------------------

    def _cabecalhos_associado(self) -> dict[str, str]:
        return {
            "x-conta": self._config.conta_associado,
            "x-cooperativa": self._config.agencia,
            "x-documento": self._config.documento_pagador,
        }

    def _associado(self) -> dict[str, str]:
        return {
            "conta": self._config.conta_associado,
            "cooperativa": self._config.agencia,
            "documento": self._config.documento_pagador,
        }

    async def _objeto(
        self,
        metodo: str,
        caminho: str,
        operacao: str,
        escopo: str,
        json: Any = None,
        *,
        cabecalhos: Mapping[str, str] | None = None,
        sem_retry: bool = False,
    ) -> dict[str, Any]:
        resposta = await self._transporte.requisitar(
            metodo,
            caminho,
            operacao=operacao,
            escopo=escopo,
            json=json,
            cabecalhos=cabecalhos,
            retry=SEM_RETRY if sem_retry else None,
        )
        if not resposta.content:
            return {}
        try:
            dados = resposta.json()
        except ValueError as exc:
            raise Validacao(
                "resposta do Sicredi nao e JSON", status_http=resposta.status_code
            ) from exc
        if not isinstance(dados, dict):
            raise Validacao("resposta do Sicredi fora do formato")
        return dados

    def id_transacao(self, pagamento: Pagamento) -> str:
        """`idTransacao`: estavel para a mesma conta e linha (32 hexadecimais)."""
        nome = f"{self._config.conta}:{pagamento.chave_idempotencia}"
        return uuid.uuid5(_NAMESPACE_TRANSACAO, nome).hex

    @staticmethod
    def _separar(id_banco: str) -> tuple[str, str]:
        tipo, _, id_transacao = (id_banco or "").partition(":")
        if tipo not in ROTAS or not id_transacao:
            raise Validacao(f"sicredi: id de pagamento fora do formato {id_banco!r}")
        return tipo, id_transacao

    # -- montagem --------------------------------------------------------------

    def _data_pagamento(self, dia: date) -> str:
        if dia < self._hoje():
            raise Validacao("sicredi: data de pagamento no passado")
        return dia.isoformat()

    @staticmethod
    def _chave(destino: DestinoPix) -> str:
        """Formato da `chavePix` do contrato: telefone +55DDDnumero, e-mail em
        minusculas, aleatoria com tracos, CPF ou CNPJ so com numeros."""
        assert destino.chave is not None and destino.tipo_chave is not None
        chave = destino.chave.strip()
        tipo = destino.tipo_chave
        if tipo is TipoChavePix.TELEFONE:
            digitos = _digitos(chave)
            if len(digitos) in (10, 11):
                digitos = "55" + digitos
            if not (digitos.startswith("55") and len(digitos) in (12, 13)):
                raise Validacao("chave Pix de telefone deve ter DDD e numero")
            return "+" + digitos
        if tipo is TipoChavePix.DOCUMENTO:
            documento = "".join(c for c in chave if c.isalnum()).upper()
            if len(documento) not in (11, 14):
                raise Validacao("chave Pix de documento deve ser CPF ou CNPJ")
            return documento
        if tipo is TipoChavePix.EMAIL:
            return chave.lower()
        if tipo is TipoChavePix.ALEATORIA:
            hexa = chave.replace("-", "").lower()
            if len(hexa) != 32:
                raise Validacao("chave Pix aleatoria deve ter 32 hexadecimais")
            return f"{hexa[:8]}-{hexa[8:12]}-{hexa[12:16]}-{hexa[16:20]}-{hexa[20:]}"
        return chave

    @staticmethod
    def _documento_destino(destino: DestinoPix) -> str:
        documento = "".join(c for c in (destino.documento or "") if c.isalnum())
        if len(documento) not in (11, 14):
            raise Validacao(
                "sicredi: o Pix exige o CPF ou CNPJ do recebedor "
                "(documentoBeneficiario)"
            )
        return documento.upper()

    def _comum(self, p: Pagamento) -> dict[str, Any]:
        corpo: dict[str, Any] = {
            **self._associado(),
            "dataPagamento": self._data_pagamento(p.data),
            # A API exige numero JSON; a conversao fica restrita a fronteira.
            "valorPagamento": float(p.valor),
            "identificadorPagamentoAssociado": (p.descricao or p.chave_idempotencia)[
                :100
            ],
            "idTransacao": self.id_transacao(p),
        }
        return corpo

    def _corpo_pix(self, p: Pagamento) -> tuple[str, dict[str, Any]]:
        destino = p.pix
        assert destino is not None
        corpo = self._comum(p)
        corpo["documentoBeneficiario"] = self._documento_destino(destino)
        if destino.nome:
            corpo["nomeBeneficiario"] = destino.nome[:100]
        if p.descricao:
            corpo["mensagemPix"] = p.descricao[:140]
        if destino.chave is not None:
            corpo["chavePix"] = self._chave(destino)
            return "v1/pagamentos/pix/chave", corpo
        conta = destino.conta
        assert conta is not None
        if not conta.ispb:
            raise Validacao("sicredi: Pix por dados bancarios exige o ISPB do destino")
        if not destino.nome:
            raise Validacao(
                "sicredi: Pix por dados bancarios exige o nome do recebedor"
            )
        if len(conta.agencia) > 4:
            raise Validacao("sicredi: agencia do recebedor com mais de 4 digitos")
        corpo.update(
            {
                "agenciaBeneficiario": conta.agencia,
                "ispbBeneficiario": conta.ispb.zfill(8),
                "contaBeneficiario": conta.conta + conta.digito.upper(),
                "tipoContaBeneficiario": "POUPANCA" if conta.poupanca else "CORRENTE",
            }
        )
        return "v1/pagamentos/pix/dados-bancarios", corpo

    def _corpo_barras(self, p: Pagamento) -> tuple[str, dict[str, Any]]:
        assert p.codigo_barras is not None
        corpo = self._comum(p)
        corpo["codigoBarra"] = p.codigo_barras
        if p.tipo is TipoPagamento.BOLETO:
            documento = _digitos(p.beneficiario_documento)
            # Valida o beneficiario do boleto, nao o beneficiario final.
            if len(documento) in (11, 14):
                corpo["cpfCnpjBeneficiario"] = documento
            return "v1/pagamentos/boletos", corpo
        return "v1/pagamentos/tributos/barras", corpo

    # -- leitura ---------------------------------------------------------------

    @staticmethod
    def _traduzir(bruto: Any, dados: Any) -> StatusPagamento:
        texto = str(bruto or "").upper()
        if texto not in STATUS:
            raise Validacao(
                f"sicredi: status de pagamento nao mapeado {bruto!r}",
                resposta_bruta=dados,
            )
        return STATUS[texto]

    def _registrado(
        self, tipo: str, dados: dict[str, Any], p: Pagamento | None = None
    ) -> PagamentoRegistrado:
        id_transacao = dados.get("idTransacao")
        if not id_transacao:
            raise Validacao("sicredi: resposta sem idTransacao", resposta_bruta=dados)
        return PagamentoRegistrado(
            banco=self.banco,
            id_banco=f"{tipo}:{id_transacao}",
            status=self._traduzir(dados.get("status"), dados),
            chave_idempotencia=p.chave_idempotencia if p else None,
            valor=_dinheiro(dados.get("valorPagamento")) or (p.valor if p else None),
            data=_data(dados.get("dataPagamento")) or (p.data if p else None),
            autenticacao=dados.get("endToEnd") or None,
            resposta_bruta=dados,
        )

    def _recusado(self, p: Pagamento, motivos: tuple[str, ...]) -> PagamentoRegistrado:
        return PagamentoRegistrado(
            banco=self.banco,
            id_banco="",
            status=StatusPagamento.RECUSADO,
            chave_idempotencia=p.chave_idempotencia,
            valor=p.valor,
            data=p.data,
            motivos=motivos,
        )

    # -- operacoes -------------------------------------------------------------

    async def _pagar(self, p: Pagamento) -> PagamentoRegistrado:
        tipo = TIPO_DA_ROTA.get(p.tipo)
        if tipo is None:
            raise NaoSuportado(f"sicredi: pagamento {p.tipo.value} nao suportado")
        if tipo == "pix":
            caminho, corpo = self._corpo_pix(p)
        else:
            caminho, corpo = self._corpo_barras(p)
        id_banco = f"{tipo}:{corpo['idTransacao']}"
        try:
            dados = await self._objeto(
                "POST", caminho, "pagar", ROTAS[tipo][1], corpo, sem_retry=True
            )
        except Indisponivel as exc:
            # O id e nosso: da para consultar mesmo sem resposta.
            raise _Incerto(id_banco) from exc
        # 2xx: o banco aceitou. Resposta ilegivel vira INDETERMINADO, nunca RECUSADO.
        try:
            return self._registrado(tipo, dados, p)
        except Validacao as exc:
            raise _Incerto(id_banco) from exc

    async def reservar_numero_lote(self) -> str:
        """Numero local: os pagamentos vao um a um."""
        return uuid.uuid4().hex

    async def pagar_lote(self, lote: LotePagamento) -> LoteRegistrado:
        """Envia linha a linha. Recusa de uma linha nao para as outras; linha sem
        resposta (INDETERMINADO) para o envio e as seguintes voltam RECUSADO com
        motivo NAO_ENVIADO."""
        self.exigir_pagamento(CapacidadePagamento[lote.tipo.value])
        numero = lote.numero or await self.reservar_numero_lote()
        linhas: list[PagamentoRegistrado] = []
        parou = False
        for p in lote.pagamentos:
            if parou:
                linhas.append(self._recusado(p, (MOTIVO_NAO_ENVIADO,)))
                continue
            try:
                linhas.append(await self._pagar(p))
            except _Incerto as exc:
                parou = True
                linhas.append(
                    PagamentoRegistrado(
                        banco=self.banco,
                        id_banco=exc.id_banco or "",
                        status=StatusPagamento.INDETERMINADO,
                        chave_idempotencia=p.chave_idempotencia,
                        valor=p.valor,
                        data=p.data,
                        motivos=(MOTIVO_SEM_RESPOSTA,),
                    )
                )
            except ErroBrbank as exc:
                linhas.append(self._recusado(p, _motivos_do_erro(exc)))
        pagamentos = tuple(linhas)
        return LoteRegistrado(
            banco=self.banco,
            id_banco=numero,
            tipo=lote.tipo,
            status=status_lote_local(pagamentos),
            pagamentos=pagamentos,
        )

    async def consultar_lote(
        self, id_banco: str, tipo: TipoPagamento
    ) -> LoteRegistrado:
        raise NaoSuportado(
            "sicredi: o lote e local (LOTE_LOCAL); consulte cada pagamento"
        )

    async def consultar_pagamento(
        self, id_banco: str, tipo: TipoPagamento
    ) -> PagamentoRegistrado:
        rota, id_transacao = self._separar(id_banco)
        caminho, _escrita, consulta = ROTAS[rota]
        dados = await self._objeto(
            "GET",
            f"{caminho}/{id_transacao}",
            "consultar_pagamento",
            consulta,
            cabecalhos=self._cabecalhos_associado(),
        )
        return self._registrado(rota, dados)

    async def cancelar_pagamentos(
        self, conta_debito: ContaBancaria, ids_banco: tuple[str, ...]
    ) -> None:
        """Cancela pagamentos ainda nao efetivados
        (`PATCH /v1/pagamentos/<tipo>/cancelamentos`)."""
        if not ids_banco:
            raise Validacao("nada para cancelar")
        for id_banco in ids_banco:
            rota, id_transacao = self._separar(id_banco)
            caminho, escrita, _consulta = ROTAS[rota]
            await self._objeto(
                "PATCH",
                f"{caminho}/cancelamentos",
                "cancelar",
                escrita,
                {**self._associado(), "idTransacao": id_transacao},
            )

    async def comprovante(self, id_banco: str) -> bytes:
        """Comprovante em PDF, so de pagamento efetivado (SUCESSO)."""
        rota, id_transacao = self._separar(id_banco)
        caminho, _escrita, consulta = ROTAS[rota]
        resposta = await self._transporte.requisitar(
            "GET",
            f"{caminho}/{id_transacao}/comprovantes",
            operacao="comprovante",
            escopo=consulta,
            cabecalhos={**self._cabecalhos_associado(), "Accept": "application/pdf"},
        )
        return resposta.content


__all__ = [
    "ESCOPOS",
    "URL_PRODUCAO",
    "URL_SANDBOX",
    "SicrediPagamentoAdapter",
    "SicrediPagamentoConfig",
]
