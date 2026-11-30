import asyncio

import httpx
import pytest

from brbank.auth import (
    DEFINITIVE_OAUTH_ERRORS,
    TOKEN_ATTEMPTS,
    OAuth2ClientCredentials,
    OAuth2ClientCredentialsBasic,
)
from brbank.erros import CredenciaisRecusadas, Indisponivel, Validacao


def montar(relogio):
    pedidos = []

    async def tratar(request):
        await asyncio.sleep(0)
        corpo = dict(p.split("=") for p in request.content.decode().split("&"))
        pedidos.append(corpo)
        return httpx.Response(
            200, json={"access_token": f"t{len(pedidos)}", "expires_in": 100}
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(tratar))
    auth = OAuth2ClientCredentials(
        conta="c",
        url_token="https://banco.test/token",
        client_id="i",
        client_secret="SEGREDO-X",
        escopos={"leitura": "x.read"},
        margem_s=10,
        relogio=relogio,
    )
    return auth, client, pedidos


async def test_chamadas_paralelas_pedem_um_token_so():
    auth, client, pedidos = montar(lambda: 0.0)
    resultados = await asyncio.gather(
        *(auth.cabecalhos("leitura", client) for _ in range(20))
    )
    assert len(pedidos) == 1
    assert pedidos[0]["scope"] == "x.read"
    assert {r["Authorization"] for r in resultados} == {"Bearer t1"}


async def test_cache_por_escopo_e_expiracao():
    agora = [0.0]
    auth, client, pedidos = montar(lambda: agora[0])
    await auth.cabecalhos("leitura", client)
    await auth.cabecalhos("escrita", client)
    assert len(pedidos) == 2
    agora[0] = 89.0  # vida = 100 - 10 = 90
    await auth.cabecalhos("leitura", client)
    assert len(pedidos) == 2
    agora[0] = 91.0
    await auth.cabecalhos("leitura", client)
    assert len(pedidos) == 3


async def test_repr_nao_vaza_segredo():
    auth, _, _ = montar(lambda: 0.0)
    assert "SEGREDO-X" not in repr(auth)


# --- token refusals (definitive vs transient) ---------------------------------


def token_endpoint(responses, **kw):
    """Token endpoint that answers `responses` in order (the last one repeats)."""
    requests = []
    sleeps = []

    async def handle(request):
        requests.append(request)
        return responses[min(len(requests), len(responses)) - 1]

    async def sleep(seconds):
        sleeps.append(seconds)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    kwargs = {
        "conta": "c",
        "url_token": "https://banco.test/token",
        "client_id": "id-sintetico",
        "client_secret": "SEGREDO-X",
        "dormir": sleep,
        **kw,
    }
    cls = kwargs.pop("cls", OAuth2ClientCredentials)
    return cls(**kwargs), client, requests, sleeps


def granted():
    return httpx.Response(200, json={"access_token": "tok-1", "expires_in": 300})


async def test_transient_4xx_is_retried_until_token_is_granted():
    auth, client, requests, sleeps = token_endpoint([httpx.Response(400), granted()])
    headers = await auth.cabecalhos(None, client)
    assert headers == {"Authorization": "Bearer tok-1"}
    assert len(requests) == 2
    assert sleeps == [0.5]


async def test_repeated_4xx_without_body_becomes_indisponivel():
    auth, client, requests, sleeps = token_endpoint([httpx.Response(400)])
    with pytest.raises(Indisponivel) as exc:
        await auth.cabecalhos(None, client)
    assert exc.value.retryable
    assert not isinstance(exc.value, Validacao)
    assert exc.value.status_http == 400
    assert "HTTP 400" in str(exc.value)
    assert len(requests) == TOKEN_ATTEMPTS == 3
    assert sleeps == [0.5, 1.0]


@pytest.mark.parametrize("status", [400, 401, 403, 404, 408])
@pytest.mark.parametrize(
    "body",
    [None, {"error": "invalid_request"}, {"error": "new_error"}, {"message": "x"}],
)
async def test_4xx_without_definitive_error_is_transient(status, body):
    response = httpx.Response(status, json=body) if body else httpx.Response(status)
    auth, client, requests, _ = token_endpoint([response])
    with pytest.raises(Indisponivel):
        await auth.cabecalhos(None, client)
    assert len(requests) == 3


async def test_invalid_client_raises_credenciais_recusadas_without_retry():
    response = httpx.Response(
        401,
        json={"error": "invalid_client", "error_description": "Client unknown"},
    )
    auth, client, requests, sleeps = token_endpoint([response, granted()])
    with pytest.raises(CredenciaisRecusadas) as exc:
        await auth.cabecalhos(None, client)
    assert isinstance(exc.value, Validacao)
    assert not exc.value.retryable
    assert exc.value.status_http == 401
    assert exc.value.oauth_error == "invalid_client"
    assert exc.value.oauth_error_description == "Client unknown"
    assert "HTTP 401" in str(exc.value)
    assert "invalid_client" in str(exc.value)
    assert "Client unknown" in str(exc.value)
    assert exc.value.resposta_bruta["error"] == "invalid_client"
    assert len(requests) == 1
    assert sleeps == []


@pytest.mark.parametrize("oauth_error_code", sorted(DEFINITIVE_OAUTH_ERRORS))
async def test_definitive_oauth_errors(oauth_error_code):
    response = httpx.Response(400, json={"error": oauth_error_code.upper()})
    auth, client, requests, _ = token_endpoint([response])
    with pytest.raises(CredenciaisRecusadas) as exc:
        await auth.cabecalhos(None, client)
    assert exc.value.oauth_error == oauth_error_code
    assert len(requests) == 1


@pytest.mark.parametrize("status", [429, 500, 502, 503])
async def test_429_and_5xx_stay_indisponivel_without_retry(status):
    auth, client, requests, sleeps = token_endpoint([httpx.Response(status), granted()])
    with pytest.raises(Indisponivel, match="indisponivel") as exc:
        await auth.cabecalhos(None, client)
    assert exc.value.status_http == status
    assert len(requests) == 1
    assert sleeps == []


async def test_single_token_attempt_does_not_retry():
    auth, client, requests, sleeps = token_endpoint(
        [httpx.Response(400), granted()], token_attempts=1
    )
    with pytest.raises(Indisponivel):
        await auth.cabecalhos(None, client)
    assert len(requests) == 1
    assert sleeps == []


async def test_definitive_refusal_does_not_leak_secrets():
    response = httpx.Response(
        401,
        json={
            "error": "invalid_client",
            "error_description": (
                "bad client_secret=SEGREDO-X for Basic QUJDOlNFR1JFRE8="
            ),
            "client_secret": "SEGREDO-X",
            "access_token": "TOKEN-VAZADO",
            "refresh_token": "REFRESH-VAZADO",
            "password": "SENHA-VAZADA",
            "echo": {"Authorization": "Bearer TOKEN-VAZADO"},
        },
    )
    auth, client, _, _ = token_endpoint([response])
    with pytest.raises(CredenciaisRecusadas) as exc:
        await auth.cabecalhos(None, client)
    texts = [str(exc.value), repr(exc.value.resposta_bruta)]
    texts.append(str(exc.value.oauth_error_description))
    for text in texts:
        for secret in (
            "SEGREDO-X",
            "TOKEN-VAZADO",
            "REFRESH-VAZADO",
            "SENHA-VAZADA",
            "QUJDOlNFR1JFRE8",
        ):
            assert secret not in text


async def test_transient_refusal_with_text_echo_does_not_leak_secrets():
    basic = "aWQtc2ludGV0aWNvOlNFR1JFRE8tWA=="
    echo = (
        "rejected: client_id=id-sintetico&client_secret=SEGREDO-X"
        f"&grant_type=client_credentials Authorization: Basic {basic} " + "x" * 2000
    )
    auth, client, _, _ = token_endpoint(
        [httpx.Response(403, text=echo)], cls=OAuth2ClientCredentialsBasic
    )
    with pytest.raises(Indisponivel) as exc:
        await auth.cabecalhos(None, client)
    raw = exc.value.resposta_bruta
    assert isinstance(raw, str)
    assert len(raw) < 600
    for text in (str(exc.value), raw):
        assert "SEGREDO-X" not in text
        assert basic not in text


async def test_credenciais_recusadas_is_exported():
    import brbank

    assert brbank.CredenciaisRecusadas is CredenciaisRecusadas
    assert issubclass(CredenciaisRecusadas, Validacao)
