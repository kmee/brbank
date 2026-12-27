"""Banco Inter, saldo e extrato da Banking v2 (OAuth2 client_credentials + mTLS).

Sem modulo Odoo de origem. Contrato lido no OpenAPI oficial do portal
developers.inter.co (`redocusaurus/swagger-banking-yaml.yaml`, lido em
05/12/2026): `GET /banking/v2/extrato/completo` e `GET /banking/v2/saldo`,
escopo `extrato.read`. Lido na producao em 27/12/2026, com uma conta de pouco
movimento. O sandbox nao foi usado: `validado_sandbox = False`.

Pontos do contrato:

- mTLS no token e em toda chamada, inclusive no sandbox. Token em
  `POST {host}/oauth/v2/token` (formulario, `client_credentials`), 60 minutos.
- A conta e a do certificado. `x-conta-corrente` so vai quando a integracao tem
  mais de uma conta (digitos com DV, sem zero a esquerda).
- Extrato enriquecido, paginacao tradicional (`pagina` comeca em 0,
  `tamanhoPagina` aqui 100, teto da API 10000). `ultimaPagina` false pede a
  proxima. O periodo maximo e 90 dias. O id da transacao vai em `id_transacao`;
  `id_lancamento` e hash dos campos estaveis, como no BB.
- Saldo e outra rota (`GET /saldo`). Na primeira pagina o adapter consulta o
  saldo do dia anterior a `desde` (ANTERIOR) e o de `ate` (FINAL), os dois pelo
  campo `disponivel`.
  `dataReferencia` (dia nao util) substitui a data pedida quando o banco a manda.
  Em dia nao util o valor ja traz o movimento do fim de semana, com a data do
  ultimo dia util: o saldo so fecha com os lancamentos se o periodo comecar logo
  depois de um dia util.
- Bloqueios e limite so vem no saldo sem `dataSaldo`: `consultar_posicao`.
"""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, ClassVar
from urllib.parse import urlencode

import httpx

from brbank.auth import OAuth2ClientCredentials
from brbank.erros import Validacao
from brbank.extrato import (
    AdapterExtrato,
    CapacidadeExtrato,
    LancamentoExtrato,
    PaginaExtrato,
    PosicaoConta,
    SaldoExtrato,
    Sinal,
    TipoSaldo,
    id_estavel,
)
from brbank.pagamento import ContaBancaria
from brbank.transporte import LimitadorTaxa, PoliticaRetry, Transporte, contexto_tls

URL_PRODUCAO = "https://cdpj.partners.bancointer.com.br"
URL_SANDBOX = "https://cdpj-sandbox.partners.uatinter.co"
PREFIXO = "banking/v2"
ESCOPO = "extrato"
ESCOPO_OAUTH = "extrato.read"
TAMANHO_PAGINA = 100
PERIODO_MAXIMO_DIAS = 90
_CENTAVO = Decimal("0.01")
_BLOQUEIOS = ("bloqueadoCheque", "bloqueadoJudicialmente", "bloqueadoAdministrativo")
# Campos que o Inter nao muda depois de lancar: base do id do lancamento.
_CAMPOS_ESTAVEIS = (
    "dataTransacao",
    "dataInclusao",
    "tipoTransacao",
    "tipoOperacao",
    "valor",
    "titulo",
    "descricao",
    "numeroDocumento",
)


@dataclass
class InterExtratoConfig:
    conta: str
    client_id: str
    client_secret: str = field(repr=False)
    # `x-conta-corrente`: so quando a integracao tem mais de uma conta.
    conta_corrente: str | None = None
    ambiente: str = "producao"
    certificado_pem: bytes | None = field(default=None, repr=False)
    chave_pem: bytes | None = field(default=None, repr=False)
    # A Banking limita extrato e saldo a 10 chamadas por minuto.
    requisicoes_por_segundo: float | None = 10 / 60

    def __post_init__(self) -> None:
        if self.ambiente not in ("producao", "sandbox"):
            raise Validacao(f"ambiente Inter invalido: {self.ambiente!r}")
        if self.conta_corrente is not None and not (
            self.conta_corrente.isdigit() and not self.conta_corrente.startswith("0")
        ):
            raise Validacao("conta_corrente: so digitos com o DV, sem zero a esquerda")

    @property
    def url_base(self) -> str:
        return URL_SANDBOX if self.ambiente == "sandbox" else URL_PRODUCAO


def _decimal(valor: Any) -> Decimal:
    if isinstance(valor, bool) or valor is None or valor == "":
        raise Validacao("valor ilegivel no extrato do Inter")
    try:
        if isinstance(valor, Decimal):
            bruto = valor
        elif isinstance(valor, int):
            bruto = Decimal(valor)
        else:
            bruto = Decimal(str(valor).strip().replace(",", "."))
    except (InvalidOperation, ValueError) as exc:
        raise Validacao("valor ilegivel no extrato do Inter") from exc
    return bruto.quantize(_CENTAVO, rounding=ROUND_HALF_UP)


def _texto(valor: Any) -> str | None:
    if valor is None:
        return None
    texto = str(valor).strip()
    return texto or None


def _data_texto(valor: Any) -> date | None:
    if not valor or not isinstance(valor, str):
        return None
    texto = valor.strip()
    try:
        if "/" in texto[:10]:
            dia, mes, ano = texto[:10].split("/")
            return date(int(ano), int(mes), int(dia))
        return date.fromisoformat(texto[:10])
    except ValueError:
        return None


def _momento(valor: Any) -> datetime | None:
    """Data e hora, ate o segundo; None quando o banco manda so a data."""
    texto = str(valor or "").strip()[:19]
    try:
        return datetime.fromisoformat(texto) if len(texto) == 19 else None
    except ValueError:
        return None


def _numero_conta(conta: ContaBancaria) -> str | None:
    if not conta.digito.isdigit():
        return None
    return str(int(conta.conta + conta.digito))


class InterExtratoAdapter(AdapterExtrato):
    banco: ClassVar[str] = "inter"
    dias_por_consulta: ClassVar[int | None] = PERIODO_MAXIMO_DIAS
    capacidades_extrato: ClassVar[CapacidadeExtrato] = (
        CapacidadeExtrato.LANCAMENTOS
        | CapacidadeExtrato.SALDO
        | CapacidadeExtrato.POSICAO
    )
    validado_sandbox: ClassVar[bool] = False

    def __init__(
        self,
        config: InterExtratoConfig,
        *,
        client: httpx.AsyncClient | None = None,
        retry: PoliticaRetry | None = None,
        dormir: Callable[[float], Awaitable[Any]] = asyncio.sleep,
    ) -> None:
        self._config = config
        ssl_context = None
        if client is None and config.certificado_pem:
            ssl_context = contexto_tls(config.certificado_pem, config.chave_pem)
        if client is None and ssl_context is None:
            raise Validacao("Inter exige certificado mTLS (tambem no sandbox)")
        auth = OAuth2ClientCredentials(
            dormir=dormir,
            conta=config.conta,
            url_token=f"{config.url_base}/oauth/v2/token",
            client_id=config.client_id,
            client_secret=config.client_secret,
            escopos={ESCOPO: ESCOPO_OAUTH},
        )
        self._transporte = Transporte(
            banco=self.banco,
            conta=config.conta,
            base_url=f"{config.url_base}/{PREFIXO}",
            client=client,
            ssl_context=ssl_context,
            autenticador=auth,
            limitador=LimitadorTaxa(config.requisicoes_por_segundo, dormir=dormir),
            retry=retry,
            dormir=dormir,
        )

    async def aclose(self) -> None:
        await self._transporte.aclose()

    def _cabecalhos(self, conta: ContaBancaria) -> dict[str, str]:
        configurada = self._config.conta_corrente
        if not configurada:
            return {}
        numero = _numero_conta(conta)
        if numero and numero != configurada:
            raise Validacao("conta pedida difere da conta_corrente da integracao Inter")
        return {"x-conta-corrente": configurada}

    async def _json(
        self, caminho: str, operacao: str, cabecalhos: dict[str, str]
    ) -> dict[str, Any]:
        resp = await self._transporte.requisitar(
            "GET",
            caminho,
            operacao=operacao,
            escopo=ESCOPO,
            cabecalhos=cabecalhos,
        )
        try:
            dados = resp.json()
        except ValueError as exc:
            raise Validacao(
                "resposta do Inter nao e JSON", status_http=resp.status_code
            ) from exc
        if not isinstance(dados, dict):
            raise Validacao(
                "resposta do Inter nao e objeto", status_http=resp.status_code
            )
        return dados

    async def listar_lancamentos(
        self,
        conta: ContaBancaria,
        desde: date,
        ate: date,
        cursor: str | None = None,
    ) -> PaginaExtrato:
        if desde > ate:
            raise Validacao("periodo do extrato invertido")
        if (ate - desde).days > PERIODO_MAXIMO_DIAS:
            raise Validacao(
                f"Inter limita o extrato a {PERIODO_MAXIMO_DIAS} dias por consulta"
            )
        pagina = cursor or "0"
        if not pagina.isdigit():
            raise Validacao("cursor do extrato Inter e o numero da pagina")
        cabecalhos = self._cabecalhos(conta)
        consulta = urlencode(
            {
                "dataInicio": desde.isoformat(),
                "dataFim": ate.isoformat(),
                "pagina": pagina,
                "tamanhoPagina": TAMANHO_PAGINA,
            }
        )
        dados = await self._json(f"extrato/completo?{consulta}", "extrato", cabecalhos)
        # Le o extrato antes do saldo: lancamento ilegivel nao dispara outra rota.
        pagina_extrato = self._pagina(dados, int(pagina), ())
        saldos: tuple[SaldoExtrato, ...] = ()
        if cursor is None:
            saldos = await self._saldos(desde, ate, cabecalhos)
        return pagina_extrato.model_copy(update={"saldos": saldos})

    async def _saldos(
        self, desde: date, ate: date, cabecalhos: dict[str, str]
    ) -> tuple[SaldoExtrato, ...]:
        anterior = await self._saldo(
            desde - timedelta(days=1), TipoSaldo.ANTERIOR, cabecalhos
        )
        final = await self._saldo(ate, TipoSaldo.FINAL, cabecalhos)
        return (anterior, final)

    async def _saldo(
        self, dia: date, tipo: TipoSaldo, cabecalhos: dict[str, str]
    ) -> SaldoExtrato:
        consulta = urlencode({"dataSaldo": dia.isoformat()})
        dados = await self._json(f"saldo?{consulta}", "saldo", cabecalhos)
        if "disponivel" not in dados:
            raise Validacao("saldo do Inter sem disponivel", resposta_bruta=dados)
        data = _data_texto(dados.get("dataReferencia")) or dia
        return SaldoExtrato(
            data=data, tipo=tipo, valor=_decimal(dados.get("disponivel"))
        )

    async def consultar_posicao(self, conta: ContaBancaria) -> PosicaoConta:
        dados = await self._json("saldo", "saldo", self._cabecalhos(conta))
        if "disponivel" not in dados:
            raise Validacao("saldo do Inter sem disponivel", resposta_bruta=dados)
        valores = {
            campo: _decimal(dados[campo])
            for campo in (*_BLOQUEIOS, "limite")
            if dados.get(campo) not in (None, "")
        }
        bloqueios = [valores[campo] for campo in _BLOQUEIOS if campo in valores]
        return PosicaoConta(
            disponivel=_decimal(dados["disponivel"]),
            bloqueado=sum(bloqueios, Decimal(0)) if bloqueios else None,
            bloqueado_judicial=valores.get("bloqueadoJudicialmente"),
            limite=valores.get("limite"),
        )

    def _pagina(
        self, dados: dict[str, Any], pagina: int, saldos: tuple[SaldoExtrato, ...]
    ) -> PaginaExtrato:
        lancamentos = []
        for linha in dados.get("transacoes") or []:
            if isinstance(linha, dict):
                lancamentos.append(self._lancamento(linha))
        proxima = None
        # Sem movimento, o Inter responde zero paginas com `ultimaPagina` false:
        # pagina vazia encerra, senao a leitura nao termina.
        if lancamentos and dados.get("ultimaPagina") is False:
            proxima = str(pagina + 1)
        return PaginaExtrato(
            lancamentos=tuple(lancamentos),
            saldos=saldos,
            cursor_proximo=proxima,
        )

    def _lancamento(self, linha: dict[str, Any]) -> LancamentoExtrato:
        sinal_bruto = str(linha.get("tipoOperacao") or "").upper()
        if sinal_bruto not in ("C", "D"):
            raise Validacao("lancamento do Inter sem sinal C/D", resposta_bruta=linha)
        if linha.get("valor") in (None, ""):
            raise Validacao("lancamento do Inter sem valor", resposta_bruta=linha)
        valor = abs(_decimal(linha.get("valor")))
        if not valor:
            raise Validacao("lancamento do Inter sem valor", resposta_bruta=linha)
        data = _data_texto(linha.get("dataTransacao")) or _data_texto(
            linha.get("dataInclusao")
        )
        if data is None:
            raise Validacao("lancamento do Inter sem data", resposta_bruta=linha)
        titulo = _texto(linha.get("titulo"))
        descricao = _texto(linha.get("descricao"))
        bruto_detalhe = linha.get("detalhes")
        detalhes = bruto_detalhe if isinstance(bruto_detalhe, dict) else {}
        texto = (
            titulo or descricao or _texto(linha.get("tipoTransacao")) or "lancamento"
        )
        extra = descricao if titulo and descricao and descricao != titulo else None
        lado = "Pagador" if sinal_bruto == "C" else "Recebedor"
        return LancamentoExtrato(
            banco=self.banco,
            id_lancamento=id_estavel(linha, _CAMPOS_ESTAVEIS, "valor", valor),
            id_transacao=_texto(linha.get("idTransacao")),
            data=data,
            valor=valor,
            sinal=Sinal(sinal_bruto),
            descricao=texto,
            historico=_texto(linha.get("tipoTransacao")),
            documento=_texto(linha.get("numeroDocumento")),
            complemento=extra,
            identificador=_texto(detalhes.get("endToEndId"))
            or _texto(detalhes.get("codBarras")),
            momento=_momento(linha.get("dataInclusao")),
            contrapartida_nome=_texto(detalhes.get(f"nome{lado}"))
            or _texto(detalhes.get("nomeDestinatario")),
            contrapartida_documento=_contraparte_documento(detalhes, sinal_bruto),
            contrapartida_banco=_texto(detalhes.get(f"nomeEmpresa{lado}"))
            or _texto(detalhes.get("empresaEmissora")),
            contrapartida_agencia=_contraparte_campo(detalhes, sinal_bruto, "agencia"),
            contrapartida_conta=_contraparte_campo(detalhes, sinal_bruto, "conta"),
            resposta_bruta=linha,
        )


def _contraparte_documento(detalhes: dict[str, Any], sinal: str) -> str | None:
    if sinal == "C":
        return _texto(detalhes.get("cpfCnpjPagador")) or _texto(detalhes.get("cpfCnpj"))
    return _texto(detalhes.get("cpfCnpjRecebedor")) or _texto(detalhes.get("cpfCnpj"))


def _contraparte_campo(detalhes: dict[str, Any], sinal: str, qual: str) -> str | None:
    if qual == "agencia":
        chaves = (
            ("agenciaPagador", "agencia")
            if sinal == "C"
            else (
                "agenciaRecebedor",
                "agencia",
            )
        )
    else:
        chaves = (
            ("contaBancariaPagador", "contaBancaria")
            if sinal == "C"
            else ("contaBancariaRecebedor", "contaBancaria")
        )
    for chave in chaves:
        texto = _texto(detalhes.get(chave))
        if texto:
            return texto
    return None
