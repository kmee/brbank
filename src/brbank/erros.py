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
# Credencial ecoada num valor de Authorization ("Basic xyz", "Bearer xyz").
_CREDENCIAL_HTTP = re.compile(r"(?i)\b(basic|bearer)(\s+)[A-Za-z0-9._~+/=-]+")


def sem_segredos(texto: str) -> str:
    """Texto com os segredos ``chave=valor`` e as credenciais ``Basic``/``Bearer``
    mascarados."""
    texto = _PAR_SECRETO.sub(r"\1\2***", texto)
    return _CREDENCIAL_HTTP.sub(r"\1\2***", texto)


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
    """O servidor de token recusou as credenciais de vez.

    Levantada so quando o banco responde ao pedido de token com um erro da RFC
    6749, secao 5.2, que nao some pedindo de novo: ``invalid_client``,
    ``unauthorized_client``, ``invalid_grant``, ``invalid_scope`` ou
    ``unsupported_grant_type``. Alguem precisa corrigir a credencial (client id,
    secret, refresh token, certificado, escopo liberado no portal do banco) antes
    de a chamada funcionar, entao ``retryable`` fica ``False``.

    Recusa de token sem um desses erros (sem corpo, erro desconhecido,
    ``invalid_request``, 403, 404...) e tratada como talvez transitoria e termina
    como :class:`Indisponivel`.

    Subclasse de :class:`Validacao`, entao ``except Validacao`` continua pegando.
    Quem enfileira trabalho (ex.: o modulo Odoo) pode pega-la antes para manter a
    tarefa na fila e avisar uma pessoa em vez de rejeita-la.

    Atributos: ``status_http`` (status HTTP da resposta de token),
    ``resposta_bruta`` (o corpo da resposta, mascarado, sem tokens nem segredos),
    ``erro_oauth`` e ``descricao_erro_oauth`` (os campos ``error`` e
    ``error_description`` do OAuth2, o segundo saneado; ``None`` quando nao vem).
    """

    def __init__(
        self,
        mensagem: str,
        *,
        erro_oauth: str | None = None,
        descricao_erro_oauth: str | None = None,
        **kw: Any,
    ) -> None:
        super().__init__(mensagem, **kw)
        self.erro_oauth = erro_oauth
        self.descricao_erro_oauth = descricao_erro_oauth


class NaoSuportado(Validacao):
    """O adapter nao declara a capacidade pedida."""


class Indisponivel(ErroBrbank):
    """429, 5xx ou erro de transporte."""

    retryable = True


class AdapterNaoEncontrado(ErroBrbank):
    """Nenhum pacote instalado registra o adapter pedido."""
