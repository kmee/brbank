"""Sicredi, API Multipag: consulta dos boletos DDA em aberto (OAuth2
client_credentials + mTLS).

Contrato lido em 28/12/2026 no portal developers.sicredi.com.br, no guia `dda` e na
referencia `consultarboletosporpagadoreletronico`. O banco avisa que a consulta esta
em fase de piloto. Nada rodou contra o banco: `validado_sandbox = False`
(docs/sicredi-dda-duvidas.md).

Pontos do contrato:

- So lista boletos em aberto (`so_abertos`): o que some foi pago ou cancelado.
- O filtro e por vencimento, com no maximo 30 dias por consulta e 100 itens por
  pagina: o periodo inteiro e lido em blocos, e o cursor guarda onde parou.
- A lista pode mudar entre duas paginas. Cada pagina repete o ultimo item da
  anterior: se ele nao voltar, algum boleto pode ter sido pulado (`instavel`).
- A conta precisa estar cadastrada como Pagador Eletronico pelo canal do banco: nao
  ha rota de ativacao. Tambem nao ha webhook de DDA.
- Juros, multa e desconto vem como regra (codigo e percentual), nao como valor do
  dia: ficam so na resposta guardada.
"""

import asyncio
import ssl
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, ClassVar
from urllib.parse import urlencode

import httpx
from pydantic import ValidationError

from brbank.adapters.sicredi_pagamento import (
    SERVIDOR,
    URL_PRODUCAO,
    SicrediPagamentoConfig,
    _motivos_do_erro,
)
from brbank.auth import OAuth2ClientCredentials
from brbank.dda import (
    AdapterDda,
    CapacidadeDda,
    DebitoDda,
    PaginaDebitos,
    codigo_barras_da_linha,
    hash_corpo,
)
from brbank.erros import ErroBrbank, Validacao
from brbank.mascara import MASCARA
from brbank.tempo import hoje_brasil
from brbank.transporte import (
    LimitadorTaxa,
    PoliticaRetry,
    Transporte,
    contexto_tls,
)

# O sandbox do DDA nao e o do pagamento (`/sb/multipag-pagamento-sandbox`).
URL_SANDBOX_DDA = f"{SERVIDOR}/sb/multipag-sandbox"
ROTA = "v1/dda/boletos"
ESCOPOS = {"dda_consulta": "multipag.dda.consultar"}
ITENS_POR_PAGINA = 100
DIAS_POR_CONSULTA = 30
# Os exemplos trazem 19 digitos em `numeroDocumento`: um codigo do banco, nao o
# numero da nota que o financeiro compara com a conta.
MAXIMO_NUMERO_DOCUMENTO = 15
# Campos do boleto que `mascarar` nao reconhece pelo nome.
_CAMPOS_PESSOAIS = frozenset(
    {
        "cpfCnpjPagador",
        "nomeBeneficiario",
        "cpfCnpjBeneficiario",
        "nomeBeneficiarioFinal",
        "cpfCnpjBeneficiarioFinal",
        "codigoBarras",
        "linhaDigitavel",
    }
)


@dataclass
class SicrediDdaConfig(SicrediPagamentoConfig):
    # Vencimentos que a consulta cobre, contados de hoje.
    dias_vencidos: int = 60
    dias_a_frente: int = 180

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.dias_vencidos < 0 or self.dias_a_frente < 0:
            raise Validacao("Sicredi DDA: o periodo da consulta nao pode ser negativo")

    @property
    def url_base(self) -> str:
        return URL_SANDBOX_DDA if self.ambiente == "sandbox" else URL_PRODUCAO


def _so_alfanumerico(valor: Any) -> str:
    return "".join(c for c in str(valor or "") if c.isalnum()).upper()


def _data(valor: Any) -> date | None:
    try:
        return date.fromisoformat(str(valor or "")[:10])
    except ValueError:
        return None


def _marca(titulo: Any) -> str:
    """Identifica um item no cursor sem expor a linha digitavel."""
    linha = titulo.get("linhaDigitavel") if isinstance(titulo, dict) else titulo
    return hash_corpo(linha)[:12]


def _montar_cursor(inicio: date, item: int, total: int, marca: str) -> str:
    return f"{inicio.isoformat()}/{item}/{total}/{marca}"


def _ler_cursor(cursor: str) -> tuple[date, int, int, str]:
    """Inicio do bloco, item inicial, total ja visto e marca do item repetido (0 e
    vazio no comeco do bloco)."""
    try:
        inicio, item, total, marca = cursor.split("/")
        lido = date.fromisoformat(inicio), int(item), int(total), marca
    except ValueError as exc:
        raise Validacao("sicredi: cursor de DDA fora do formato") from exc
    if lido[1] < 1 or lido[2] < 0:
        raise Validacao("sicredi: cursor de DDA fora do formato")
    return lido


class SicrediDdaAdapter(AdapterDda):
    banco: ClassVar[str] = "sicredi"
    capacidades_dda: ClassVar[CapacidadeDda] = CapacidadeDda.CONSULTA
    so_abertos: ClassVar[bool] = True
    validado_sandbox: ClassVar[bool] = False

    def __init__(
        self,
        config: SicrediDdaConfig,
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
            try:
                contexto = contexto_tls(config.certificado_pem, config.chave_pem)
            except (ssl.SSLError, ValueError) as exc:
                raise Validacao(
                    "Sicredi: certificado ou chave invalidos, ou de pares diferentes"
                ) from exc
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

    def periodo_dda(self, desde: date | None = None) -> tuple[date, date]:
        hoje = self._hoje()
        if self._config.ambiente == "sandbox":
            # O guia pede `dataInicio` igual a data do dia no sandbox.
            inicio = hoje
        else:
            inicio = desde or hoje - timedelta(days=self._config.dias_vencidos)
        return inicio, hoje + timedelta(days=self._config.dias_a_frente)

    async def listar_debitos(
        self,
        cnpj: str,
        desde: date | None = None,
        cursor: str | None = None,
    ) -> PaginaDebitos:
        inicio, fim = self.periodo_dda(desde)
        item, total_visto, marca = 1, 0, ""
        if cursor:
            inicio, item, total_visto, marca = _ler_cursor(cursor)
        if inicio > fim:
            return PaginaDebitos()
        fim_bloco = min(inicio + timedelta(days=DIAS_POR_CONSULTA), fim)
        titulos, total = await self._consultar(cnpj, inicio, fim_bloco, item)

        repetido = bool(marca and titulos and _marca(titulos[0]) == marca)
        ultimo = item + len(titulos) - 1
        # Sem item novo nao adianta insistir no bloco, mesmo que o total prometa mais.
        avancou = ultimo > item if marca else bool(titulos)
        instavel = bool(
            (marca and not repetido)
            or (total_visto and total is not None and total != total_visto)
            or (total is not None and ultimo < total and not avancou)
        )

        itens, ignorados = [], 0
        for titulo in titulos[1:] if repetido else titulos:
            debito = self._debito(titulo)
            if debito is None:
                ignorados += 1
            else:
                itens.append(debito)

        if total is None:
            continua = len(titulos) >= ITENS_POR_PAGINA
        else:
            continua = avancou and ultimo < total
        proximo = None
        if continua:
            proximo = _montar_cursor(inicio, ultimo, total or 0, _marca(titulos[-1]))
        elif fim_bloco < fim:
            proximo = _montar_cursor(fim_bloco + timedelta(days=1), 1, 0, "")
        return PaginaDebitos(
            itens=tuple(itens),
            cursor_proximo=proximo,
            ignorados=ignorados,
            instavel=instavel,
        )

    async def _consultar(
        self, cnpj: str, inicio: date, fim: date, item: int
    ) -> tuple[list[Any], int | None]:
        consulta = {
            "cnpjCpfPagador": _so_alfanumerico(cnpj),
            "dataInicio": inicio.isoformat(),
            "dataFim": fim.isoformat(),
            "itemInicial": item,
            "itemFinal": item + ITENS_POR_PAGINA - 1,
        }
        try:
            resposta = await self._transporte.requisitar(
                "GET",
                f"{ROTA}?{urlencode(consulta)}",
                operacao="listar_debitos",
                escopo="dda_consulta",
                cabecalhos={
                    "x-conta": self._config.conta_associado,
                    "x-cooperativa": self._config.agencia,
                    "x-documento": self._config.documento_pagador,
                },
            )
        except ErroBrbank as erro:
            # O banco responde o motivo em texto simples (ja mascarado no erro).
            partes = list(_motivos_do_erro(erro))
            if erro.status_http == 403:
                partes.append(
                    f"confira se o escopo {ESCOPOS['dda_consulta']} foi liberado para "
                    "esta credencial"
                )
            erro.mensagem = ": ".join(partes)
            erro.args = (erro.mensagem,)
            raise
        try:
            dados = resposta.json()
        except ValueError as exc:
            raise Validacao(
                "resposta do Sicredi nao e JSON", status_http=resposta.status_code
            ) from exc
        # A referencia, mais nova, chama a lista de `titulos`; o guia, de `boletos`.
        chaves = {"titulos", "boletos"} & set(dados if isinstance(dados, dict) else ())
        titulos = next((dados[c] for c in chaves if dados[c] is not None), [])
        if not chaves or not isinstance(titulos, list):
            raise Validacao("resposta de DDA do Sicredi fora do formato")
        try:
            total = int(dados["quantidadeTotalItensLista"])
        except (KeyError, TypeError, ValueError):
            total = None
        return titulos, total

    def _debito(self, titulo: Any) -> DebitoDda | None:
        """Boleto do banco, ou None se faltar o que identifica ou paga o boleto."""
        if not isinstance(titulo, dict):
            return None
        linha = "".join(
            c for c in str(titulo.get("linhaDigitavel") or "") if c.isdigit()
        )
        barras = codigo_barras_da_linha(linha)
        informado = _so_alfanumerico(titulo.get("codigoBarras"))
        if not barras or (informado and informado != barras):
            return None
        pagador = _so_alfanumerico(titulo.get("cpfCnpjPagador"))
        beneficiario = _so_alfanumerico(titulo.get("cpfCnpjBeneficiario"))
        final = _so_alfanumerico(titulo.get("cpfCnpjBeneficiarioFinal"))
        cedido = bool(final and final != beneficiario)
        numero = str(titulo.get("numeroDocumento") or "").strip()
        try:
            return DebitoDda(
                banco=self.banco,
                # O banco nao manda id, e este campo aparece no repr.
                id_banco=hash_corpo([pagador, linha]),
                cnpj_pagador=pagador,
                linha_digitavel=linha,
                codigo_barras=barras,
                beneficiario_documento=beneficiario,
                beneficiario_nome=str(titulo.get("nomeBeneficiario") or ""),
                sacador_documento=final if cedido else None,
                sacador_nome=(titulo.get("nomeBeneficiarioFinal") if cedido else None),
                banco_emissor=barras[:3],
                numero_documento=(
                    numero if 0 < len(numero) <= MAXIMO_NUMERO_DOCUMENTO else None
                ),
                valor=Decimal(str(titulo.get("valorTitulo"))),
                vencimento=_data(titulo.get("dataVencimento")),
                data_limite=_data(titulo.get("dataLimitePagamento")),
                resposta_bruta={
                    campo: MASCARA if campo in _CAMPOS_PESSOAIS else valor
                    for campo, valor in titulo.items()
                },
            )
        except (InvalidOperation, ValidationError):
            return None
