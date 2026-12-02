from datetime import date, timedelta
from decimal import Decimal

import pytest

from brbank import (
    AdapterPagamento,
    CapacidadePagamento,
    ContaBancaria,
    DestinoPix,
    LotePagamento,
    NaoSuportado,
    Pagamento,
    StatusLote,
    StatusPagamento,
    TipoChavePix,
    TipoPagamento,
    Validacao,
    obter_classe_pagamento,
)
from brbank.adapters.sicredi_pagamento import (
    SicrediPagamentoAdapter,
    SicrediPagamentoConfig,
)
from tests.sicredi_pagamento_falso import SicrediPagamentoFalso

HOJE = date(2026, 12, 1)
DEBITO = ContaBancaria(agencia="100", conta="1", digito="9")
BARRAS_BOLETO = "74892950500006000001123100010108100200003107"
BARRAS_GUIA = "81610000001196248692023101183215529722698854"
CNPJ_ASSOCIADO = "11111111000111"


def config(**extra) -> SicrediPagamentoConfig:
    base = {
        "conta": "c1",
        "client_id": "id",
        "client_secret": "segredo-xyz",
        "ambiente": "sandbox",
        "agencia": "0100",
        "conta_corrente": "000001",
        "digito_conta": "9",
        "documento_pagador": "11.111.111/0001-11",
    }
    base.update(extra)
    return SicrediPagamentoConfig(**base)


@pytest.fixture
def falso():
    return SicrediPagamentoFalso()


@pytest.fixture
def adapter(falso, dormir):
    return SicrediPagamentoAdapter(
        config(), client=falso.cliente(), dormir=dormir, hoje=lambda: HOJE
    )


def pagamento(tipo, chave="x1", valor="10.00", **extra):
    campos = {
        "chave_idempotencia": chave,
        "tipo": tipo,
        "valor": Decimal(valor),
        "data": HOJE,
    }
    return Pagamento(**{**campos, **extra})


def pix_chave(chave="p1", **extra):
    destino = extra.pop(
        "pix",
        DestinoPix(
            tipo_chave=TipoChavePix.EMAIL,
            chave="Fornecedor@Exemplo.com",
            documento="11.222.333/0001-81",
            nome="Fornecedor Teste",
        ),
    )
    return pagamento(TipoPagamento.PIX, chave, pix=destino, **extra)


def boleto(chave="b1", **extra):
    campos = {
        "codigo_barras": BARRAS_BOLETO,
        "beneficiario_documento": "22.222.222/0002-22",
    }
    return pagamento(TipoPagamento.BOLETO, chave, "60.00", **{**campos, **extra})


def guia(chave="g1", **extra):
    return pagamento(
        TipoPagamento.GUIA, chave, "119.62", codigo_barras=BARRAS_GUIA, **extra
    )


def lote(*pagamentos):
    return LotePagamento(
        chave_idempotencia="l1",
        tipo=pagamentos[0].tipo,
        conta_debito=DEBITO,
        pagamentos=pagamentos,
    )


def test_contrato_e_registro():
    assert issubclass(SicrediPagamentoAdapter, AdapterPagamento)
    assert obter_classe_pagamento("sicredi") is SicrediPagamentoAdapter
    capacidades = SicrediPagamentoAdapter.capacidades_pagamento
    for cap in ("PIX", "BOLETO", "GUIA", "LOTE_LOCAL", "CANCELAMENTO"):
        assert CapacidadePagamento[cap] in capacidades
    for cap in ("LIBERACAO", "TRANSFERENCIA", "PIX_QRCODE"):
        assert CapacidadePagamento[cap] not in capacidades
    assert SicrediPagamentoAdapter.validado_sandbox is False
    assert "segredo-xyz" not in repr(config())


def test_config():
    with pytest.raises(Validacao, match="mTLS"):
        SicrediPagamentoAdapter(config())
    with pytest.raises(Validacao, match="ambiente"):
        config(ambiente="uat")
    with pytest.raises(Validacao, match="cooperativa"):
        config(agencia="01000")
    with pytest.raises(Validacao, match="documento"):
        config(documento_pagador="123")
    assert config(agencia="100").agencia == "0100"
    assert config().conta_associado == "000001"
    assert config(conta_com_digito=True).conta_associado == "0000019"
    with pytest.raises(Validacao, match="digito"):
        config(conta_com_digito=True, digito_conta=None)


async def test_pix_por_chave(adapter, falso):
    registrado = await adapter.pagar_lote(lote(pix_chave(descricao="NF 123")))
    (corpo,) = falso.de_rota("v1/pagamentos/pix/chave")
    assert corpo == {
        "conta": "000001",
        "cooperativa": "0100",
        "documento": CNPJ_ASSOCIADO,
        "dataPagamento": "2026-12-01",
        "valorPagamento": 10.0,
        "identificadorPagamentoAssociado": "NF 123",
        "idTransacao": adapter.id_transacao(pix_chave()),
        "documentoBeneficiario": "11222333000181",
        "nomeBeneficiario": "Fornecedor Teste",
        "mensagemPix": "NF 123",
        "chavePix": "fornecedor@exemplo.com",
    }
    assert falso.escopos_pedidos == ["multipag.pix.pagar"]
    (linha,) = registrado.pagamentos
    assert linha.status is StatusPagamento.EM_PROCESSAMENTO
    assert linha.id_banco == f"pix:{corpo['idTransacao']}"
    assert linha.chave_idempotencia == "p1"
    assert registrado.status is StatusLote.EM_PROCESSAMENTO


@pytest.mark.parametrize(
    ("tipo", "chave", "enviada"),
    [
        (TipoChavePix.TELEFONE, "(61) 99999-9999", "+5561999999999"),
        (TipoChavePix.DOCUMENTO, "112.223.330/0018-1", "11222333000181"),
        (
            TipoChavePix.ALEATORIA,
            "9E881F18CC664FC78E881F18CC664FC7",
            "9e881f18-cc66-4fc7-8e88-1f18cc664fc7",
        ),
    ],
)
async def test_formato_da_chave(adapter, falso, tipo, chave, enviada):
    destino = DestinoPix(tipo_chave=tipo, chave=chave, documento="11222333000181")
    await adapter.pagar_lote(lote(pix_chave(pix=destino)))
    assert falso.de_rota("v1/pagamentos/pix/chave")[0]["chavePix"] == enviada


async def test_pix_por_chave_exige_documento(adapter, falso):
    destino = DestinoPix(tipo_chave=TipoChavePix.EMAIL, chave="a@b.com")
    registrado = await adapter.pagar_lote(lote(pix_chave(pix=destino)))
    (linha,) = registrado.pagamentos
    assert linha.status is StatusPagamento.RECUSADO
    assert "documentoBeneficiario" in linha.motivos[0]
    assert falso.de_rota("v1/pagamentos/pix/chave") == []


async def test_pix_por_dados_bancarios(adapter, falso):
    conta = ContaBancaria(
        agencia="101", conta="11119", digito="x", ispb="91586982", poupanca=True
    )
    destino = DestinoPix(conta=conta, documento="11111111111", nome="Anderson Silva")
    await adapter.pagar_lote(lote(pix_chave(pix=destino)))
    (corpo,) = falso.de_rota("v1/pagamentos/pix/dados-bancarios")
    assert {k: corpo[k] for k in corpo if k.endswith("Beneficiario")} == {
        "agenciaBeneficiario": "101",
        "ispbBeneficiario": "91586982",
        "contaBeneficiario": "11119X",
        "tipoContaBeneficiario": "POUPANCA",
        "documentoBeneficiario": "11111111111",
        "nomeBeneficiario": "Anderson Silva",
    }


async def test_pix_por_dados_bancarios_exige_ispb_e_nome(adapter, falso):
    sem_ispb = ContaBancaria(agencia="1", conta="1", digito="1", compe="001")
    com_ispb = ContaBancaria(agencia="1", conta="1", digito="1", ispb="00000000")
    registrado = await adapter.pagar_lote(
        lote(
            pix_chave(
                "a", pix=DestinoPix(conta=sem_ispb, documento="11111111111", nome="X")
            ),
            pix_chave("b", pix=DestinoPix(conta=com_ispb, documento="11111111111")),
        )
    )
    a, b = registrado.pagamentos
    assert "ISPB" in a.motivos[0]
    assert "nome" in b.motivos[0]
    assert registrado.status is StatusLote.RECUSADO


async def test_boleto_e_guia(adapter, falso):
    await adapter.pagar_lote(lote(boleto()))
    await adapter.pagar_lote(lote(guia()))
    (corpo_boleto,) = falso.de_rota("v1/pagamentos/boletos")
    (corpo_guia,) = falso.de_rota("v1/pagamentos/tributos/barras")
    assert corpo_boleto["codigoBarra"] == BARRAS_BOLETO
    assert corpo_boleto["cpfCnpjBeneficiario"] == "22222222000222"
    assert corpo_boleto["valorPagamento"] == 60.0
    assert corpo_guia["codigoBarra"] == BARRAS_GUIA
    assert "cpfCnpjBeneficiario" not in corpo_guia
    assert falso.escopos_pedidos == [
        "multipag.boleto.pagar",
        "multipag.tributos.pagar",
    ]


async def test_id_transacao_estavel(adapter):
    assert adapter.id_transacao(pix_chave("a")) == adapter.id_transacao(pix_chave("a"))
    assert adapter.id_transacao(pix_chave("a")) != adapter.id_transacao(pix_chave("b"))
    assert len(adapter.id_transacao(pix_chave("a"))) == 32


@pytest.mark.parametrize(
    ("bruto", "status"),
    [
        ("AGENDADO", StatusPagamento.AGENDADO),
        ("AGUARDANDO_APROVACAO", StatusPagamento.AGUARDANDO_APROVACAO),
    ],
)
async def test_status_da_criacao(adapter, falso, bruto, status):
    falso.status_criacao = bruto
    registrado = await adapter.pagar_lote(lote(pix_chave()))
    assert registrado.pagamentos[0].status is status


@pytest.mark.parametrize(
    ("bruto", "status"),
    [
        ("SUCESSO", StatusPagamento.PAGO),
        ("ERRO", StatusPagamento.REJEITADO),
        ("CANCELADO", StatusPagamento.CANCELADO),
        ("AGUARDANDO_APROVACAO", StatusPagamento.AGUARDANDO_APROVACAO),
        ("APROVADO", StatusPagamento.EM_PROCESSAMENTO),
        ("NAO_APROVADO", StatusPagamento.CANCELADO),
        ("EXPIRADO", StatusPagamento.EXPIRADO),
    ],
)
async def test_consulta(adapter, falso, bruto, status):
    registrado = await adapter.pagar_lote(lote(pix_chave()))
    id_banco = registrado.pagamentos[0].id_banco
    falso.status_consulta = bruto
    consulta = await adapter.consultar_pagamento(id_banco, TipoPagamento.PIX)
    assert consulta.status is status
    assert consulta.id_banco == id_banco
    assert consulta.valor == Decimal("10.00")
    cabecalho = falso.cabecalhos[-1]
    assert cabecalho["x-conta"] == "000001"
    assert cabecalho["x-cooperativa"] == "0100"
    assert cabecalho["x-documento"] == CNPJ_ASSOCIADO
    if bruto == "SUCESSO":
        assert consulta.autenticacao.startswith("E9158")


async def test_consulta_de_boleto_e_guia_pela_rota_do_tipo(adapter, falso):
    b = (await adapter.pagar_lote(lote(boleto()))).pagamentos[0]
    g = (await adapter.pagar_lote(lote(guia()))).pagamentos[0]
    assert b.id_banco.startswith("boleto:") and g.id_banco.startswith("tributo:")
    await adapter.consultar_pagamento(b.id_banco, TipoPagamento.BOLETO)
    await adapter.consultar_pagamento(g.id_banco, TipoPagamento.GUIA)
    caminhos = [c for m, c in falso.chamadas if m == "GET"]
    assert caminhos[0].endswith(f"/v1/pagamentos/boletos/{b.id_banco[7:]}")
    assert caminhos[1].endswith(f"/v1/pagamentos/tributos/barras/{g.id_banco[8:]}")


async def test_status_desconhecido_na_consulta_nao_vira_estado(adapter, falso):
    registrado = await adapter.pagar_lote(lote(pix_chave()))
    falso.status_consulta = "PARCIAL"
    with pytest.raises(Validacao, match="nao mapeado"):
        await adapter.consultar_pagamento(
            registrado.pagamentos[0].id_banco, TipoPagamento.PIX
        )


async def test_status_desconhecido_na_criacao_e_indeterminado(adapter, falso):
    falso.status_criacao = "PARCIAL"
    registrado = await adapter.pagar_lote(lote(pix_chave("a"), pix_chave("b")))
    a, b = registrado.pagamentos
    assert a.status is StatusPagamento.INDETERMINADO
    assert a.id_banco.startswith("pix:")
    assert b.status is StatusPagamento.RECUSADO
    assert b.motivos == ("NAO_ENVIADO",)


async def test_sem_resposta_para_o_lote_e_guarda_o_id(adapter, falso):
    falso.falhas["v1/pagamentos/pix/chave"] = ["timeout"]
    registrado = await adapter.pagar_lote(lote(pix_chave("a"), pix_chave("b")))
    a, b = registrado.pagamentos
    assert a.status is StatusPagamento.INDETERMINADO
    assert a.id_banco == f"pix:{adapter.id_transacao(pix_chave('a'))}"
    assert a.motivos == ("SEM_RESPOSTA",)
    assert b.status is StatusPagamento.RECUSADO
    # Sem retry automatico: uma chamada de criacao so.
    posts = [c for m, c in falso.chamadas if m == "POST" and "/pagamentos/" in c]
    assert len(posts) == 1


async def test_recusa_do_banco_segue_para_as_outras(adapter, falso):
    falso.falhas["v1/pagamentos/pix/chave"] = [422]
    registrado = await adapter.pagar_lote(lote(pix_chave("a"), pix_chave("b")))
    a, b = registrado.pagamentos
    assert a.status is StatusPagamento.RECUSADO
    assert "Regra de negocio" in " ".join(a.motivos)
    assert b.status is StatusPagamento.EM_PROCESSAMENTO
    assert registrado.status is StatusLote.ACEITO_PARCIAL


async def test_data_no_passado(adapter, falso):
    registrado = await adapter.pagar_lote(
        lote(pix_chave(data=HOJE - timedelta(days=1)))
    )
    assert "passado" in registrado.pagamentos[0].motivos[0]
    assert falso.de_rota("v1/pagamentos/pix/chave") == []


async def test_cancelamento(adapter, falso):
    falso.status_criacao = "AGENDADO"
    falso.status_consulta = "AGENDADO"
    p = pix_chave(data=HOJE + timedelta(days=3))
    linha = (await adapter.pagar_lote(lote(p))).pagamentos[0]
    await adapter.cancelar_pagamentos(DEBITO, (linha.id_banco,))
    (corpo,) = falso.de_rota("v1/pagamentos/pix/cancelamentos")
    assert corpo == {
        "conta": "000001",
        "cooperativa": "0100",
        "documento": CNPJ_ASSOCIADO,
        "idTransacao": linha.id_banco[4:],
    }
    consulta = await adapter.consultar_pagamento(linha.id_banco, TipoPagamento.PIX)
    assert consulta.status is StatusPagamento.CANCELADO


async def test_cancelamento_recusado_e_id_invalido(adapter, falso):
    linha = (await adapter.pagar_lote(lote(boleto()))).pagamentos[0]
    with pytest.raises(Validacao, match="422"):
        await adapter.cancelar_pagamentos(DEBITO, (linha.id_banco,))
    with pytest.raises(Validacao, match="formato"):
        await adapter.cancelar_pagamentos(DEBITO, ("sem-tipo",))
    with pytest.raises(Validacao, match="nada"):
        await adapter.cancelar_pagamentos(DEBITO, ())


async def test_comprovante(adapter, falso):
    linha = (await adapter.pagar_lote(lote(guia()))).pagamentos[0]
    assert (await adapter.comprovante(linha.id_banco)).startswith(b"%PDF")


async def test_lote_e_local(adapter):
    with pytest.raises(NaoSuportado, match="LOTE_LOCAL"):
        await adapter.consultar_lote("1", TipoPagamento.PIX)
    numero = await adapter.reservar_numero_lote()
    assert len(numero) == 32


async def test_transferencia_nao_suportada(adapter):
    ted = pagamento(
        TipoPagamento.TRANSFERENCIA,
        conta_credito=ContaBancaria(agencia="1", conta="1", digito="1", compe="001"),
        favorecido_documento="11222333000181",
    )
    with pytest.raises(NaoSuportado):
        await adapter.pagar_lote(lote(ted))
