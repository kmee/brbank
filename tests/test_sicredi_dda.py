from datetime import date, timedelta
from decimal import Decimal
from itertools import pairwise

import pytest

from brbank import (
    AdapterDda,
    CapacidadeDda,
    Indisponivel,
    NaoSuportado,
    StatusDda,
    Validacao,
    listar_adapters_dda,
    obter_classe_dda,
)
from brbank.adapters.sicredi_dda import SicrediDdaAdapter, SicrediDdaConfig
from tests.sicredi_dda_falso import PAGADOR, SicrediDdaFalso, titulo

HOJE = date(2026, 12, 28)
AMANHA = HOJE + timedelta(days=1)
FINAL = "71753005000133"
LINHA_DOC = "74891160090015820434726020121039398440000010000"
BARRAS_DOC = "74893984400000100001160000158204342602012103"


def config(**extra) -> SicrediDdaConfig:
    base = {
        "conta": "c1",
        "client_id": "id",
        "client_secret": "segredo-xyz",
        "ambiente": "producao",
        "agencia": "0100",
        "conta_corrente": "000001",
        "digito_conta": "9",
        "documento_pagador": "11.111.111/0001-11",
        "requisicoes_por_segundo": None,
    }
    return SicrediDdaConfig(**{**base, **extra})


@pytest.fixture
def falso():
    return SicrediDdaFalso()


@pytest.fixture
def criar(falso, dormir):
    def _criar(**extra) -> SicrediDdaAdapter:
        return SicrediDdaAdapter(
            config(**extra), client=falso.cliente(), dormir=dormir, hoje=lambda: HOJE
        )

    return _criar


async def ler_tudo(adapter, desde=None) -> list:
    paginas, cursor = [], None
    while True:
        paginas.append(await adapter.listar_debitos(PAGADOR, desde, cursor))
        cursor = paginas[-1].cursor_proximo
        if cursor is None:
            return paginas


def boletos(paginas) -> list:
    return [b for p in paginas for b in p.itens]


def test_registrado():
    assert listar_adapters_dda() == ["sicredi"]
    assert obter_classe_dda("sicredi") is SicrediDdaAdapter
    assert issubclass(SicrediDdaAdapter, AdapterDda)
    assert SicrediDdaAdapter.so_abertos is True
    assert SicrediDdaAdapter.capacidades_dda == CapacidadeDda.CONSULTA


def test_exige_certificado_sem_cliente():
    with pytest.raises(Validacao, match="mTLS"):
        SicrediDdaAdapter(config())


async def test_nao_ativa_no_banco(criar):
    with pytest.raises(NaoSuportado):
        await criar().ativar_dda(PAGADOR)


async def test_le_os_campos_da_referencia(falso, criar):
    # Item do exemplo "pagadorComAgregados", com o vencimento trazido para hoje.
    falso.titulos = [
        titulo(
            1,
            HOJE,
            numeroDocumento="3024091601159734870",
            valorTitulo=100,
            codigoBarras=BARRAS_DOC,
            linhaDigitavel=LINHA_DOC,
            dataLimitePagamento="2026-12-30",
        )
    ]
    (boleto,) = boletos(await ler_tudo(criar()))
    assert boleto.banco == "sicredi"
    assert boleto.cnpj_pagador == PAGADOR
    assert boleto.linha_digitavel == LINHA_DOC
    assert boleto.codigo_barras == BARRAS_DOC
    assert boleto.valor == Decimal("100.00")
    assert boleto.banco_emissor == "748"
    assert boleto.vencimento == HOJE
    assert boleto.data_limite == date(2026, 12, 30)
    assert boleto.status is StatusDda.ABERTO
    assert boleto.numero_documento is None
    assert (boleto.juros, boleto.multa, boleto.desconto) == (None, None, None)


async def test_dado_pessoal_nao_vaza(falso, criar):
    falso.titulos = [titulo(1, AMANHA)]
    (boleto,) = boletos(await ler_tudo(criar()))
    assert boleto.numero_documento == "NF1"
    guardado = repr(boleto) + str(boleto.resposta_bruta)
    for claro in (
        PAGADOR,
        boleto.linha_digitavel,
        boleto.codigo_barras,
        boleto.beneficiario_documento,
        "FORNECEDOR",
    ):
        assert claro not in guardado
    # A regra de juros do banco continua legivel na resposta guardada.
    assert boleto.resposta_bruta["juros"]["codigoJuros"] == 5


async def test_id_do_boleto_e_estavel(falso, criar):
    falso.titulos = [titulo(1, AMANHA), titulo(2, AMANHA)]
    antes = [b.id_banco for b in boletos(await ler_tudo(criar()))]
    falso.titulos.reverse()
    depois = [b.id_banco for b in boletos(await ler_tudo(criar()))]
    assert antes == depois[::-1]
    assert len(set(antes)) == 2


async def test_blocos_cobrem_o_periodo_sem_buraco_nem_sobra(falso, criar):
    adapter = criar()
    await ler_tudo(adapter)
    blocos = [
        (date.fromisoformat(c["dataInicio"]), date.fromisoformat(c["dataFim"]))
        for c in falso.consultas
    ]
    assert adapter.periodo_dda() == (date(2026, 10, 29), date(2027, 6, 26))
    assert (blocos[0][0], blocos[-1][1]) == adapter.periodo_dda()
    assert len(blocos) == 8
    for (inicio, fim), (seguinte, _) in pairwise(blocos):
        assert (fim - inicio).days <= 30
        assert seguinte == fim + timedelta(days=1)


async def test_desde_troca_o_inicio(falso, criar):
    adapter = criar()
    desde = date(2027, 6, 1)
    assert adapter.periodo_dda(desde) == (desde, date(2027, 6, 26))
    await ler_tudo(adapter, desde)
    assert [c["dataInicio"] for c in falso.consultas] == ["2027-06-01"]


async def test_desde_depois_do_fim_nao_consulta(falso, criar):
    pagina = await criar().listar_debitos(PAGADOR, date(2028, 1, 1))
    assert (pagina.itens, pagina.cursor_proximo) == ((), None)
    assert falso.consultas == []


@pytest.mark.parametrize("com_total", [True, False])
async def test_pagina_de_100_em_100(falso, criar, com_total):
    falso.com_total = com_total
    falso.titulos = [titulo(n, AMANHA) for n in range(250)]
    paginas = await ler_tudo(criar(), HOJE)
    do_bloco = [
        (c["itemInicial"], c["itemFinal"])
        for c in falso.consultas
        if c["dataInicio"] == HOJE.isoformat()
    ]
    assert do_bloco == [("1", "100"), ("100", "199"), ("199", "298")]
    linhas = [b.linha_digitavel for b in boletos(paginas)]
    assert len(linhas) == len(set(linhas)) == 250
    assert not any(p.instavel for p in paginas)


async def test_total_que_muda_no_meio_marca_instavel(falso, criar):
    falso.titulos = [titulo(n, AMANHA) for n in range(150)]

    def pagar_um():
        falso.ao_responder = None
        falso.titulos.pop(0)

    falso.ao_responder = pagar_um
    paginas = await ler_tudo(criar(), HOJE)
    assert [p.instavel for p in paginas[:3]] == [False, True, False]


async def test_boleto_ruim_nao_derruba_a_pagina(falso, criar):
    bom = titulo(1, AMANHA)
    errada = bom["linhaDigitavel"][:9] + "0" + bom["linhaDigitavel"][10:]
    if errada == bom["linhaDigitavel"]:
        errada = bom["linhaDigitavel"][:9] + "1" + bom["linhaDigitavel"][10:]
    falso.titulos = [
        titulo(2, AMANHA, valorTitulo=None),
        titulo(3, AMANHA, valorTitulo=0),
        titulo(4, AMANHA, codigoBarras=bom["codigoBarras"]),
        titulo(5, AMANHA, linhaDigitavel=errada),
        titulo(6, AMANHA, linhaDigitavel=None),
        titulo(7, AMANHA, valorTitulo="abc"),
        titulo(8, AMANHA, cpfCnpjBeneficiario=None),
        bom,
    ]
    pagina = await criar().listar_debitos(PAGADOR, HOJE)
    assert [b.linha_digitavel for b in pagina.itens] == [bom["linhaDigitavel"]]
    assert pagina.ignorados == 7


async def test_codigo_de_barras_ausente_sai_da_linha(falso, criar):
    bom = titulo(1, AMANHA)
    falso.titulos = [{**bom, "codigoBarras": None}]
    (boleto,) = boletos(await ler_tudo(criar()))
    assert boleto.codigo_barras == bom["codigoBarras"]


async def test_aceita_boletos_no_lugar_de_titulos(falso, criar):
    falso.chave_lista = "boletos"
    falso.titulos = [titulo(1, AMANHA)]
    assert len(boletos(await ler_tudo(criar()))) == 1


async def test_resposta_sem_lista_e_erro(falso, criar):
    falso.chave_lista = "outra"
    with pytest.raises(Validacao, match="fora do formato"):
        await criar().listar_debitos(PAGADOR)


async def test_beneficiario_final_diferente_vira_sacador(falso, criar):
    falso.titulos = [
        titulo(
            1,
            AMANHA,
            cpfCnpjBeneficiarioFinal=FINAL,
            nomeBeneficiarioFinal="FACTORING",
        ),
        titulo(2, AMANHA),
    ]
    cedido, comum = boletos(await ler_tudo(criar()))
    assert (cedido.sacador_documento, cedido.sacador_nome) == (FINAL, "FACTORING")
    assert (comum.sacador_documento, comum.sacador_nome) == (None, None)


async def test_sandbox_comeca_hoje_e_usa_a_base_do_dda(falso, criar):
    adapter = criar(ambiente="sandbox")
    assert adapter.periodo_dda(date(2026, 11, 1))[0] == HOJE
    await ler_tudo(adapter)
    assert falso.consultas[0]["dataInicio"] == "2026-12-28"
    assert falso.caminhos[0].startswith("/sb/multipag-sandbox/v1/dda/boletos")


async def test_producao_identifica_o_associado(falso, criar):
    await criar(conta_com_digito=True).listar_debitos("11.111.111/0001-11")
    cabecalhos = falso.cabecalhos[0]
    assert falso.caminhos[0].startswith("/multipag/v1/dda/boletos")
    assert falso.consultas[0]["cnpjCpfPagador"] == PAGADOR
    assert cabecalhos["x-conta"] == "0000019"
    assert cabecalhos["x-cooperativa"] == "0100"
    assert cabecalhos["x-documento"] == PAGADOR


async def test_pede_so_o_escopo_de_dda(falso, criar):
    await ler_tudo(criar())
    assert set(falso.escopos_pedidos) == {"multipag.dda.consultar"}


async def test_retoma_no_meio(falso, criar):
    falso.titulos = [titulo(n, date(2026, 12, 30)) for n in range(150)]
    primeira = await criar().listar_debitos(PAGADOR, date(2026, 12, 30))
    assert primeira.cursor_proximo.startswith("2026-12-30/100/150/")
    falso.consultas.clear()
    pagina = await criar().listar_debitos(PAGADOR, cursor=primeira.cursor_proximo)
    assert falso.consultas == [
        {
            "cnpjCpfPagador": PAGADOR,
            "dataInicio": "2026-12-30",
            "dataFim": "2027-01-29",
            "itemInicial": "100",
            "itemFinal": "199",
        }
    ]
    assert len(pagina.itens) == 50
    assert pagina.instavel is False
    assert pagina.cursor_proximo == "2027-01-30/1/0/"


@pytest.mark.parametrize(
    "cursor",
    ["lixo", "2026-12-30/100/150", "2026-13-30/1/0/", "2026-12-30/0/0/", "a/b/c/d"],
)
async def test_cursor_invalido(falso, criar, cursor):
    with pytest.raises(Validacao, match="cursor"):
        await criar().listar_debitos(PAGADOR, cursor=cursor)
    assert falso.consultas == []


@pytest.mark.parametrize("com_total", [True, False])
async def test_boleto_pulado_marca_instavel_mesmo_com_o_total_igual(
    falso, criar, com_total
):
    falso.com_total = com_total
    falso.titulos = [titulo(n, AMANHA) for n in range(150)]

    def pagar_um_e_registrar_outro():
        falso.ao_responder = None
        falso.titulos.pop(0)
        falso.titulos.append(titulo(999, AMANHA))

    falso.ao_responder = pagar_um_e_registrar_outro
    paginas = await ler_tudo(criar(), HOJE)
    assert [p.instavel for p in paginas[:3]] == [False, True, False]


@pytest.mark.parametrize("visiveis", [0, 100])
async def test_pagina_que_nao_traz_o_que_o_total_promete(falso, criar, visiveis):
    falso.titulos = [titulo(n, AMANHA) for n in range(150)]
    falso.visiveis = visiveis
    paginas = await ler_tudo(criar(), HOJE)
    assert any(p.instavel for p in paginas)
    assert len(boletos(paginas)) == visiveis


@pytest.mark.parametrize("outra", [None, "boletos"])
async def test_lista_nula(falso, criar, outra):
    falso.titulos = [titulo(1, AMANHA)] if outra else []
    falso.chave_lista = outra or "titulos"
    falso.extra = {"titulos": None}
    pagina = await criar().listar_debitos(PAGADOR, HOJE)
    assert len(pagina.itens) == len(falso.titulos)


async def test_motivo_do_banco_aparece_no_erro(falso, criar):
    falso.falhar(400, f"Massa de dados invalida para {PAGADOR}")
    with pytest.raises(Validacao, match="Massa de dados invalida") as erro:
        await criar().listar_debitos(PAGADOR)
    assert PAGADOR not in str(erro.value)


async def test_403_diz_qual_escopo_falta(falso, criar):
    falso.falhar(403, "Privilegios insuficientes")
    with pytest.raises(Validacao) as erro:
        await criar().listar_debitos(PAGADOR)
    assert "Privilegios insuficientes" in str(erro.value)
    assert "multipag.dda.consultar" in str(erro.value)


def test_certificado_ilegivel():
    with pytest.raises(Validacao, match="certificado ou chave"):
        SicrediDdaAdapter(config(certificado_pem=b"lixo", chave_pem=b"lixo"))


@pytest.mark.parametrize(
    ("status", "erro"),
    [
        (400, Validacao),
        (401, Validacao),
        (403, Validacao),
        (500, Indisponivel),
    ],
)
async def test_erros(falso, criar, status, erro):
    falso.falhar(status, "Acesso negado")
    with pytest.raises(erro):
        await criar().listar_debitos(PAGADOR)
