"""Autenticacao plugavel (B6) com cache de token por (conta, escopo) e lock."""

import asyncio
import base64
import json
import time
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

import httpx

from brbank.erros import CredenciaisRecusadas, Indisponivel, Validacao, sem_segredos

# Erros da RFC 6749, secao 5.2, que pedir de novo nao resolve: e preciso mudar a
# credencial, a concessao (ex.: refresh token vencido ou revogado) ou o escopo.
# `invalid_request` fica de fora de proposito: quer dizer "pedido malformado", e
# num pedido que esta biblioteca monta sempre igual aponta para uma falha do
# gateway ou do banco (alguns sandboxes respondem assim enquanto aquecem), nao
# para a credencial; por isso e repetido e termina como `Indisponivel`.
ERROS_OAUTH_DEFINITIVOS = frozenset(
    {
        "invalid_client",
        "unauthorized_client",
        "invalid_grant",
        "invalid_scope",
        "unsupported_grant_type",
    }
)
# Pedido de token recusado com um 4xx talvez transitorio: tentativas no total e a
# primeira espera entre elas (dobra a cada vez: 0,5 s, 1 s).
TENTATIVAS_TOKEN = 3
ESPERA_TOKEN_S = 0.5
_MAX_TEXTO_OAUTH = 200


def _mascarar_valor(valor: Any) -> Any:
    """Valor JSON com os segredos mascarados em cada texto (as chaves sao
    mascaradas depois)."""
    if isinstance(valor, dict):
        return {chave: _mascarar_valor(item) for chave, item in valor.items()}
    if isinstance(valor, list):
        return [_mascarar_valor(item) for item in valor]
    if isinstance(valor, str):
        return sem_segredos(valor)
    return valor


def _corpo_seguro(resp: httpx.Response) -> Any:
    """Corpo da resposta de token que pode ficar numa excecao.

    O servidor de token pode ecoar o pedido, entao os segredos `chave=valor` e
    as credenciais `Basic`/`Bearer` sao mascarados em cada texto; depois o
    `ErroBrbank` mascara as chaves sensiveis (`access_token`, `client_secret`,
    `password`...) e corta texto longo.
    """
    texto = resp.text
    try:
        corpo = json.loads(texto)
    except ValueError:
        return sem_segredos(texto)
    if isinstance(corpo, dict | list):
        return _mascarar_valor(corpo)
    return sem_segredos(texto)


def _resumir(texto: str) -> str:
    texto = sem_segredos(" ".join(texto.split()))
    if len(texto) > _MAX_TEXTO_OAUTH:
        texto = texto[: _MAX_TEXTO_OAUTH - 3] + "..."
    return texto


def _erro_oauth(resp: httpx.Response) -> tuple[str | None, str | None]:
    """`error` (minusculo) e `error_description` do OAuth2 numa recusa, se houver."""
    try:
        corpo = resp.json()
    except ValueError:
        return None, None
    if not isinstance(corpo, dict):
        return None, None
    codigo = corpo.get("error")
    descricao = corpo.get("error_description")
    if not isinstance(codigo, str) or not codigo.strip():
        codigo = None
    if not isinstance(descricao, str) or not descricao.strip():
        descricao = None
    return (
        _resumir(codigo).lower() if codigo else None,
        _resumir(descricao) if descricao else None,
    )


def _detalhe_oauth(codigo: str | None, descricao: str | None) -> str:
    if codigo is None:
        return ""
    return f", erro OAuth {codigo}" + (f": {descricao}" if descricao else "")


class Autenticador(ABC):
    @abstractmethod
    async def cabecalhos(
        self, escopo: str | None, client: httpx.AsyncClient
    ) -> dict[str, str]: ...

    async def invalidar(self, escopo: str | None) -> None:
        return None


@dataclass(frozen=True)
class _Token:
    valor: str
    expira_em: float

    def __repr__(self) -> str:
        return "_Token(***)"


@dataclass(frozen=True)
class TokenPersistido:
    """Access token guardado fora do processo. `expira_em` e epoch (`time.time()`):
    o relogio monotonico nao atravessa processos."""

    valor: str
    expira_em: float

    def __repr__(self) -> str:
        return "TokenPersistido(***)"


@runtime_checkable
class ArmazemToken(Protocol):
    """Onde o token vive entre processos (no Odoo, uma tabela e uma trava de banco).

    A `trava` serializa a renovacao: e sincrona, espera quem a segura e vale
    entre processos. Quem a pega le o token de novo antes de renovar.
    """

    def ler(self, chave: tuple[str, str | None]) -> TokenPersistido | None: ...

    def gravar(self, chave: tuple[str, str | None], token: TokenPersistido) -> None: ...

    def trava(self, chave: tuple[str, str | None]) -> AbstractContextManager[None]: ...


class _OAuth2Cacheado(Autenticador):
    """Base do OAuth2 com cache de token por (conta, escopo) e lock.

    O token e emitido por escopo e por conta: guardar um so token para tudo
    faz uma leitura reaproveitar o token de escrita de outra conta.
    `escopos` traduz a chave logica usada pelo adapter para o escopo OAuth.
    Subclasses definem so o formulario do pedido (`_formulario`).
    `cabecalhos_token` vai so no pedido de token (ex.: `x-api-key` do Sicredi).

    Recusa do token: 429 e 5xx levantam `Indisponivel` na hora. Um 4xx cujo corpo
    traz um erro OAuth2 de `ERROS_OAUTH_DEFINITIVOS` levanta `CredenciaisRecusadas`
    na hora. Qualquer outro 4xx (sem corpo, erro desconhecido, `invalid_request`,
    403, 404...) pode ser transitorio: o pedido e repetido ate `tentativas_token`
    vezes no total, esperando `espera_token_s` e dobrando (pelo `dormir`), e
    termina como `Indisponivel` (pode repetir).

    Com `armazem`, o token tambem vive fora do processo: a memoria vale, depois
    o armazem, e so entao um pedido novo, feito sob a trava do armazem (outro
    processo pode ter renovado enquanto esperavamos). O relogio passa a ser
    `time.time`, que atravessa processos.
    """

    def __init__(
        self,
        *,
        conta: str,
        url_token: str,
        escopos: Mapping[str, str] | None = None,
        margem_s: float = 60.0,
        relogio: Callable[[], float] | None = None,
        cabecalhos_token: Mapping[str, str] | None = None,
        armazem: ArmazemToken | None = None,
        dormir: Callable[[float], Awaitable[Any]] = asyncio.sleep,
        tentativas_token: int = TENTATIVAS_TOKEN,
        espera_token_s: float = ESPERA_TOKEN_S,
    ) -> None:
        self.conta = conta
        self._dormir = dormir
        self._tentativas_token = max(1, tentativas_token)
        self._espera_token_s = espera_token_s
        self._cabecalhos_token = dict(cabecalhos_token or {})
        self._url_token = url_token
        self._escopos = dict(escopos or {})
        self._margem = margem_s
        self._armazem = armazem
        if relogio is None:
            relogio = time.time if armazem is not None else time.monotonic
        self._relogio = relogio
        self._tokens: dict[tuple[str, str | None], _Token] = {}
        self._locks: dict[tuple[str, str | None], asyncio.Lock] = {}
        # Token que o banco recusou (401): o armazem pode ainda te-lo como valido.
        self._recusados: dict[tuple[str, str | None], str] = {}

    def __repr__(self) -> str:
        return f"{type(self).__name__}(conta={self.conta!r})"

    @abstractmethod
    def _formulario(self) -> dict[str, str]:
        """Campos do pedido de token, sem o escopo."""

    def _cabecalhos_pedido(self) -> dict[str, str]:
        """Cabecalhos do pedido de token (ex.: Basic): os de `cabecalhos_token`."""
        return dict(self._cabecalhos_token)

    def _argumentos_post(self, dados: dict[str, str]) -> dict[str, Any]:
        """Como o pedido de token vai ao banco. Padrao: formulario."""
        return {"data": dados, "headers": self._cabecalhos_pedido()}

    async def cabecalhos(
        self, escopo: str | None, client: httpx.AsyncClient
    ) -> dict[str, str]:
        token = await self._token(escopo, client)
        return {"Authorization": f"Bearer {token}"}

    async def invalidar(self, escopo: str | None) -> None:
        chave = (self.conta, escopo)
        antigo = self._tokens.pop(chave, None)
        if antigo is not None and self._armazem is not None:
            self._recusados[chave] = antigo.valor

    async def _token(self, escopo: str | None, client: httpx.AsyncClient) -> str:
        chave = (self.conta, escopo)
        atual = self._tokens.get(chave)
        if atual and atual.expira_em > self._relogio():
            return atual.valor
        if self._armazem is not None:
            return await self._token_com_armazem(chave, escopo, client)
        lock = self._locks.setdefault(chave, asyncio.Lock())
        async with lock:
            atual = self._tokens.get(chave)
            if atual and atual.expira_em > self._relogio():
                return atual.valor
            novo = await self._pedir(escopo, client)
            self._tokens[chave] = novo
            return novo.valor

    def _do_armazem(self, chave: tuple[str, str | None]) -> _Token | None:
        """Token do armazem se ainda vale e o banco nao o recusou."""
        assert self._armazem is not None
        persistido = self._armazem.ler(chave)
        if (
            persistido is None
            or persistido.expira_em <= self._relogio()
            or persistido.valor == self._recusados.get(chave)
        ):
            return None
        return _Token(persistido.valor, persistido.expira_em)

    async def _token_com_armazem(
        self,
        chave: tuple[str, str | None],
        escopo: str | None,
        client: httpx.AsyncClient,
    ) -> str:
        armazem = self._armazem
        assert armazem is not None
        lido = await asyncio.to_thread(self._do_armazem, chave)
        if lido is not None:
            self._tokens[chave] = lido
            return lido.valor
        # Trava do processo primeiro: so uma corrotina por chave espera a trava
        # do armazem (que ocupa uma thread enquanto espera).
        lock = self._locks.setdefault(chave, asyncio.Lock())
        async with lock:
            atual = self._tokens.get(chave)
            if atual and atual.expira_em > self._relogio():
                return atual.valor
            trava = armazem.trava(chave)
            # Uma thread so para entrar, ler, gravar e sair: travas presas a thread
            # (RLock, cursor de banco) exigem que quem entra seja quem sai.
            laco = asyncio.get_running_loop()
            fio = ThreadPoolExecutor(max_workers=1)
            try:
                await laco.run_in_executor(fio, trava.__enter__)
                try:
                    # Outro processo pode ter renovado enquanto esperavamos.
                    lido = await laco.run_in_executor(fio, self._do_armazem, chave)
                    if lido is None:
                        novo = await self._pedir(escopo, client)
                        await laco.run_in_executor(
                            fio,
                            armazem.gravar,
                            chave,
                            TokenPersistido(novo.valor, novo.expira_em),
                        )
                        lido = novo
                except BaseException as exc:
                    await laco.run_in_executor(
                        fio, trava.__exit__, type(exc), exc, exc.__traceback__
                    )
                    raise
                else:
                    await laco.run_in_executor(fio, trava.__exit__, None, None, None)
            finally:
                fio.shutdown(wait=False)
            self._tokens[chave] = lido
            return lido.valor

    async def _pedir(self, escopo: str | None, client: httpx.AsyncClient) -> _Token:
        dados = self._formulario()
        if escopo is not None:
            dados["scope"] = self._escopos.get(escopo, escopo)
        tentativa = 0
        while True:
            try:
                resp = await client.post(
                    self._url_token, **self._argumentos_post(dados)
                )
            except httpx.TransportError as exc:
                raise Indisponivel(
                    f"erro de transporte ao obter token: {type(exc).__name__}"
                ) from exc
            status = resp.status_code
            if status == 429 or status >= 500:
                raise Indisponivel(
                    "banco indisponivel ao obter token",
                    status_http=status,
                    resposta_bruta=_corpo_seguro(resp),
                )
            if status < 400:
                break
            codigo, descricao = _erro_oauth(resp)
            detalhe = _detalhe_oauth(codigo, descricao)
            if self._recusa_definitiva(status, codigo):
                raise CredenciaisRecusadas(
                    f"credenciais recusadas ao obter token (HTTP {status}{detalhe})",
                    status_http=status,
                    resposta_bruta=_corpo_seguro(resp),
                    erro_oauth=codigo,
                    descricao_erro_oauth=descricao,
                )
            tentativa += 1
            if tentativa >= self._tentativas_token:
                raise Indisponivel(
                    f"pedido de token respondeu HTTP {status}{detalhe} depois de "
                    f"{tentativa} tentativa(s); tratado como transitorio",
                    status_http=status,
                    resposta_bruta=_corpo_seguro(resp),
                )
            await self._dormir(self._espera_token_s * 2 ** (tentativa - 1))
        try:
            valor, duracao_bruta = self._ler_token(resp.json())
        except (ValueError, KeyError, TypeError) as exc:
            raise Validacao(
                "resposta de token sem access_token", status_http=resp.status_code
            ) from exc
        duracao = int(duracao_bruta)
        vida = max(duracao - self._margem, self._margem)
        return _Token(valor, self._relogio() + vida)

    def _recusa_definitiva(self, status: int, codigo: str | None) -> bool:
        """Se a recusa 4xx do token e definitiva (`CredenciaisRecusadas`) e nao
        talvez transitoria. Padrao: o `error` do OAuth2 e quem diz."""
        return codigo in ERROS_OAUTH_DEFINITIVOS

    def _ler_token(self, corpo: Any) -> tuple[str, Any]:
        """Token e duracao (segundos) da resposta. Padrao OAuth2: `access_token`
        e `expires_in`; o PinBank devolve `expire_in` (sem o s)."""
        valor = corpo["access_token"]
        if not isinstance(valor, str) or not valor:
            raise KeyError("access_token")
        return valor, corpo.get("expires_in") or corpo.get("expire_in") or 3600


class OAuth2ClientCredentials(_OAuth2Cacheado):
    """OAuth2 `client_credentials`."""

    def __init__(self, *, client_id: str, client_secret: str, **comum: Any) -> None:
        super().__init__(**comum)
        self._client_id = client_id
        self._client_secret = client_secret

    def _formulario(self) -> dict[str, str]:
        return {
            "client_id": self._client_id,
            "client_secret": self._client_secret,
            "grant_type": "client_credentials",
        }


class OAuth2Password(_OAuth2Cacheado):
    """OAuth2 `password` (usuario e senha), como o PinBank e o Sicredi."""

    def __init__(self, *, usuario: str, senha: str, **comum: Any) -> None:
        super().__init__(**comum)
        self._usuario = usuario
        self._senha = senha

    def _formulario(self) -> dict[str, str]:
        return {
            "username": self._usuario,
            "password": self._senha,
            "grant_type": "password",
        }


class OAuth2ClientCredentialsBasic(_OAuth2Cacheado):
    """OAuth2 `client_credentials` com `Authorization: Basic` (BB, Sicredi,
    Bradesco, Efi). `corpo_json` manda o grant em JSON em vez de formulario."""

    def __init__(
        self,
        *,
        client_id: str,
        client_secret: str,
        corpo_json: bool = False,
        **comum: Any,
    ) -> None:
        super().__init__(**comum)
        self._client_id = client_id
        self._client_secret = client_secret
        self._corpo_json = corpo_json

    def _formulario(self) -> dict[str, str]:
        return {"grant_type": "client_credentials"}

    def _argumentos_post(self, dados: dict[str, str]) -> dict[str, Any]:
        basico = base64.b64encode(
            f"{self._client_id}:{self._client_secret}".encode()
        ).decode()
        argumentos: dict[str, Any] = {
            "headers": {**self._cabecalhos_pedido(), "Authorization": f"Basic {basico}"}
        }
        argumentos["json" if self._corpo_json else "data"] = dados
        return argumentos


class OAuth2ClientCredentialsSemSegredo(_OAuth2Cacheado):
    """`client_credentials` so com `client_id` (Sicoob: a identidade e o mTLS)."""

    def __init__(self, *, client_id: str, **comum: Any) -> None:
        super().__init__(**comum)
        self._client_id = client_id

    def _formulario(self) -> dict[str, str]:
        return {"client_id": self._client_id, "grant_type": "client_credentials"}


class ChaveParaToken(_OAuth2Cacheado):
    """Chave fixa trocada por um token de vida curta, sem formulario.

    O Safrapay recebe o MerchantToken cru no `Authorization` (sem `Bearer` e sem
    corpo) e devolve `accessToken`, um JWT de 30 minutos sem `expires_in`. O
    refresh token que vem junto e ignorado: com varios processos, pedir de novo
    com a chave e mais simples que guardar um refresh que muda a cada uso.
    """

    def __init__(
        self,
        *,
        chave: str,
        cabecalho: str = "Authorization",
        campo_token: str = "accessToken",
        duracao_s: int = 1800,
        **comum: Any,
    ) -> None:
        super().__init__(**comum)
        self._chave = chave
        self._cabecalho = cabecalho
        self._campo_token = campo_token
        self._duracao_s = duracao_s

    def _formulario(self) -> dict[str, str]:
        return {}

    def _argumentos_post(self, dados: dict[str, str]) -> dict[str, Any]:
        return {"headers": {**self._cabecalhos_pedido(), self._cabecalho: self._chave}}

    def _recusa_definitiva(self, status: int, codigo: str | None) -> bool:
        # Nao e OAuth2: nao ha `error` no corpo. A unica entrada e a chave, e um
        # 401 nessa troca quer dizer que a propria chave foi recusada.
        return status == 401 or super()._recusa_definitiva(status, codigo)

    def _ler_token(self, corpo: Any) -> tuple[str, Any]:
        valor = corpo[self._campo_token]
        if not isinstance(valor, str) or not valor:
            raise KeyError(self._campo_token)
        return valor, self._duracao_s


class TokenEstatico(Autenticador):
    """Token fixo, para sandbox que o entrega pronto no portal (Sicoob)."""

    def __init__(self, token: str) -> None:
        self._token = token

    def __repr__(self) -> str:
        return "TokenEstatico(***)"

    async def cabecalhos(
        self, escopo: str | None, client: httpx.AsyncClient
    ) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}"}


class ChaveApi(Autenticador):
    """Chave fixa num cabecalho proprio (Asaas: `access_token`)."""

    def __init__(self, cabecalho: str, valor: str) -> None:
        self._cabecalho = cabecalho
        self._valor = valor

    def __repr__(self) -> str:
        return f"ChaveApi({self._cabecalho!r}, ***)"

    async def cabecalhos(
        self, escopo: str | None, client: httpx.AsyncClient
    ) -> dict[str, str]:
        return {self._cabecalho: self._valor}
