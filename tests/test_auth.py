import asyncio

import httpx
import pytest

from brbank.auth import (
    ERROS_OAUTH_DEFINITIVOS,
    TENTATIVAS_TOKEN,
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


# --- recusa do token (definitiva x transitoria) --------------------------------


def servidor_token(respostas, **kw):
    """Servidor de token que responde `respostas` em ordem (a ultima se repete)."""
    pedidos = []
    esperas = []

    async def responder(pedido):
        pedidos.append(pedido)
        return respostas[min(len(pedidos), len(respostas)) - 1]

    async def esperar(segundos):
        esperas.append(segundos)

    cliente = httpx.AsyncClient(transport=httpx.MockTransport(responder))
    argumentos = {
        "conta": "c",
        "url_token": "https://banco.test/token",
        "client_id": "id-sintetico",
        "client_secret": "SEGREDO-X",
        "dormir": esperar,
        **kw,
    }
    classe = argumentos.pop("classe", OAuth2ClientCredentials)
    return classe(**argumentos), cliente, pedidos, esperas


def concedido():
    return httpx.Response(200, json={"access_token": "tok-1", "expires_in": 300})


async def test_4xx_transitorio_repete_ate_conceder_o_token():
    auth, cliente, pedidos, esperas = servidor_token([httpx.Response(400), concedido()])
    cabecalhos_lidos = await auth.cabecalhos(None, cliente)
    assert cabecalhos_lidos == {"Authorization": "Bearer tok-1"}
    assert len(pedidos) == 2
    assert esperas == [0.5]


async def test_4xx_repetido_sem_corpo_vira_indisponivel():
    auth, cliente, pedidos, esperas = servidor_token([httpx.Response(400)])
    with pytest.raises(Indisponivel) as exc:
        await auth.cabecalhos(None, cliente)
    assert exc.value.retryable
    assert not isinstance(exc.value, Validacao)
    assert exc.value.status_http == 400
    assert "HTTP 400" in str(exc.value)
    assert len(pedidos) == TENTATIVAS_TOKEN == 3
    assert esperas == [0.5, 1.0]


@pytest.mark.parametrize("status", [400, 401, 403, 404, 408])
@pytest.mark.parametrize(
    "corpo",
    [None, {"error": "invalid_request"}, {"error": "new_error"}, {"message": "x"}],
)
async def test_4xx_sem_erro_definitivo_e_transitorio(status, corpo):
    resposta = httpx.Response(status, json=corpo) if corpo else httpx.Response(status)
    auth, cliente, pedidos, _ = servidor_token([resposta])
    with pytest.raises(Indisponivel):
        await auth.cabecalhos(None, cliente)
    assert len(pedidos) == 3


async def test_invalid_client_levanta_credenciais_recusadas_sem_repetir():
    resposta = httpx.Response(
        401,
        json={"error": "invalid_client", "error_description": "Client unknown"},
    )
    auth, cliente, pedidos, esperas = servidor_token([resposta, concedido()])
    with pytest.raises(CredenciaisRecusadas) as exc:
        await auth.cabecalhos(None, cliente)
    assert isinstance(exc.value, Validacao)
    assert not exc.value.retryable
    assert exc.value.status_http == 401
    assert exc.value.erro_oauth == "invalid_client"
    assert exc.value.descricao_erro_oauth == "Client unknown"
    assert "HTTP 401" in str(exc.value)
    assert "invalid_client" in str(exc.value)
    assert "Client unknown" in str(exc.value)
    assert exc.value.resposta_bruta["error"] == "invalid_client"
    assert len(pedidos) == 1
    assert esperas == []


@pytest.mark.parametrize("codigo_oauth", sorted(ERROS_OAUTH_DEFINITIVOS))
async def test_erros_oauth_definitivos(codigo_oauth):
    resposta = httpx.Response(400, json={"error": codigo_oauth.upper()})
    auth, cliente, pedidos, _ = servidor_token([resposta])
    with pytest.raises(CredenciaisRecusadas) as exc:
        await auth.cabecalhos(None, cliente)
    assert exc.value.erro_oauth == codigo_oauth
    assert len(pedidos) == 1


@pytest.mark.parametrize("status", [429, 500, 502, 503])
async def test_429_e_5xx_ficam_indisponivel_sem_repetir(status):
    auth, cliente, pedidos, esperas = servidor_token(
        [httpx.Response(status), concedido()]
    )
    with pytest.raises(Indisponivel, match="indisponivel") as exc:
        await auth.cabecalhos(None, cliente)
    assert exc.value.status_http == status
    assert len(pedidos) == 1
    assert esperas == []


async def test_uma_tentativa_de_token_nao_repete():
    auth, cliente, pedidos, esperas = servidor_token(
        [httpx.Response(400), concedido()], tentativas_token=1
    )
    with pytest.raises(Indisponivel):
        await auth.cabecalhos(None, cliente)
    assert len(pedidos) == 1
    assert esperas == []


async def test_recusa_definitiva_nao_vaza_segredos():
    resposta = httpx.Response(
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
            "eco": {"Authorization": "Bearer TOKEN-VAZADO"},
        },
    )
    auth, cliente, _, _ = servidor_token([resposta])
    with pytest.raises(CredenciaisRecusadas) as exc:
        await auth.cabecalhos(None, cliente)
    textos = [str(exc.value), repr(exc.value.resposta_bruta)]
    textos.append(str(exc.value.descricao_erro_oauth))
    for texto in textos:
        for segredo in (
            "SEGREDO-X",
            "TOKEN-VAZADO",
            "REFRESH-VAZADO",
            "SENHA-VAZADA",
            "QUJDOlNFR1JFRE8",
        ):
            assert segredo not in texto


async def test_recusa_transitoria_com_eco_em_texto_nao_vaza_segredos():
    credencial_basic = "aWQtc2ludGV0aWNvOlNFR1JFRE8tWA=="
    eco = (
        "rejected: client_id=id-sintetico&client_secret=SEGREDO-X"
        f"&grant_type=client_credentials Authorization: Basic {credencial_basic} "
        + "x"
        * 2000
    )
    auth, cliente, _, _ = servidor_token(
        [httpx.Response(403, text=eco)], classe=OAuth2ClientCredentialsBasic
    )
    with pytest.raises(Indisponivel) as exc:
        await auth.cabecalhos(None, cliente)
    bruta = exc.value.resposta_bruta
    assert isinstance(bruta, str)
    assert len(bruta) < 600
    for texto in (str(exc.value), bruta):
        assert "SEGREDO-X" not in texto
        assert credencial_basic not in texto


async def test_credenciais_recusadas_e_exportada():
    import brbank

    assert brbank.CredenciaisRecusadas is CredenciaisRecusadas
    assert issubclass(CredenciaisRecusadas, Validacao)
