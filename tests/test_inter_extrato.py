from datetime import date, datetime
from decimal import Decimal

import httpx
import pytest

from brbank import (
    AdapterExtrato,
    AdapterNaoEncontrado,
    CapacidadeExtrato,
    ContaBancaria,
    NaoSuportado,
    Sinal,
    TipoSaldo,
    Validacao,
    listar_adapters_extrato,
    obter_classe_extrato,
)
from brbank.adapters.bb_extrato import BancoDoBrasilExtratoAdapter
from brbank.adapters.inter_extrato import InterExtratoAdapter, InterExtratoConfig
from brbank.adapters.itau_extrato import ItauExtratoAdapter
from brbank.adapters.sicoob_extrato import SicoobExtratoAdapter

CONTA = ContaBancaria(agencia="0001", conta="1234567", digito="8")
PERIODO = (CONTA, date(2026, 10, 1), date(2026, 10, 9))


def transacao(**campos):
    base = {
        "idTransacao": "",
        "dataInclusao": "2026-10-09",
        "dataTransacao": "2026-10-09",
        "tipoTransacao": "PIX",
        "tipoOperacao": "C",
        "valor": "150.50",
        "titulo": "Pix recebido",
        "descricao": "fulano",
        "numeroDocumento": "123",
        "detalhes": {
            "cpfCnpjPagador": "95127446000198",
            "nomePagador": "Fulano",
            "endToEndId": "E00416968202206201436ghzKRVgnb7A",
        },
    }
    base.update(campos)
    return base


class Falso:
    def __init__(self, paginas, saldos=None):
        self.paginas = paginas
        self.saldos = saldos or {}
        self.pedidos: list[httpx.Request] = []
        self.tokens: list[httpx.Request] = []

    def tratar(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/oauth/v2/token"):
            self.tokens.append(request)
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 600})
        self.pedidos.append(request)
        if request.url.path.endswith("/saldo"):
            dia = request.url.params.get("dataSaldo")
            corpo = self.saldos.get(dia)
            if corpo is None:
                return httpx.Response(404, json={"title": "nao achei"})
            return httpx.Response(200, json=corpo)
        pagina = int(request.url.params.get("pagina", "0"))
        corpo = self.paginas.get(pagina)
        if corpo is None:
            return httpx.Response(404, json={"title": "nao achei"})
        return httpx.Response(200, json=corpo)


def adapter(falso, **extra):
    config = InterExtratoConfig(
        conta="c1",
        client_id="id",
        client_secret="segredo-xyz",
        ambiente="sandbox",
        **{"requisicoes_por_segundo": None, **extra},
    )
    client = httpx.AsyncClient(transport=httpx.MockTransport(falso.tratar))
    return InterExtratoAdapter(config, client=client)


def test_exige_certificado_e_nao_vaza_segredo():
    config = InterExtratoConfig(
        conta="c1",
        client_id="id",
        client_secret="segredo-xyz",
        ambiente="sandbox",
    )
    assert "segredo-xyz" not in repr(config)
    assert InterExtratoAdapter.validado_sandbox is False
    assert issubclass(InterExtratoAdapter, AdapterExtrato)
    assert (
        InterExtratoAdapter.capacidades_extrato
        == CapacidadeExtrato.LANCAMENTOS
        | CapacidadeExtrato.SALDO
        | CapacidadeExtrato.POSICAO
    )
    with pytest.raises(Validacao, match="mTLS"):
        InterExtratoAdapter(config)
    with pytest.raises(Validacao, match="zero a esquerda"):
        InterExtratoConfig(
            conta="c1",
            client_id="id",
            client_secret="s",
            conta_corrente="0123",
            ambiente="sandbox",
        )


def test_registro_de_adapters_de_extrato():
    assert set(listar_adapters_extrato()) == {"bb", "inter", "itau", "sicoob"}
    assert obter_classe_extrato("bb") is BancoDoBrasilExtratoAdapter
    assert obter_classe_extrato("inter") is InterExtratoAdapter
    assert obter_classe_extrato("itau") is ItauExtratoAdapter
    assert obter_classe_extrato("sicoob") is SicoobExtratoAdapter
    with pytest.raises(AdapterNaoEncontrado, match="extrato"):
        obter_classe_extrato("nenhum")


async def test_dados_do_pagamento_para_o_recibo():
    pix = {
        "tipoOperacao": "D",
        "dataInclusao": "2026-10-09 17:34:05.663",
        "detalhes": {
            "nomeRecebedor": "Fornecedor Ficticio",
            "cpfCnpjRecebedor": "95127446000198",
            "nomeEmpresaRecebedor": "Banco Ficticio S.A.",
            "nomePagador": "Pagadora Ficticia",
            "nomeEmpresaPagador": "Banco Inter",
            "endToEndId": "E00416968202206201436ghzKRVgnb7A",
        },
    }
    boleto = {
        "tipoOperacao": "D",
        "tipoTransacao": "PAGAMENTO",
        "detalhes": {
            "empresaEmissora": "Banco Ficticio S.A.",
            "nomeDestinatario": "Fornecedor Ficticio",
            "codBarras": "10491916300000013453395782000100040000022263",
        },
    }
    transacoes = [
        transacao(**pix),
        transacao(**{**pix, "tipoOperacao": "C"}),
        transacao(**boleto),
    ]
    saldo = {"disponivel": 0}
    ad = adapter(
        Falso(
            {0: {"ultimaPagina": True, "transacoes": transacoes}},
            saldos={"2026-09-30": saldo, "2026-10-09": saldo},
        )
    )
    enviado, recebido, pago = (await ad.listar_lancamentos(*PERIODO)).lancamentos

    assert enviado.contrapartida_nome == "Fornecedor Ficticio"
    assert enviado.contrapartida_banco == "Banco Ficticio S.A."
    assert enviado.identificador == "E00416968202206201436ghzKRVgnb7A"
    assert enviado.momento == datetime(2026, 10, 9, 17, 34, 5)
    assert "Fornecedor" not in repr(enviado)
    assert recebido.contrapartida_nome == "Pagadora Ficticia"
    assert recebido.contrapartida_banco == "Banco Inter"
    assert pago.contrapartida_nome == "Fornecedor Ficticio"
    assert pago.contrapartida_banco == "Banco Ficticio S.A."
    assert pago.identificador == "10491916300000013453395782000100040000022263"
    # So a data, sem hora: nao inventa meia-noite.
    assert pago.momento is None


async def test_separa_saldo_de_lancamento_e_pagina():
    falso = Falso(
        {
            0: {
                "ultimaPagina": False,
                "transacoes": [
                    transacao(),
                    transacao(
                        idTransacao="deb-1",
                        tipoOperacao="D",
                        valor="20.00",
                        titulo="Tarifa",
                        descricao="Tarifa",
                        numeroDocumento="124",
                        detalhes={
                            "cpfCnpjRecebedor": "04993960654",
                            "nomeEmpresaRecebedor": "Banco Ficticio S.A.",
                        },
                    ),
                ],
            },
            1: {"ultimaPagina": True, "transacoes": []},
        },
        saldos={
            "2026-09-30": {"disponivel": 1000, "dataReferencia": "30/09/2026"},
            "2026-10-09": {"disponivel": "-30.55", "limite": 500},
        },
    )
    ad = adapter(falso)
    primeira = await ad.listar_lancamentos(*PERIODO)

    extrato = next(p for p in falso.pedidos if p.url.path.endswith("/extrato/completo"))
    assert extrato.url.params["dataInicio"] == "2026-10-01"
    assert extrato.url.params["dataFim"] == "2026-10-09"
    assert extrato.url.params["pagina"] == "0"
    assert extrato.url.params["tamanhoPagina"] == "100"
    assert "x-conta-corrente" not in extrato.headers
    assert b"scope=extrato.read" in falso.tokens[0].content
    assert b"segredo-xyz" not in extrato.url.query

    assert [s.tipo for s in primeira.saldos] == [TipoSaldo.ANTERIOR, TipoSaldo.FINAL]
    assert primeira.saldos[0].data == date(2026, 9, 30)
    assert primeira.saldos[0].valor == Decimal("1000.00")
    assert primeira.saldos[1].valor == Decimal("-30.55")
    assert primeira.saldos[1].data == date(2026, 10, 9)
    credito, debito = primeira.lancamentos
    assert credito.sinal is Sinal.CREDITO and credito.valor == Decimal("150.50")
    assert credito.descricao == "Pix recebido"
    assert credito.complemento == "fulano"
    assert credito.contrapartida_documento == "95127446000198"
    assert debito.valor_assinado == Decimal("-20.00")
    assert debito.contrapartida_banco == "Banco Ficticio S.A."
    assert credito.id_lancamento != debito.id_lancamento
    # Fixo desde a 0.0.28: se mudar, o ERP importa de novo o que ja tem.
    assert credito.id_lancamento == "757adf9fb96f9b6c952f8b27a31a860b"
    assert primeira.cursor_proximo == "1"

    pedidos_antes = len(falso.pedidos)
    segunda = await ad.listar_lancamentos(*PERIODO, primeira.cursor_proximo)
    novos = falso.pedidos[pedidos_antes:]
    assert [p.url.path for p in novos] == ["/banking/v2/extrato/completo"]
    assert novos[0].url.params["pagina"] == "1"
    assert segunda.lancamentos == () and segunda.saldos == ()
    assert segunda.cursor_proximo is None


async def test_id_nao_muda_quando_o_banco_preenche_o_id_da_transacao():
    antes = Falso(
        {0: {"ultimaPagina": True, "transacoes": [transacao()]}},
        saldos={"2026-10-08": {"disponivel": 1}, "2026-10-09": {"disponivel": 1}},
    )
    depois = Falso(
        {0: {"ultimaPagina": True, "transacoes": [transacao(idTransacao="E1")]}},
        saldos={"2026-10-08": {"disponivel": 1}, "2026-10-09": {"disponivel": 1}},
    )
    periodo = (CONTA, date(2026, 10, 9), date(2026, 10, 9))
    (a,) = (await adapter(antes).listar_lancamentos(*periodo)).lancamentos
    (b,) = (await adapter(depois).listar_lancamentos(*periodo)).lancamentos
    assert a.id_lancamento == b.id_lancamento
    assert (a.id_transacao, b.id_transacao) == (None, "E1")


async def test_periodo_sem_movimento_termina_na_primeira_pagina():
    # Resposta do banco real em 27/12/2026.
    vazio = {
        "totalPaginas": 0,
        "totalElementos": 0,
        "ultimaPagina": False,
        "primeiraPagina": False,
        "tamanhoPagina": 0,
        "numeroDeElementos": 0,
        "transacoes": [],
    }
    falso = Falso(
        {0: vazio},
        saldos={"2026-10-08": {"disponivel": 1}, "2026-10-09": {"disponivel": 1}},
    )
    pagina = await adapter(falso).listar_lancamentos(
        CONTA, date(2026, 10, 9), date(2026, 10, 9)
    )
    assert pagina.lancamentos == ()
    assert pagina.cursor_proximo is None
    assert [s.valor for s in pagina.saldos] == [Decimal("1.00"), Decimal("1.00")]


def test_ritmo_padrao_e_o_limite_do_banco():
    config = InterExtratoConfig(conta="c1", client_id="id", client_secret="s")
    assert config.requisicoes_por_segundo * 60 == pytest.approx(10)


def test_divide_o_periodo_em_90_dias():
    partes = InterExtratoAdapter.dividir_periodo(date(2026, 1, 1), date(2026, 6, 30))
    assert partes == (
        (date(2026, 1, 1), date(2026, 3, 31)),
        (date(2026, 4, 1), date(2026, 6, 29)),
        (date(2026, 6, 30), date(2026, 6, 30)),
    )


async def test_id_nao_muda_com_a_escrita_do_valor():
    # O banco real escreve "10.0" e "10.00" na mesma resposta.
    ids = set()
    for escrito in ("5.0", "5.00", "5", 5):
        falso = Falso(
            {0: {"ultimaPagina": True, "transacoes": [transacao(valor=escrito)]}},
            saldos={"2026-10-08": {"disponivel": 1}, "2026-10-09": {"disponivel": 1}},
        )
        pagina = await adapter(falso).listar_lancamentos(
            CONTA, date(2026, 10, 9), date(2026, 10, 9)
        )
        ids.add(pagina.lancamentos[0].id_lancamento)
    assert len(ids) == 1


async def test_conta_corrente_vai_no_header_quando_bate_com_a_pedida():
    falso = Falso(
        {0: {"ultimaPagina": True, "transacoes": []}},
        saldos={"2026-09-30": {"disponivel": 0}, "2026-10-09": {"disponivel": 0}},
    )
    ad = adapter(falso, conta_corrente="12345678")
    await ad.listar_lancamentos(*PERIODO)
    assert falso.pedidos[0].headers["x-conta-corrente"] == "12345678"

    outro = Falso({})
    with pytest.raises(Validacao, match="difere"):
        await adapter(outro, conta_corrente="999").listar_lancamentos(*PERIODO)
    assert outro.pedidos == []


@pytest.mark.parametrize(
    ("desde", "ate"),
    [
        (date(2026, 10, 9), date(2026, 10, 1)),
        (date(2026, 7, 10), date(2026, 10, 9)),
    ],
)
async def test_periodo_invalido_nao_chama_a_rede(desde, ate):
    falso = Falso({})
    with pytest.raises(Validacao):
        await adapter(falso).listar_lancamentos(CONTA, desde, ate)
    assert falso.pedidos == [] and falso.tokens == []


async def test_lancamento_sem_sinal_e_recusado():
    falso = Falso(
        {0: {"ultimaPagina": True, "transacoes": [transacao(tipoOperacao="")]}},
        saldos={},
    )
    with pytest.raises(Validacao, match="sinal"):
        await adapter(falso).listar_lancamentos(
            CONTA, date(2026, 10, 9), date(2026, 10, 9)
        )


async def test_posicao_soma_os_bloqueios_e_separa_o_judicial():
    falso = Falso(
        {},
        saldos={
            None: {
                "disponivel": 2850.55,
                "bloqueadoCheque": 240.25,
                "bloqueadoJudicialmente": 510.35,
                "bloqueadoAdministrativo": 0,
                "limite": 1000,
            }
        },
    )
    posicao = await adapter(falso).consultar_posicao(CONTA)
    assert posicao.disponivel == Decimal("2850.55")
    assert posicao.bloqueado == Decimal("750.60")
    assert posicao.bloqueado_judicial == Decimal("510.35")
    assert posicao.limite == Decimal("1000.00")


async def test_posicao_sem_bloqueio_informado_fica_vazia():
    falso = Falso({}, saldos={None: {"disponivel": "-10.0"}})
    posicao = await adapter(falso).consultar_posicao(CONTA)
    assert posicao.disponivel == Decimal("-10.00")
    assert posicao.bloqueado is None
    assert posicao.bloqueado_judicial is None
    assert posicao.limite is None


async def test_posicao_sem_disponivel_e_recusada():
    falso = Falso({}, saldos={None: {"limite": 1}})
    with pytest.raises(Validacao, match="disponivel"):
        await adapter(falso).consultar_posicao(CONTA)


async def test_banco_sem_posicao_recusa():
    with pytest.raises(NaoSuportado, match="POSICAO"):
        await AdapterExtrato.consultar_posicao(
            obter_classe_extrato("bb").__new__(BancoDoBrasilExtratoAdapter), CONTA
        )
