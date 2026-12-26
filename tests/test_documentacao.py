"""As tabelas do README e do site mostram o que o codigo declara."""

import importlib.util
from pathlib import Path

import pytest


def _carregar():
    caminho = Path(__file__).parent.parent / "docs" / "_tabelas.py"
    spec = importlib.util.spec_from_file_location("tabelas_docs", caminho)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


TABELAS = _carregar()


@pytest.mark.parametrize("pagina", TABELAS.PAGINAS, ids=lambda p: p.name)
def test_tabelas_em_dia(pagina):
    texto = pagina.read_text(encoding="utf-8")
    assert TABELAS.atualizar(texto) == texto, (
        "tabela velha: rode `uv run python docs/_tabelas.py`"
    )
