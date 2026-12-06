"""Itau (341), API Account Statement v1 (OAuth2 client_credentials + mTLS).

Sem modulo Odoo de origem. O produto Extrato e publico no portal (credencial e
certificado proprios, separados da cobranca). A especificacao de cada API
(devportal.itau.com.br) so abre com login, entao o contrato abaixo nao foi lido
no OpenAPI oficial: a rota, a query e o payload foram lidos no cliente
`sistem-atc/bank-sdk` (StatementMethods e os DTOs de Statement, com a fixture de
`tests/Feature/ItauStatementTest.php`) e a query foi conferida com os parametros
da operacao `account_statement/get_statements_by_statement_id` (statementId,
type, start_date, end_date, page, page_size). Nada rodou contra o Itau:
`validado_sandbox = False`.

Pontos do contrato:

- Producao: `https://account-statement.api.itau.com/account-statement/v1`.
  Token em `https://sts.itau.com.br/api/oauth/token`, formulario sem escopo,
  mTLS. Sandbox do Itau nao usa mTLS; o host de sandbox desta API nao esta numa
  pagina publica (o cliente citado deixa o prefixo configuravel). O padrao daqui
  e `https://api.itau.com.br/sandbox/account-statement/v1` e `url_base` troca.
- `statementsId` = agencia (4) + conta (7) + DAC (1). `type` e
  `current_account`, ou `savings_account` quando `ContaBancaria.poupanca`.
- `GET /statements/{id}` devolve `data[]` com `events` (lancamentos) e
  `balances` (posicoes, separadas). Paginacao 1-based: `pagination.links.next`
  vazio encerra; o cursor e o numero da pagina. `page_size` aqui e 100.
- `operation` C/D, valor em `amount.value`. O `id` do evento vai em
  `id_transacao`; `id_lancamento` e hash dos campos estaveis.
- Saldo: `saldo_disponivel` e `saldo_disponivel_dia` viram FINAL; tipo com
  "anterior" vira ANTERIOR. `saldo_bloqueado` e `saldo_aplic_aut` ficam de fora.
  `saldo_total` so vira FINAL quando nao ha saldo disponivel na pagina.
- `GET /balances` (posicao rapida, sem periodo) nao entra em `listar_lancamentos`:
  a posicao do periodo ja vem em `balances` do extrato.
"""

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, ClassVar
from urllib.parse import urlencode

import httpx

from brbank.auth import OAuth2ClientCredentials
from brbank.dda import hash_corpo
from brbank.erros import Validacao
from brbank.extrato import (
    AdapterExtrato,
    CapacidadeExtrato,
    LancamentoExtrato,
    PaginaExtrato,
    SaldoExtrato,
    Sinal,
    TipoSaldo,
)
from brbank.pagamento import ContaBancaria
from brbank.transporte import LimitadorTaxa, PoliticaRetry, Transporte, contexto_tls

URL_PRODUCAO = "https://account-statement.api.itau.com/account-statement/v1"
# Prefixo de sandbox nao publicado pelo Itau; o cliente de referencia deixa
# o host configuravel e usa este como padrao. `url_base` substitui.
URL_SANDBOX = "https://api.itau.com.br/sandbox/account-statement/v1"
URL_TOKEN = "https://sts.itau.com.br/api/oauth/token"
URL_TOKEN_SANDBOX = "https://sandbox.devportal.itau.com.br/api/oauth/jwt"
TAMANHO_PAGINA = 100
_CENTAVO = Decimal("0.01")
_TIPOS_FINAL = {"saldo_disponivel", "saldo_disponivel_dia"}
_CAMPOS_ESTAVEIS = (
    "type",
    "operation",
    "reversal",
    "date",
    "literal",
    "amount",
)


@dataclass
class ItauExtratoConfig:
    conta: str
    client_id: str
    client_secret: str = field(repr=False)
    ambiente: str = "producao"
    certificado_pem: bytes | None = field(default=None, repr=False)
    chave_pem: bytes | None = field(default=None, repr=False)
    url_base: str | None = None
    url_token: str | None = None
    requisicoes_por_segundo: float | None = None

    def __post_init__(self) -> None:
        if self.ambiente not in ("producao", "sandbox"):
            raise Validacao(f"ambiente Itau invalido: {self.ambiente!r}")

    @property
    def sandbox(self) -> bool:
        return self.ambiente == "sandbox"

    @property
    def base(self) -> str:
        if self.url_base:
            return self.url_base.rstrip("/")
        return URL_SANDBOX if self.sandbox else URL_PRODUCAO

    @property
    def endereco_token(self) -> str:
        if self.url_token:
            return self.url_token
        return URL_TOKEN_SANDBOX if self.sandbox else URL_TOKEN


def _decimal(valor: Any) -> Decimal:
    if isinstance(valor, bool) or valor is None or valor == "":
        raise Validacao("valor ilegivel no extrato do Itau")
    try:
        if isinstance(valor, Decimal):
            bruto = valor
        elif isinstance(valor, int):
            bruto = Decimal(valor)
        else:
            bruto = Decimal(str(valor).strip().replace(",", "."))
    except (InvalidOperation, ValueError) as exc:
        raise Validacao("valor ilegivel no extrato do Itau") from exc
    return bruto.quantize(_CENTAVO, rounding=ROUND_HALF_UP)


def _texto(valor: Any) -> str | None:
    if valor is None:
        return None
    texto = str(valor).strip()
    return texto or None


def _data_texto(valor: Any) -> date | None:
    if not valor or not isinstance(valor, str):
        return None
    try:
        return date.fromisoformat(valor.strip()[:10])
    except ValueError:
        return None


def _statement_id(conta: ContaBancaria) -> str:
    if len(conta.agencia) > 4 or len(conta.conta) > 7:
        raise Validacao("Itau: agencia tem no maximo 4 digitos e conta 7, sem o DAC")
    if not conta.digito.isdigit():
        raise Validacao("Itau: DAC da conta deve ser numerico")
    return f"{int(conta.agencia):04d}{int(conta.conta):07d}{conta.digito}"


def _objeto(valor: Any) -> dict[str, Any]:
    return valor if isinstance(valor, dict) else {}


class ItauExtratoAdapter(AdapterExtrato):
    banco: ClassVar[str] = "itau"
    capacidades_extrato: ClassVar[CapacidadeExtrato] = (
        CapacidadeExtrato.LANCAMENTOS | CapacidadeExtrato.SALDO
    )
    validado_sandbox: ClassVar[bool] = False

    def __init__(
        self,
        config: ItauExtratoConfig,
        *,
        client: httpx.AsyncClient | None = None,
        retry: PoliticaRetry | None = None,
        dormir: Callable[[float], Awaitable[Any]] = asyncio.sleep,
        correlacao: Callable[[], str] = lambda: str(uuid.uuid4()),
    ) -> None:
        self._config = config
        self._correlacao = correlacao
        ssl_context = None
        if client is None and config.certificado_pem:
            ssl_context = contexto_tls(config.certificado_pem, config.chave_pem)
        if client is None and ssl_context is None and not config.sandbox:
            raise Validacao("Itau extrato exige certificado mTLS em producao")
        self._transporte = Transporte(
            banco=self.banco,
            conta=config.conta,
            base_url=config.base,
            client=client,
            ssl_context=ssl_context,
            autenticador=OAuth2ClientCredentials(
                dormir=dormir,
                conta=config.conta,
                url_token=config.endereco_token,
                client_id=config.client_id,
                client_secret=config.client_secret,
            ),
            limitador=LimitadorTaxa(config.requisicoes_por_segundo, dormir=dormir),
            retry=retry,
            dormir=dormir,
        )

    async def aclose(self) -> None:
        await self._transporte.aclose()

    def _cabecalhos(self) -> dict[str, str]:
        return {
            "x-itau-apikey": self._config.client_id,
            "x-itau-correlationID": self._correlacao(),
            "x-itau-flowID": self._correlacao(),
        }

    async def listar_lancamentos(
        self,
        conta: ContaBancaria,
        desde: date,
        ate: date,
        cursor: str | None = None,
    ) -> PaginaExtrato:
        if desde > ate:
            raise Validacao("periodo do extrato invertido")
        pagina = cursor or "1"
        if not pagina.isdigit() or int(pagina) < 1:
            raise Validacao("cursor do extrato Itau e o numero da pagina, desde 1")
        tipo = "savings_account" if conta.poupanca else "current_account"
        consulta = urlencode(
            {
                "type": tipo,
                "start_date": desde.isoformat(),
                "end_date": ate.isoformat(),
                "page": pagina,
                "page_size": TAMANHO_PAGINA,
            }
        )
        caminho = f"statements/{_statement_id(conta)}?{consulta}"
        resp = await self._transporte.requisitar(
            "GET",
            caminho,
            operacao="extrato",
            cabecalhos=self._cabecalhos(),
        )
        try:
            dados = resp.json()
        except ValueError as exc:
            raise Validacao(
                "extrato do Itau nao e JSON", status_http=resp.status_code
            ) from exc
        if not isinstance(dados, dict):
            raise Validacao(
                "extrato do Itau nao e objeto", status_http=resp.status_code
            )
        return self._pagina(dados, int(pagina), ate, desde)

    def _pagina(
        self, dados: dict[str, Any], pagina: int, ate: date, desde: date
    ) -> PaginaExtrato:
        lancamentos: list[LancamentoExtrato] = []
        brutos_saldo: list[dict[str, Any]] = []
        for bloco in dados.get("data") or []:
            if not isinstance(bloco, dict):
                continue
            for evento in bloco.get("events") or []:
                if isinstance(evento, dict):
                    lancamentos.append(self._lancamento(evento))
            for saldo in bloco.get("balances") or []:
                if isinstance(saldo, dict):
                    brutos_saldo.append(saldo)
        return PaginaExtrato(
            lancamentos=tuple(lancamentos),
            saldos=tuple(self._saldos(brutos_saldo, desde, ate)),
            cursor_proximo=_proxima(dados.get("pagination"), pagina),
        )

    def _saldos(
        self, brutos: list[dict[str, Any]], desde: date, ate: date
    ) -> list[SaldoExtrato]:
        anteriores: list[SaldoExtrato] = []
        finais: list[SaldoExtrato] = []
        totais: list[SaldoExtrato] = []
        for bruto in brutos:
            tipo = str(bruto.get("type") or "").casefold()
            if "anterior" in tipo:
                anteriores.append(self._saldo(bruto, TipoSaldo.ANTERIOR, desde))
            elif tipo in _TIPOS_FINAL:
                finais.append(self._saldo(bruto, TipoSaldo.FINAL, ate))
            elif tipo == "saldo_total":
                totais.append(self._saldo(bruto, TipoSaldo.FINAL, ate))
        return anteriores + (finais or totais)

    def _saldo(
        self, bruto: dict[str, Any], tipo: TipoSaldo, fallback: date
    ) -> SaldoExtrato:
        amount = _objeto(bruto.get("amount"))
        if "value" not in amount:
            raise Validacao("saldo do Itau sem valor", resposta_bruta=bruto)
        data = _data_texto(_objeto(bruto.get("date")).get("event")) or _data_texto(
            _objeto(bruto.get("date")).get("accounting")
        )
        return SaldoExtrato(
            data=data or fallback, tipo=tipo, valor=_decimal(amount.get("value"))
        )

    def _lancamento(self, evento: dict[str, Any]) -> LancamentoExtrato:
        sinal_bruto = str(evento.get("operation") or "").upper()
        if sinal_bruto not in ("C", "D"):
            raise Validacao("lancamento do Itau sem sinal C/D", resposta_bruta=evento)
        amount = _objeto(evento.get("amount"))
        if "value" not in amount:
            raise Validacao("lancamento do Itau sem valor", resposta_bruta=evento)
        valor = abs(_decimal(amount.get("value")))
        if not valor:
            raise Validacao("lancamento do Itau sem valor", resposta_bruta=evento)
        quando = _objeto(evento.get("date"))
        data = _data_texto(quando.get("accounting")) or _data_texto(quando.get("event"))
        if data is None:
            raise Validacao("lancamento do Itau sem data", resposta_bruta=evento)
        literal = _objeto(evento.get("literal"))
        codigo = _texto(literal.get("code"))
        texto = _texto(literal.get("complete")) or _texto(literal.get("shortened"))
        origem = _objeto(evento.get("origin"))
        contra = _objeto(evento.get("counterpart"))
        conta_contra = _texto(contra.get("account"))
        digito = _texto(contra.get("digit"))
        if conta_contra and digito:
            conta_contra = f"{conta_contra}{digito}"
        return LancamentoExtrato(
            banco=self.banco,
            id_lancamento=hash_corpo({k: evento.get(k) for k in _CAMPOS_ESTAVEIS}),
            id_transacao=_texto(evento.get("id")),
            data=data,
            valor=valor,
            sinal=Sinal(sinal_bruto),
            descricao=texto or _texto(origem.get("type")) or "lancamento",
            historico=codigo,
            documento=_texto(origem.get("identifier")),
            complemento=_texto(origem.get("complement")),
            contrapartida_documento=_texto(contra.get("document")),
            contrapartida_banco=_texto(contra.get("ispb")),
            contrapartida_agencia=_texto(contra.get("agency")),
            contrapartida_conta=conta_contra,
            resposta_bruta=evento,
        )


def _proxima(paginacao: Any, pagina: int) -> str | None:
    if not isinstance(paginacao, dict):
        return None
    links = paginacao.get("links")
    if isinstance(links, dict) and "next" in links:
        nxt = links.get("next")
        if isinstance(nxt, str) and nxt.strip():
            return str(pagina + 1)
        return None
    total = paginacao.get("total_pages")
    if isinstance(total, int) and pagina < total:
        return str(pagina + 1)
    return None
