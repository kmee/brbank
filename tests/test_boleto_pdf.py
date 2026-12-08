import contextlib
import logging
import re
import warnings
import zlib
from datetime import date
from decimal import Decimal

import pytest

from brbank import StatusCanonico, Validacao
from brbank.instrumento import linha_digitavel_do_codigo
from brbank.modelos import Encargos, Endereco, Pessoa, Titulo, TituloRegistrado
from brbank.pdf import (
    BANCOS,
    BoletoPdf,
    Carteira,
    ConfigBoleto,
    codigos,
    formatar_nosso_numero,
    gerar_boleto_pdf,
)
from brbank.pdf._desenho import Desenho
from brbank.pdf.boleto import ALTURA_LOGO, LOGOS
from tests.conftest import CPF_VALIDO

# Boleto da massa de homologacao do BB: R$ 15,00.
CODIGO_BB = "00195313800000015000000003051284190526000117"
PIX = (
    "00020101021226830014br.gov.bcb.pix2561qrpix-h.bb.com.br/pix/v2/cobv/"
    "9e881f18cc664fc78f2ca795dbb2bfc15204000053039865406015.005802BR5925"
    "BENEFICIARIO HOMOLOGACAO6008BRASILIA62070503***6304ABCD"
)
ENDERECO = Endereco(
    logradouro="SBS Quadra 1",
    numero="1",
    bairro="Asa Sul",
    cidade="Brasília",
    uf="DF",
    cep="70073900",
)
BENEFICIARIO = Pessoa(
    nome="Empresa Lucro Presumido", documento="81583054000129", endereco=ENDERECO
)


def boleto(valor="15.00", **registro) -> BoletoPdf:
    titulo = Titulo(
        chave_idempotencia="c1",
        seu_numero="FAT/2026/00005-1",
        valor=valor,
        vencimento=date(2026, 12, 15),
        pagador=Pessoa(
            nome="Cliente Homologação", documento=CPF_VALIDO, endereco=ENDERECO
        ),
        beneficiario=BENEFICIARIO,
        mensagens=("Não receber após 30 dias do vencimento.",),
    )
    registro = {"codigo_barras": CODIGO_BB, **registro}
    registrado = TituloRegistrado(
        banco="bb",
        id_banco="00031285570000000001",
        status=StatusCanonico.REGISTRADO,
        nosso_numero="00031285570000000001",
        **registro,
    )
    return BoletoPdf(
        titulo,
        registrado,
        Carteira(banco="001", agencia_codigo="1607 / 3128557", carteira="17"),
    )


def texto_do_pdf(pdf: bytes) -> str:
    """Texto dos fluxos do PDF (descomprimidos quando precisa)."""
    partes = []
    for fluxo in re.findall(rb"stream\r?\n(.*?)\r?\nendstream", pdf, re.S):
        with contextlib.suppress(zlib.error):
            fluxo = zlib.decompress(fluxo)
        partes.append(fluxo.decode("latin-1"))
    return "".join(partes)


def test_linha_derivada_do_codigo_confere():
    codigo, linha = codigos(boleto())
    assert codigo == CODIGO_BB
    assert linha == linha_digitavel_do_codigo(CODIGO_BB)


def test_so_a_linha_tambem_serve():
    linha = linha_digitavel_do_codigo(CODIGO_BB)
    assert codigos(boleto(codigo_barras=None, linha_digitavel=linha)) == (
        CODIGO_BB,
        linha,
    )


def test_linha_de_outro_titulo_e_recusada():
    outra = linha_digitavel_do_codigo(CODIGO_BB)
    outra = outra[:33] + "31390000001500"  # outro fator de vencimento, DV geral errado
    with pytest.raises(Validacao):
        codigos(boleto(linha_digitavel=outra))


def test_valor_diferente_do_titulo_e_recusado():
    with pytest.raises(Validacao, match="valor"):
        codigos(boleto(valor="16.00"))


def test_sem_codigo_e_recusado():
    with pytest.raises(Validacao):
        codigos(boleto(codigo_barras=None))


def test_pdf_tem_uma_pagina_por_boleto_e_os_dados():
    pdf = gerar_boleto_pdf([boleto(), boleto()], ConfigBoleto(comprimir=False))
    assert pdf.startswith(b"%PDF")
    assert len(re.findall(rb"/Type /Page\b", pdf)) == 2
    texto = texto_do_pdf(pdf)
    linha = linha_digitavel_do_codigo(CODIGO_BB)
    assert f"{linha[0:5]}.{linha[5:10]}" in texto
    assert "00031285570000000001" in texto
    assert "001-9" in texto
    assert "Ficha de Compensa" in texto
    assert "Pague com Pix" not in texto


def test_boleto_hibrido_traz_o_pix():
    pdf = gerar_boleto_pdf([boleto(pix_copia_cola=PIX)], ConfigBoleto(comprimir=False))
    texto = texto_do_pdf(pdf)
    assert texto.count("Pague com Pix") == 2  # recibo e ficha
    assert "br.gov.bcb.pix" in texto  # copia e cola no recibo


def test_sem_beneficiario_e_recusado():
    b = boleto()
    sem = BoletoPdf(
        b.titulo.model_copy(update={"beneficiario": None}), b.registrado, b.carteira
    )
    with pytest.raises(Validacao, match="beneficiario"):
        gerar_boleto_pdf([sem])


def test_lista_vazia_e_recusada():
    with pytest.raises(Validacao):
        gerar_boleto_pdf([])


def caixas_de_valor(texto: str) -> list[str]:
    """Amounts drawn in the PDF, in drawing order."""
    return re.findall(r"\((\d{1,3}(?:\.\d{3})*,\d{2})\) Tj", texto)


def com_deducoes(b: BoletoPdf, **deducoes) -> BoletoPdf:
    return BoletoPdf(b.titulo, b.registrado, b.carteira, **deducoes)


def test_without_deductions_the_boxes_stay_empty():
    texto = texto_do_pdf(gerar_boleto_pdf([boleto()], ConfigBoleto(comprimir=False)))
    # Receipt and slip document value only: no rebate and no amount charged.
    assert caixas_de_valor(texto) == ["15,00", "15,00"]


def test_rebate_shows_document_value_rebate_and_net_amount():
    b = com_deducoes(boleto(), abatimento=Decimal("5.00"))
    texto = texto_do_pdf(gerar_boleto_pdf([b], ConfigBoleto(comprimir=False)))
    assert caixas_de_valor(texto) == ["15,00", "15,00", "5,00", "10,00"]


def test_rebate_and_discount_are_summed_in_the_same_box():
    b = com_deducoes(boleto(), abatimento=Decimal("5.00"), desconto=Decimal("1.50"))
    texto = texto_do_pdf(gerar_boleto_pdf([b], ConfigBoleto(comprimir=False)))
    assert caixas_de_valor(texto) == ["15,00", "15,00", "6,50", "8,50"]


def test_barcode_may_carry_the_net_amount():
    # The bank's barcode is for R$ 15,00: R$ 20,00 less a R$ 5,00 rebate.
    b = com_deducoes(boleto(valor="20.00"), abatimento=Decimal("5.00"))
    assert codigos(b)[0] == CODIGO_BB
    texto = texto_do_pdf(gerar_boleto_pdf([b], ConfigBoleto(comprimir=False)))
    assert caixas_de_valor(texto) == ["20,00", "20,00", "5,00", "15,00"]


def test_barcode_matching_neither_value_is_rejected():
    b = com_deducoes(boleto(valor="20.00"), abatimento=Decimal("4.00"))
    with pytest.raises(Validacao, match="valor"):
        codigos(b)


@pytest.mark.parametrize(
    "deducoes",
    [{"abatimento": Decimal("15.00")}, {"desconto": Decimal("-1.00")}],
)
def test_invalid_deductions_are_rejected(deducoes):
    with pytest.raises(Validacao, match="rebate"):
        gerar_boleto_pdf([com_deducoes(boleto(), **deducoes)])


@pytest.mark.parametrize(
    ("carteira", "nosso_numero", "impresso"),
    [
        ("09", "1", "09/00000000001-1"),
        ("09", "00000000002", "09/00000000002-0"),  # remainder 1 prints "0"
        ("09", "00000000008", "09/00000000008-9"),
        ("9", "00000000001", "09/00000000001-1"),
    ],
)
def test_bradesco_nosso_numero_as_the_bank_prints_it(carteira, nosso_numero, impresso):
    assert formatar_nosso_numero("237", nosso_numero, carteira) == impresso


@pytest.mark.parametrize(
    ("banco", "nosso_numero", "carteira"),
    [
        ("001", "00031285570000000001", "17"),  # bank without a rule
        ("237", "1", ""),  # no carteira
        ("237", "09/00000000001-1", "09"),  # already formatted
        ("237", "123456789012", "09"),  # longer than 11 digits
    ],
)
def test_nosso_numero_falls_back_to_the_raw_value(banco, nosso_numero, carteira):
    assert formatar_nosso_numero(banco, nosso_numero, carteira) == nosso_numero


def test_bradesco_pdf_prints_the_formatted_nosso_numero():
    b = boleto()
    registrado = b.registrado.model_copy(update={"nosso_numero": "1", "id_banco": "1"})
    bradesco = BoletoPdf(
        b.titulo, registrado, Carteira(banco="237", agencia_codigo="1", carteira="09")
    )
    texto = texto_do_pdf(gerar_boleto_pdf([bradesco], ConfigBoleto(comprimir=False)))
    assert texto.count("(09/00000000001-1) Tj") == 2  # receipt and slip


# Bradesco-like dynamic Pix (cobv), 183 characters: too long to fit beside the QR.
PIX_LONGO = (
    "00020101021226910014BR.GOV.BCB.PIX2569qrpix.bradesco.com.br/qr/v2/cobv/"
    "00000000-0000-4000-8000-0000000000005204000053039865404"
    "15.005802BR5913EMPRESA TESTE6009SAO PAULO62070503***6304ABCD"
)


@pytest.mark.parametrize("pix", [PIX, PIX_LONGO])
def test_pix_copia_e_cola_is_drawn_on_a_single_line(pix):
    pdf = gerar_boleto_pdf([boleto(pix_copia_cola=pix)], ConfigBoleto(comprimir=False))
    texto = texto_do_pdf(pdf)
    # The whole code in one text operator: copying it brings no line break.
    assert f"({pix}) Tj" in texto


def test_pix_too_long_for_one_line_still_wraps():
    pix = PIX_LONGO + "X" * 200
    pdf = gerar_boleto_pdf([boleto(pix_copia_cola=pix)], ConfigBoleto(comprimir=False))
    texto = texto_do_pdf(pdf)
    assert f"({pix}) Tj" not in texto
    assert "qrpix.bradesco.com.br" in texto


LOGOS_EMBUTIDOS = sorted(LOGOS.glob("*.svg"))


def com_carteira(b: BoletoPdf, banco: str) -> BoletoPdf:
    carteira = Carteira(banco=banco, agencia_codigo="1607 / 3128557", carteira="17")
    return BoletoPdf(b.titulo, b.registrado, carteira)


@pytest.mark.parametrize("arquivo", LOGOS_EMBUTIDOS, ids=lambda p: p.stem)
def test_logos_embutidos_abrem_e_cabem_no_cabecalho(arquivo, caplog):
    assert arquivo.stem in BANCOS
    assert f"| {arquivo.name} |" in (LOGOS / "FONTES.md").read_text()
    pdf = Desenho()
    pdf.add_page()
    # Aviso do fpdf2 sairia no log de quem gera o boleto, a cada boleto.
    with warnings.catch_warnings(), caplog.at_level(logging.WARNING, "fpdf"):
        warnings.simplefilter("error")
        largura = pdf.logo(arquivo, 10, 10, ALTURA_LOGO)
    assert not caplog.records
    # O nome do banco ocupava 52 mm antes da caixa do codigo.
    assert 0 < largura <= 50


def test_banco_com_logo_troca_o_nome_pelo_logo():
    texto = texto_do_pdf(gerar_boleto_pdf([boleto()], ConfigBoleto(comprimir=False)))
    assert "Banco do Brasil S.A." not in texto
    assert texto.count("001-9") == 2  # recibo e ficha


def test_banco_sem_logo_sai_com_o_nome():
    b = com_carteira(boleto(), "422")
    texto = texto_do_pdf(gerar_boleto_pdf([b], ConfigBoleto(comprimir=False)))
    assert texto.count("Banco Safra S.A.") == 2


def test_desconto_por_antecipacao_vai_nas_instrucoes():
    b = boleto()
    encargos = Encargos(desconto_percentual=Decimal("2"), desconto_dias_antes=10)
    titulo = b.titulo.model_copy(update={"encargos": encargos})
    b = BoletoPdf(titulo, b.registrado, b.carteira)
    texto = texto_do_pdf(gerar_boleto_pdf([b], ConfigBoleto(comprimir=False)))
    # Vencimento em 15/12/2026, desconto ate 10 dias antes.
    assert "At\xe9 05/12/2026, desconto de 2,00%." in texto


def test_sem_desconto_nao_ha_linha_de_desconto():
    texto = texto_do_pdf(gerar_boleto_pdf([boleto()], ConfigBoleto(comprimir=False)))
    assert "desconto de" not in texto
