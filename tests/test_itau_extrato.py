from datetime import date
from decimal import Decimal

import httpx
import pytest

from brbank import CapacidadeExtrato, ContaBancaria, Sinal, TipoSaldo, Validacao
from brbank.adapters.itau_extrato import ItauExtratoAdapter, ItauExtratoConfig

CONTA = ContaBancaria(agencia="1500", conta="123456", digito="7")
POUPANCA = ContaBancaria(agencia="1500", conta="123456", digito="7", poupanca=True)


def evento(**campos):
    base = {
        "id": "104e2ce6-4b1d-3fba-adf0-694fde806773",
        "type": "lancamento",
        "operation": "C",
        "reversal": False,
        "date": {"event": "2024-04-25T02:59:00Z", "accounting": "2024-04-24"},
        "literal": {
            "code": "9507",
            "shortened": "SISPAG PIX",
            "complete": "SISPAG PIX PIX",
        },
        "amount": {"value": 500.00, "currency": "BRL"},
        "counterpart": {
            "agency": "0001",
            "account": "12345",
            "digit": "6",
            "document": "***.456.789-**",
            "ispb": "60701190",
        },
        "origin": {"identifier": "E2E123", "type": "PIX", "operation": "PIX_EMISSAO"},
    }
    base.update(campos)
    return base


class Falso:
    def __init__(self, paginas):
        self.paginas = paginas
        self.pedidos: list[httpx.Request] = []
        self.tokens: list[httpx.Request] = []

    def tratar(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/api/oauth/jwt"):
            self.tokens.append(request)
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 300})
        self.pedidos.append(request)
        pagina = int(request.url.params.get("page", "1"))
        corpo = self.paginas.get(pagina)
        if corpo is None:
            return httpx.Response(404, json={"message": "nao achei"})
        return httpx.Response(200, json=corpo)


def adapter(falso, **extra):
    config = ItauExtratoConfig(
        conta="c1",
        client_id="id-api",
        client_secret="segredo-xyz",
        ambiente="sandbox",
        **extra,
    )
    client = httpx.AsyncClient(transport=httpx.MockTransport(falso.tratar))
    return ItauExtratoAdapter(config, client=client, correlacao=lambda: "corr-1")


def test_exige_certificado_em_producao_e_nao_vaza_segredo():
    config = ItauExtratoConfig(
        conta="c1", client_id="id-api", client_secret="segredo-xyz"
    )
    assert "segredo-xyz" not in repr(config)
    assert ItauExtratoAdapter.validado_sandbox is False
    assert (
        ItauExtratoAdapter.capacidades_extrato
        == CapacidadeExtrato.LANCAMENTOS | CapacidadeExtrato.SALDO
    )
    with pytest.raises(Validacao, match="mTLS"):
        ItauExtratoAdapter(config)
    sandbox = ItauExtratoConfig(
        conta="c1", client_id="id", client_secret="s", ambiente="sandbox"
    )
    assert sandbox.base.endswith("/sandbox/account-statement/v1")
    assert sandbox.endereco_token.endswith("/api/oauth/jwt")


async def test_separa_saldo_de_lancamento_e_pagina():
    falso = Falso(
        {
            1: {
                "data": [
                    {
                        "events": [
                            evento(),
                            evento(id="b", operation="D", amount={"value": 20}),
                        ],
                        "balances": [
                            {
                                "type": "saldo_disponivel",
                                "date": {"event": "2024-04-24T23:59:59-03:00"},
                                "literal": {"complete": "SALDO TOTAL DISPONIVEL DIA"},
                                "amount": {"value": 63.97, "currency": "BRL"},
                            },
                            {
                                "type": "saldo_bloqueado",
                                "amount": {"value": 10, "currency": "BRL"},
                            },
                        ],
                    }
                ],
                "pagination": {
                    "links": {
                        "next": "/statements/150001234567?page=2",
                        "previous": "",
                    },
                    "page": 1,
                    "total_pages": 2,
                    "page_size": 100,
                },
            },
            2: {
                "data": [
                    {
                        "events": [],
                        "balances": [
                            {
                                "type": "saldo_total",
                                "amount": {"value": -5, "currency": "BRL"},
                            }
                        ],
                    }
                ],
                "pagination": {
                    "links": {"next": "", "previous": "/statements/x?page=1"}
                },
            },
        }
    )
    ad = adapter(falso)
    primeira = await ad.listar_lancamentos(CONTA, date(2024, 4, 1), date(2024, 4, 30))
    pedido = falso.pedidos[0]
    assert pedido.url.path.endswith("/statements/150001234567")
    assert pedido.url.params["type"] == "current_account"
    assert pedido.url.params["start_date"] == "2024-04-01"
    assert pedido.url.params["end_date"] == "2024-04-30"
    assert pedido.url.params["page"] == "1"
    assert pedido.url.params["page_size"] == "100"
    assert pedido.headers["x-itau-apikey"] == "id-api"
    assert pedido.headers["x-itau-correlationID"] == "corr-1"
    assert pedido.headers["x-itau-flowID"] == "corr-1"
    corpo_token = falso.tokens[0].content.decode()
    assert "scope=" not in corpo_token
    assert "segredo-xyz" not in str(pedido.url)

    assert [s.tipo for s in primeira.saldos] == [TipoSaldo.FINAL]
    assert primeira.saldos[0].valor == Decimal("63.97")
    assert primeira.saldos[0].data == date(2024, 4, 24)
    credito, debito = primeira.lancamentos
    assert credito.sinal is Sinal.CREDITO and credito.valor == Decimal("500.00")
    assert credito.data == date(2024, 4, 24)
    assert credito.descricao == "SISPAG PIX PIX"
    assert credito.historico == "9507"
    assert credito.documento == "E2E123"
    assert credito.contrapartida_banco == "60701190"
    assert credito.contrapartida_agencia == "0001"
    assert credito.contrapartida_conta == "123456"
    assert debito.valor_assinado == Decimal("-20.00")
    assert primeira.cursor_proximo == "2"

    segunda = await ad.listar_lancamentos(
        CONTA, date(2024, 4, 1), date(2024, 4, 30), primeira.cursor_proximo
    )
    assert segunda.lancamentos == ()
    assert segunda.saldos[0].tipo is TipoSaldo.FINAL
    assert segunda.saldos[0].valor == Decimal("-5.00")
    assert segunda.saldos[0].data == date(2024, 4, 30)
    assert segunda.cursor_proximo is None
    assert falso.pedidos[1].url.params["page"] == "2"


async def test_id_nao_muda_quando_o_id_do_evento_muda():
    comum = {
        "type": "lancamento",
        "operation": "C",
        "date": {"accounting": "2024-04-24"},
        "literal": {"code": "9507", "complete": "SISPAG PIX PIX"},
        "amount": {"value": 10},
    }
    antes = Falso({1: {"data": [{"events": [evento(**comum, id=None)]}]}})
    depois = Falso({1: {"data": [{"events": [evento(**comum, id="novo")]}]}})
    periodo = (CONTA, date(2024, 4, 24), date(2024, 4, 24))
    (a,) = (await adapter(antes).listar_lancamentos(*periodo)).lancamentos
    (b,) = (await adapter(depois).listar_lancamentos(*periodo)).lancamentos
    assert a.id_lancamento == b.id_lancamento
    assert b.id_transacao == "novo"


async def test_id_nao_muda_com_a_escrita_do_valor():
    ids = set()
    for amount in ({"value": 10}, {"value": 10.0, "currency": "BRL"}):
        falso = Falso({1: {"data": [{"events": [evento(amount=amount)]}]}})
        pagina = await adapter(falso).listar_lancamentos(
            CONTA, date(2024, 4, 24), date(2024, 4, 24)
        )
        ids.add(pagina.lancamentos[0].id_lancamento)
    assert len(ids) == 1


async def test_poupanca_pede_savings_account():
    falso = Falso({1: {"data": [{"events": [], "balances": []}]}})
    await adapter(falso).listar_lancamentos(
        POUPANCA, date(2024, 4, 1), date(2024, 4, 2)
    )
    assert falso.pedidos[0].url.params["type"] == "savings_account"


async def test_periodo_invertido_e_dac_invalido_nao_chamam_a_rede():
    falso = Falso({})
    with pytest.raises(Validacao, match="invertido"):
        await adapter(falso).listar_lancamentos(
            CONTA, date(2024, 4, 9), date(2024, 4, 1)
        )
    with pytest.raises(Validacao, match="DAC"):
        await adapter(falso).listar_lancamentos(
            ContaBancaria(agencia="1500", conta="123456", digito="X"),
            date(2024, 4, 1),
            date(2024, 4, 2),
        )
    assert falso.pedidos == [] and falso.tokens == []


async def test_lancamento_sem_sinal_e_recusado():
    falso = Falso({1: {"data": [{"events": [evento(operation="")]}]}})
    with pytest.raises(Validacao, match="sinal"):
        await adapter(falso).listar_lancamentos(
            CONTA, date(2024, 4, 1), date(2024, 4, 30)
        )
