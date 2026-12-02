from decimal import Decimal

import pytest
from pydantic import ValidationError

from brbank import (
    CanalLiquidacao,
    Encargos,
    EventoCanonico,
    MotivoBaixa,
    Pessoa,
    StatusCanonico,
    TabelaStatus,
    Titulo,
    TituloRegistrado,
    Validacao,
)
from brbank.documento import cnpj_valido, cpf_valido, normalizar_documento
from brbank.mascara import mascarar
from brbank.modelos import somar_informados
from tests.conftest import CPF_VALIDO, assert_sem_detalhe, fazer_titulo


def test_cpf_e_cnpj_numericos():
    assert normalizar_documento(CPF_VALIDO) == "52998224725"
    assert normalizar_documento("91.300.766/0001-47") == "91300766000147"
    assert not cpf_valido("11111111111")
    assert not cnpj_valido("11222333000180")


def test_cnpj_alfanumerico_exemplo_da_receita():
    assert normalizar_documento("12.ABC.345/01DE-35") == "12ABC34501DE35"
    assert normalizar_documento("12abc34501de35") == "12ABC34501DE35"


def test_cnpj_alfanumerico_aceita_letras_antes_vedadas():
    # I, O, U, Q e F nao sao vedadas: o DV vale pelo calculo, nao pela letra
    base = "IOUQF0000000"
    from brbank.documento import _PESOS_CNPJ_1, _PESOS_CNPJ_2, _dv_cnpj

    dv1 = _dv_cnpj(base, _PESOS_CNPJ_1)
    dv2 = _dv_cnpj(base + str(dv1), _PESOS_CNPJ_2)
    assert cnpj_valido(f"{base}{dv1}{dv2}")


@pytest.mark.parametrize("ruim", ["", "123", "12ABC34501DE36", "1234567890A"])
def test_documento_invalido(ruim):
    with pytest.raises(ValueError, match="CPF nem um CNPJ"):
        normalizar_documento(ruim)


def test_pessoa_tipo_e_repr_sem_pii():
    p = Pessoa(nome="Maria da Silva", documento=CPF_VALIDO)
    assert p.tipo == "FISICA"
    assert "Maria" not in repr(p)
    assert "52998224725" not in repr(p)


def test_valor_em_decimal_e_centavos():
    assert fazer_titulo(valor="10.005").valor == Decimal("10.01")
    with pytest.raises(ValidationError):
        fazer_titulo(valor=10.5)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        fazer_titulo(valor="0")


def test_titulo_e_imutavel():
    with pytest.raises(ValidationError):
        fazer_titulo().valor = Decimal(1)  # type: ignore[misc]
    assert isinstance(fazer_titulo(), Titulo)


def test_desconto_exige_percentual_e_dias():
    with pytest.raises(ValidationError):
        Encargos(desconto_percentual="5")


def test_protesto_dias_opcional_e_no_minimo_um():
    assert Encargos().protesto_dias is None
    assert Encargos(protesto_dias=1).protesto_dias == 1
    for invalido in (0, -3):
        with pytest.raises(ValidationError):
            Encargos(protesto_dias=invalido)


def test_negativacao_dias_opcional_e_no_minimo_um():
    assert Encargos().negativacao_dias is None
    assert Encargos(negativacao_dias=1).negativacao_dias == 1
    for invalido in (0, -3):
        with pytest.raises(ValidationError):
            Encargos(negativacao_dias=invalido)


def test_protesto_e_negativacao_sao_excludentes():
    with pytest.raises(ValidationError, match="excludentes"):
        Encargos(protesto_dias=5, negativacao_dias=15)


def test_mascara_dados_pessoais():
    saida = mascarar(
        {
            "pagador": {"nome": "Maria", "cpfCnpj": "52998224725", "uf": "MG"},
            "pdf": "JVBERi0" * 100,
            "msg": "doc 529.982.247-25 e 91300766000147 ok",
            "token": "abc",
        }
    )
    assert saida["pagador"] == {"nome": "***", "cpfCnpj": "***", "uf": "MG"}
    assert saida["pdf"] == "***"
    assert saida["token"] == "***"
    assert "529" not in saida["msg"] and "91300766" not in saida["msg"]
    assert mascarar('{"email": "a@b.c"}') == {"email": "***"}
    assert mascarar(b"abc") == "<bytes:3>"
    assert mascarar("A" * 400) == "<omitido:400>"


def test_erro_traz_resposta_mascarada():
    erro = Validacao("x", resposta_bruta='{"nome": "Maria"}')
    assert erro.resposta_bruta == {"nome": "***"}
    assert not erro.retryable


def test_tabela_status_desconhecido_levanta():
    tabela = TabelaStatus.criar("1", {"OK": StatusCanonico.LIQUIDADO})
    assert tabela.traduzir("ok") is StatusCanonico.LIQUIDADO
    with pytest.raises(Validacao):
        tabela.traduzir("OUTRO")


def test_detalhe_da_liquidacao_e_opcional():
    # Compativel com quem ja monta o titulo e o evento sem os campos novos.
    registrado = TituloRegistrado(
        banco="x", id_banco="1", status=StatusCanonico.LIQUIDADO
    )
    evento = EventoCanonico(banco="x", referencia="1", tipo=StatusCanonico.BAIXADO)
    assert_sem_detalhe(registrado)
    assert_sem_detalhe(evento)


def test_detalhe_da_liquidacao_preenchido():
    registrado = TituloRegistrado(
        banco="x",
        id_banco="1",
        status=StatusCanonico.LIQUIDADO,
        canal_liquidacao="PIX",
        valor_tarifa="1.50",
        motivo_baixa=MotivoBaixa.OUTRO,
    )
    assert registrado.canal_liquidacao is CanalLiquidacao.PIX
    assert registrado.valor_tarifa == Decimal("1.50")
    with pytest.raises(ValidationError):
        TituloRegistrado(
            banco="x", id_banco="1", status=StatusCanonico.LIQUIDADO, valor_tarifa=1.5
        )
    with pytest.raises(ValidationError):
        EventoCanonico(
            banco="x", referencia="1", tipo=StatusCanonico.BAIXADO, motivo_baixa="X"
        )


def test_somar_informados_nunca_inventa_zero():
    assert somar_informados(None, None) is None
    assert somar_informados(Decimal("1.10"), None) == Decimal("1.10")
    assert somar_informados(Decimal("1.10"), Decimal("2")) == Decimal("3.10")
