"""Sicoob (756), API Conta Corrente v4: extrato mensal e saldo (OAuth2 + mTLS).

Sem modulo Odoo de origem. O portal `developers.sicoob.com.br` (Conta Corrente)
so mostra o swagger com login. Rotas e campos foram lidos como documentacao, sem
portar codigo: ACBr `ACBrExtratoAPISicoob.pas` (LGPL), o cliente
`lucasmoraes804/SicoobAPI` (`SicoobContaCorrenteV4`:
`GET /conta-corrente/v4/extrato/{mes}/{ano}` e `GET /conta-corrente/v4/saldo`)
e os parametros da operacao
`conta_corrente/get_extrato_by_mes_by_ano` (mes, ano, numeroContaCorrente,
diaInicial, diaFinal, agruparCNAB). Nada rodou contra o Sicoob:
`validado_sandbox = False`.

Pontos do contrato:

- Producao `https://api.sicoob.com.br/conta-corrente/v4`; sandbox
  `https://sandbox.sicoob.com.br/sicoob/sandbox/conta-corrente/v4`.
- Token igual ao da cobranca: `client_credentials` so com `client_id` (a
  identidade e o mTLS), escopo `cco_extrato`. Header `client_id` em toda chamada.
  No sandbox publico o token fixo do portal substitui o OAuth (`token_sandbox`).
- Uma chamada por mes. `diaInicial` e `diaFinal` recortam o mes. `agruparCNAB=false`
  pede o lancamento solto. A resposta nao pagina: o cursor nao e aceito.
- Limite documentado de 3 meses para tras, contado em meses civis incluindo o
  corrente. Mes futuro e recusado.
- `resultado.transacoes`: `tipo` CREDITO ou DEBITO, `transactionId` em
  `id_transacao`, data contabil em `dataLote`. `resultado.saldoAnterior` vira
  ANTERIOR (data `desde`) e `resultado.saldoAtual` vira FINAL (data `ate`).
  Bloqueio, limite e bloqueio judicial nao entram.
- `GET /saldo` devolve a posicao de agora (`resultado.saldo`), sem periodo. Nao
  substitui o saldo do extrato: numa consulta historica os dois divergem.
- Poupanca e outra API (`/poupanca/...`) e nao esta neste adapter.
"""

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, ClassVar
from urllib.parse import urlencode

import httpx

from brbank.adapters.sicoob import URL_TOKEN, _TokenFixo
from brbank.auth import Autenticador, OAuth2ClientCredentialsSemSegredo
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
from brbank.tempo import hoje_brasil
from brbank.transporte import LimitadorTaxa, PoliticaRetry, Transporte, contexto_tls

URL_PRODUCAO = "https://api.sicoob.com.br/conta-corrente/v4"
URL_SANDBOX = "https://sandbox.sicoob.com.br/sicoob/sandbox/conta-corrente/v4"
ESCOPOS_PADRAO = {"extrato": "cco_extrato"}
_CENTAVO = Decimal("0.01")
_SINAL = {"CREDITO": Sinal.CREDITO, "DEBITO": Sinal.DEBITO}
_CAMPOS_ESTAVEIS = (
    "tipo",
    "valor",
    "data",
    "dataLote",
    "descricao",
    "numeroDocumento",
    "cpfCnpj",
    "descInfComplementar",
)


@dataclass
class SicoobExtratoConfig:
    conta: str
    client_id: str
    ambiente: str = "producao"
    certificado_pem: bytes | None = field(default=None, repr=False)
    chave_pem: bytes | None = field(default=None, repr=False)
    escopos: Mapping[str, str] = field(default_factory=lambda: dict(ESCOPOS_PADRAO))
    # Token fixo do sandbox publicado pelo Sicoob no portal; nao vai no codigo.
    token_sandbox: str | None = field(default=None, repr=False)
    requisicoes_por_segundo: float | None = 2.0

    def __post_init__(self) -> None:
        if self.ambiente not in ("producao", "sandbox"):
            raise Validacao(f"ambiente Sicoob invalido: {self.ambiente!r}")

    @property
    def url_base(self) -> str:
        return URL_SANDBOX if self.ambiente == "sandbox" else URL_PRODUCAO


def _decimal(valor: Any) -> Decimal:
    if isinstance(valor, bool) or valor is None or valor == "":
        raise Validacao("valor ilegivel no extrato do Sicoob")
    try:
        if isinstance(valor, Decimal):
            bruto = valor
        elif isinstance(valor, int):
            bruto = Decimal(valor)
        else:
            bruto = Decimal(str(valor).strip().replace(",", "."))
    except (InvalidOperation, ValueError) as exc:
        raise Validacao("valor ilegivel no extrato do Sicoob") from exc
    return bruto.quantize(_CENTAVO, rounding=ROUND_HALF_UP)


def _texto(valor: Any) -> str | None:
    if valor is None:
        return None
    texto = str(valor).strip()
    return texto or None


def _data_texto(valor: Any) -> date | None:
    if isinstance(valor, date):
        return valor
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


def _indice_mes(dia: date) -> int:
    return dia.year * 12 + dia.month


def _numero_conta(conta: ContaBancaria) -> str:
    if not conta.digito.isdigit():
        raise Validacao("Sicoob: digito da conta corrente e numerico")
    return str(int(conta.conta + conta.digito))


class SicoobExtratoAdapter(AdapterExtrato):
    banco: ClassVar[str] = "sicoob"
    capacidades_extrato: ClassVar[CapacidadeExtrato] = (
        CapacidadeExtrato.LANCAMENTOS | CapacidadeExtrato.SALDO
    )
    validado_sandbox: ClassVar[bool] = False

    def __init__(
        self,
        config: SicoobExtratoConfig,
        *,
        client: httpx.AsyncClient | None = None,
        retry: PoliticaRetry | None = None,
        dormir: Callable[[float], Awaitable[Any]] = asyncio.sleep,
        hoje: Callable[[], date] = hoje_brasil,
    ) -> None:
        self._config = config
        self._hoje = hoje
        sandbox = config.ambiente == "sandbox"
        ssl_context = None
        if client is None and config.certificado_pem:
            ssl_context = contexto_tls(config.certificado_pem, config.chave_pem)
        if client is None and ssl_context is None and not sandbox:
            raise Validacao("Sicoob extrato exige certificado mTLS em producao")
        auth: Autenticador
        if sandbox and config.token_sandbox:
            auth = _TokenFixo(config.token_sandbox)
        else:
            auth = OAuth2ClientCredentialsSemSegredo(
                dormir=dormir,
                conta=config.conta,
                url_token=URL_TOKEN,
                client_id=config.client_id,
                escopos=config.escopos,
            )
        self._transporte = Transporte(
            banco=self.banco,
            conta=config.conta,
            base_url=config.url_base,
            client=client,
            ssl_context=ssl_context,
            autenticador=auth,
            limitador=LimitadorTaxa(config.requisicoes_por_segundo, dormir=dormir),
            retry=retry,
            dormir=dormir,
        )

    async def aclose(self) -> None:
        await self._transporte.aclose()

    async def listar_lancamentos(
        self,
        conta: ContaBancaria,
        desde: date,
        ate: date,
        cursor: str | None = None,
    ) -> PaginaExtrato:
        if desde > ate:
            raise Validacao("periodo do extrato invertido")
        if (desde.year, desde.month) != (ate.year, ate.month):
            raise Validacao("Sicoob so consulta extrato dentro de um mes")
        if cursor is not None:
            raise Validacao("extrato do Sicoob nao pagina; o mes vem numa resposta")
        hoje = _indice_mes(self._hoje())
        pedido = _indice_mes(desde)
        if pedido > hoje:
            raise Validacao("Sicoob nao consulta extrato de mes futuro")
        if hoje - pedido > 2:
            raise Validacao("Sicoob limita o extrato aos ultimos 3 meses")
        consulta = urlencode(
            {
                "numeroContaCorrente": _numero_conta(conta),
                "diaInicial": desde.day,
                "diaFinal": ate.day,
                "agruparCNAB": "false",
            }
        )
        resp = await self._transporte.requisitar(
            "GET",
            f"extrato/{desde.month}/{desde.year}?{consulta}",
            operacao="extrato",
            escopo="extrato",
            cabecalhos={"client_id": self._config.client_id},
        )
        try:
            dados = resp.json()
        except ValueError as exc:
            raise Validacao(
                "extrato do Sicoob nao e JSON", status_http=resp.status_code
            ) from exc
        if not isinstance(dados, dict):
            raise Validacao(
                "extrato do Sicoob nao e objeto", status_http=resp.status_code
            )
        corpo = dados.get("resultado", dados)
        if not isinstance(corpo, dict):
            raise Validacao("resultado do extrato Sicoob nao e objeto")
        return self._pagina(corpo, desde, ate)

    def _pagina(self, corpo: dict[str, Any], desde: date, ate: date) -> PaginaExtrato:
        lancamentos = []
        for linha in corpo.get("transacoes") or []:
            if isinstance(linha, dict):
                lancamentos.append(self._lancamento(linha))
        return PaginaExtrato(
            lancamentos=tuple(lancamentos),
            saldos=tuple(self._saldos(corpo, desde, ate)),
            cursor_proximo=None,
        )

    @staticmethod
    def _saldos(corpo: dict[str, Any], desde: date, ate: date) -> list[SaldoExtrato]:
        saldos = []
        if "saldoAnterior" in corpo and corpo.get("saldoAnterior") is not None:
            saldos.append(
                SaldoExtrato(
                    data=desde,
                    tipo=TipoSaldo.ANTERIOR,
                    valor=_decimal(corpo.get("saldoAnterior")),
                )
            )
        if "saldoAtual" in corpo and corpo.get("saldoAtual") is not None:
            saldos.append(
                SaldoExtrato(
                    data=ate,
                    tipo=TipoSaldo.FINAL,
                    valor=_decimal(corpo.get("saldoAtual")),
                )
            )
        return saldos

    def _lancamento(self, linha: dict[str, Any]) -> LancamentoExtrato:
        tipo = str(linha.get("tipo") or "").upper()
        if tipo not in _SINAL:
            raise Validacao(
                "lancamento do Sicoob sem tipo CREDITO/DEBITO", resposta_bruta=linha
            )
        if linha.get("valor") in (None, ""):
            raise Validacao("lancamento do Sicoob sem valor", resposta_bruta=linha)
        valor = abs(_decimal(linha.get("valor")))
        if not valor:
            raise Validacao("lancamento do Sicoob sem valor", resposta_bruta=linha)
        data = _data_texto(linha.get("dataLote")) or _data_texto(linha.get("data"))
        if data is None:
            raise Validacao("lancamento do Sicoob sem data", resposta_bruta=linha)
        return LancamentoExtrato(
            banco=self.banco,
            id_lancamento=hash_corpo({k: linha.get(k) for k in _CAMPOS_ESTAVEIS}),
            id_transacao=_texto(linha.get("transactionId")),
            data=data,
            valor=valor,
            sinal=_SINAL[tipo],
            descricao=_texto(linha.get("descricao")) or "lancamento",
            documento=_texto(linha.get("numeroDocumento")),
            complemento=_texto(linha.get("descInfComplementar")),
            contrapartida_documento=_texto(linha.get("cpfCnpj")),
            resposta_bruta=linha,
        )
