"""Erros canonicos (B8). A resposta bruta chega sempre mascarada."""

import re
from typing import Any

from brbank.mascara import mascarar

# Chaves que os bancos usam para explicar a recusa, no corpo de erro:
# BB (erros[].mensagem, providencia), Bradesco (mensagem, errors,
# errosValidacao[].erros), Pix do BACEN, RFC 7807 (detail, violacoes[].razao) e os
# genericos (message, detalhe).
_CHAVES_MOTIVO = frozenset(
    {
        "mensagem",
        "message",
        "providencia",
        "detail",
        "detalhe",
        "descricao",
        "description",
        "error_description",
        "razao",
        "erros",
        "errors",
    }
)
_MAX_MOTIVOS = 4
_MAX_MOTIVO = 400
# Um banco que ecoa a requisicao no erro nao pode levar segredo para a tela.
_PAR_SECRETO = re.compile(
    r"(?i)\b(client_secret|client_id|access_token|refresh_token|id_token"
    r"|client_assertion|assertion|token|password|senha)"
    r"(\s*[=:]\s*)[^&\s\"',;]+"
)
# Credentials echoed in an Authorization-like value ("Basic xyz", "Bearer xyz").
_HTTP_CREDENTIAL = re.compile(r"(?i)\b(basic|bearer)(\s+)[A-Za-z0-9._~+/=-]+")


def without_secrets(text: str) -> str:
    """Text with ``key=value`` secrets and ``Basic``/``Bearer`` credentials masked."""
    text = _PAR_SECRETO.sub(r"\1\2***", text)
    return _HTTP_CREDENTIAL.sub(r"\1\2***", text)


def motivo_do_banco(corpo: Any) -> str:
    """Texto curto com o motivo que o banco deu, lido do corpo de erro ja mascarado.

    Le so as chaves de mensagem conhecidas, sem repetir texto, e devolve vazio quando
    o corpo nao explica nada.
    """
    achados: list[str] = []

    def guardar(texto: str) -> None:
        texto = " ".join(texto.split())
        if texto and texto not in achados:
            achados.append(_PAR_SECRETO.sub(r"\1\2***", texto))

    def andar(valor: Any, sob_motivo: bool) -> None:
        if len(achados) >= _MAX_MOTIVOS:
            return
        if isinstance(valor, dict):
            for chave, item in valor.items():
                andar(item, isinstance(chave, str) and chave.lower() in _CHAVES_MOTIVO)
        elif isinstance(valor, list | tuple):
            for item in valor:
                andar(item, sob_motivo)
        elif isinstance(valor, str) and sob_motivo:
            guardar(valor)

    andar(corpo, False)
    texto = "; ".join(achados[:_MAX_MOTIVOS])
    if len(texto) > _MAX_MOTIVO:
        texto = texto[: _MAX_MOTIVO - 3] + "..."
    return texto


class ErroBrbank(Exception):
    """Base. `retryable` diz se repetir a mesma chamada pode funcionar."""

    retryable: bool = False

    def __init__(
        self,
        mensagem: str,
        *,
        resposta_bruta: Any = None,
        status_http: int | None = None,
        retryable: bool | None = None,
    ) -> None:
        super().__init__(mensagem)
        self.mensagem = mensagem
        self.status_http = status_http
        self.resposta_bruta = mascarar(resposta_bruta)
        if retryable is not None:
            self.retryable = retryable

    def __str__(self) -> str:
        return self.mensagem


class Duplicado(ErroBrbank):
    """O banco ja tem o titulo. Quem captura deve consultar, nao falhar."""

    def __init__(self, mensagem: str, *, id_banco: str | None = None, **kw: Any):
        super().__init__(mensagem, **kw)
        self.id_banco = id_banco


class Validacao(ErroBrbank):
    """Dado recusado (por nos ou pelo banco): repetir igual falha igual."""


class CredenciaisRecusadas(Validacao):
    """The token endpoint refused the credentials for good.

    Raised only when the bank answers the token request with an RFC 6749
    section 5.2 error that does not go away by asking again: ``invalid_client``,
    ``unauthorized_client``, ``invalid_grant``, ``invalid_scope`` or
    ``unsupported_grant_type``. Someone has to fix the credentials (client id,
    secret, refresh token, certificate, scope enabled in the bank portal) before
    the call can work, so ``retryable`` stays ``False``.

    A token refusal without such an error (no body, unknown error,
    ``invalid_request``, 403, 404...) is treated as possibly transient and ends
    as :class:`Indisponivel` instead.

    Subclass of :class:`Validacao`, so ``except Validacao`` still catches it.
    Callers that queue work (e.g. the Odoo module) can catch it first to keep
    the job queued and warn a person instead of rejecting it.

    Attributes: ``status_http`` (the HTTP status of the token response),
    ``resposta_bruta`` (the response body, masked, with tokens and secrets
    removed), ``oauth_error`` and ``oauth_error_description`` (the OAuth2
    ``error`` and ``error_description`` fields, the latter sanitized; ``None``
    when absent).
    """

    def __init__(
        self,
        mensagem: str,
        *,
        oauth_error: str | None = None,
        oauth_error_description: str | None = None,
        **kw: Any,
    ) -> None:
        super().__init__(mensagem, **kw)
        self.oauth_error = oauth_error
        self.oauth_error_description = oauth_error_description


class NaoSuportado(Validacao):
    """O adapter nao declara a capacidade pedida."""


class Indisponivel(ErroBrbank):
    """429, 5xx ou erro de transporte."""

    retryable = True


class AdapterNaoEncontrado(ErroBrbank):
    """Nenhum pacote instalado registra o adapter pedido."""
