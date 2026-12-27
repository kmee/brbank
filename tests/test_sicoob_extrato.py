from datetime import date
from decimal import Decimal

import httpx
import pytest

from brbank import CapacidadeExtrato, ContaBancaria, Sinal, TipoSaldo, Validacao
from brbank.adapters.sicoob_extrato import SicoobExtratoAdapter, SicoobExtratoConfig

CONTA = ContaBancaria(agencia="4321", conta="351500", digito="1")
HOJE = date(2026, 12, 5)


def transacao(**campos):
    base = {
        "transactionId": "",
        "tipo": "CREDITO",
        "valor": "150.50",
        "data": "2026-10-09T10:00:00",
        "dataLote": "2026-10-09",
        "descricao": "PIX RECEBIDO",
        "numeroDocumento": "123",
        "cpfCnpj": "95127446000198",
        "descInfComplementar": "fulano",
    }
    base.update(campos)
    return base


class Falso:
    def __init__(self, corpo, status=200):
        self.corpo = corpo
        self.status = status
        self.pedidos: list[httpx.Request] = []
        self.tokens: list[httpx.Request] = []

    def tratar(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/protocol/openid-connect/token"):
            self.tokens.append(request)
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 300})
        self.pedidos.append(request)
        return httpx.Response(self.status, json=self.corpo)


def adapter(falso, **extra):
    config = SicoobExtratoConfig(
        conta="c1",
        client_id="id-sicoob",
        ambiente="sandbox",
        **extra,
    )
    client = httpx.AsyncClient(transport=httpx.MockTransport(falso.tratar))
    return SicoobExtratoAdapter(config, client=client, hoje=lambda: HOJE)


def extrato(**resultado):
    base = {
        "saldoAtual": "1130.50",
        "saldoAnterior": "1000.00",
        "saldoBloqueado": "10.00",
        "saldoLimite": "500.00",
        "saldoBloqueioJudicial": "0",
        "transacoes": [
            transacao(),
            transacao(
                tipo="DEBITO",
                valor="20.00",
                numeroDocumento="124",
                transactionId="tx-2",
            ),
        ],
    }
    base.update(resultado)
    return {"resultado": base, "mensagens": []}


def test_exige_certificado_em_producao_e_nao_vaza_token():
    config = SicoobExtratoConfig(
        conta="c1", client_id="id-sicoob", token_sandbox="tok-secreto"
    )
    assert "tok-secreto" not in repr(config)
    assert SicoobExtratoAdapter.validado_sandbox is False
    assert (
        SicoobExtratoAdapter.capacidades_extrato
        == CapacidadeExtrato.LANCAMENTOS | CapacidadeExtrato.SALDO
    )
    with pytest.raises(Validacao, match="mTLS"):
        SicoobExtratoAdapter(SicoobExtratoConfig(conta="c1", client_id="id"))


async def test_separa_saldo_de_lancamento():
    falso = Falso(extrato())
    pagina = await adapter(falso).listar_lancamentos(
        CONTA, date(2026, 10, 1), date(2026, 10, 9)
    )
    pedido = falso.pedidos[0]
    assert pedido.url.path.endswith("/conta-corrente/v4/extrato/10/2026")
    assert pedido.url.params["numeroContaCorrente"] == "3515001"
    assert pedido.url.params["diaInicial"] == "1"
    assert pedido.url.params["diaFinal"] == "9"
    assert pedido.url.params["agruparCNAB"] == "false"
    assert pedido.headers["client_id"] == "id-sicoob"
    corpo_token = falso.tokens[0].content.decode()
    assert "scope=cco_extrato" in corpo_token
    assert "client_secret" not in corpo_token

    assert [s.tipo for s in pagina.saldos] == [TipoSaldo.ANTERIOR, TipoSaldo.FINAL]
    assert pagina.saldos[0].valor == Decimal("1000.00")
    assert pagina.saldos[0].data == date(2026, 10, 1)
    assert pagina.saldos[1].valor == Decimal("1130.50")
    assert pagina.saldos[1].data == date(2026, 10, 9)
    credito, debito = pagina.lancamentos
    assert credito.sinal is Sinal.CREDITO and credito.valor == Decimal("150.50")
    assert credito.descricao == "PIX RECEBIDO"
    assert credito.data == date(2026, 10, 9)
    assert credito.complemento == "fulano"
    assert credito.contrapartida_documento == "95127446000198"
    assert debito.valor_assinado == Decimal("-20.00")
    assert debito.id_transacao == "tx-2"
    assert credito.id_lancamento != debito.id_lancamento
    assert pagina.cursor_proximo is None


async def test_id_nao_muda_quando_o_banco_preenche_transaction_id():
    antes = Falso(extrato(transacoes=[transacao()]))
    depois = Falso(extrato(transacoes=[transacao(transactionId="tx-1")]))
    periodo = (CONTA, date(2026, 10, 9), date(2026, 10, 9))
    (a,) = (await adapter(antes).listar_lancamentos(*periodo)).lancamentos
    (b,) = (await adapter(depois).listar_lancamentos(*periodo)).lancamentos
    assert a.id_lancamento == b.id_lancamento
    assert (a.id_transacao, b.id_transacao) == (None, "tx-1")


def test_divide_o_periodo_por_mes():
    dividir = SicoobExtratoAdapter.dividir_periodo
    assert dividir(date(2026, 11, 20), date(2027, 1, 5)) == (
        (date(2026, 11, 20), date(2026, 11, 30)),
        (date(2026, 12, 1), date(2026, 12, 31)),
        (date(2027, 1, 1), date(2027, 1, 5)),
    )
    assert dividir(date(2026, 1, 2), date(2026, 1, 1)) == ()


async def test_id_nao_muda_com_a_escrita_do_valor():
    ids = set()
    for escrito in ("10.5", "10.50"):
        falso = Falso(extrato(transacoes=[transacao(valor=escrito)]))
        pagina = await adapter(falso).listar_lancamentos(
            CONTA, date(2026, 10, 9), date(2026, 10, 9)
        )
        ids.add(pagina.lancamentos[0].id_lancamento)
    assert len(ids) == 1


async def test_token_fixo_de_sandbox_nao_pede_oauth():
    falso = Falso(extrato(transacoes=[]))
    pagina = await adapter(falso, token_sandbox="tok-fixo").listar_lancamentos(
        CONTA, date(2026, 10, 9), date(2026, 10, 9)
    )
    assert falso.tokens == []
    assert falso.pedidos[0].headers["authorization"] == "Bearer tok-fixo"
    assert pagina.lancamentos == ()
    assert len(pagina.saldos) == 2


@pytest.mark.parametrize(
    ("desde", "ate", "trecho"),
    [
        (date(2026, 10, 9), date(2026, 10, 1), "invertido"),
        (date(2026, 10, 1), date(2026, 11, 1), "um mes"),
        (date(2026, 9, 1), date(2026, 9, 30), "3 meses"),
        (date(2027, 1, 1), date(2027, 1, 5), "futuro"),
    ],
)
async def test_periodo_invalido_nao_chama_a_rede(desde, ate, trecho):
    falso = Falso({})
    with pytest.raises(Validacao, match=trecho):
        await adapter(falso).listar_lancamentos(CONTA, desde, ate)
    assert falso.pedidos == [] and falso.tokens == []


async def test_cursor_nao_existe_e_tipo_desconhecido_e_recusado():
    falso = Falso(extrato())
    with pytest.raises(Validacao, match="nao pagina"):
        await adapter(falso).listar_lancamentos(
            CONTA, date(2026, 10, 1), date(2026, 10, 9), "2"
        )
    assert falso.pedidos == []
    ruim = Falso(extrato(transacoes=[transacao(tipo="ESTORNO")]))
    with pytest.raises(Validacao, match="CREDITO"):
        await adapter(ruim).listar_lancamentos(
            CONTA, date(2026, 10, 1), date(2026, 10, 9)
        )
