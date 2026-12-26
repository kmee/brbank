"""Tabelas de bancos do README e do site, geradas do que cada adapter declara.

Cada tabela fica gravada no Markdown entre ``<!-- tabela:nome -->`` e
``<!-- fim:nome -->``. Depois de mudar um adapter:

    uv run python docs/_tabelas.py

`tests/test_documentacao.py` falha se alguma ficar para tras.
"""

import re
from collections.abc import Callable, Iterable
from pathlib import Path

from brbank import registro
from brbank.adapters.pix_bacen import PERFIS
from brbank.capacidades import Capacidade
from brbank.dda import AdapterDda
from brbank.modelos import TipoInstrucao
from brbank.pagamento import CapacidadePagamento

RAIZ = Path(__file__).parent.parent
PAGINAS = (
    RAIZ / "README.md",
    *(RAIZ / "docs" / f"{n}.md" for n in ("index", "bancos", "pix", "pagamento")),
)
NOTAS = "https://github.com/kmee/brbank/blob/main/docs"
_BLOCO = re.compile(r"<!-- tabela:(\w+) -->\n.*?<!-- fim:\1 -->", re.DOTALL)


def _sim(condicao: bool) -> str:
    return "sim" if condicao else "-"


def _tabela(cabecalho: Iterable[str], linhas: Iterable[Iterable[str]]) -> str:
    cabecalho = list(cabecalho)
    corpo = [cabecalho, ["---"] * len(cabecalho), *linhas]
    return "\n".join("| " + " | ".join(linha) + " |" for linha in corpo)


def _cobranca() -> list[tuple[str, type]]:
    """Adapters de boleto por nome de exibicao (o Pix do BACEN tem tabela propria)."""
    nomes = [n for n in registro.listar_adapters() if n != "pix_bacen"]
    pares = [(n, registro.obter_classe(n)) for n in nomes]
    return sorted(pares, key=lambda par: par[1].nome_exibicao.casefold())


def _nome(adapter: str) -> str:
    if adapter in registro.listar_adapters():
        return registro.obter_classe(adapter).nome_exibicao
    return PERFIS[adapter].nome_exibicao


def resumo() -> str:
    """Um banco por linha, uma area da biblioteca por coluna."""
    boleto = dict(_cobranca())
    pagamento = {
        n: registro.obter_classe_pagamento(n)
        for n in registro.listar_adapters_pagamento()
    }
    extrato = {
        n: registro.obter_classe_extrato(n) for n in registro.listar_adapters_extrato()
    }
    linhas = []
    for n in sorted({*boleto, *PERFIS}, key=lambda n: _nome(n).casefold()):
        classe = boleto.get(n)
        capacidades = classe.capacidades if classe else Capacidade.NENHUMA
        pix_proprio = Capacidade.PIX_COB in capacidades
        validados = [
            area
            for area, validado in (
                ("boleto", classe and classe.validado_sandbox),
                ("Pix", n in PERFIS and PERFIS[n].validado_sandbox),
                ("pagamento", n in pagamento and pagamento[n].validado_sandbox),
                ("extrato", n in extrato and extrato[n].validado_sandbox),
            )
            if validado
        ]
        linhas.append(
            [
                _nome(n),
                _sim(classe is not None),
                _sim(Capacidade.HIBRIDO in capacidades),
                _sim(n in PERFIS or pix_proprio),
                _sim(n in pagamento),
                _sim(n in extrato),
                _sim(classe is not None and issubclass(classe, AdapterDda)),
                ", ".join(validados) or "-",
            ]
        )
    cabecalho = (
        "Banco",
        "Boleto",
        "Boleto com Pix",
        "Cobrança Pix",
        "Pagamento",
        "Extrato",
        "DDA",
        "Validado no banco",
    )
    return _tabela(cabecalho, linhas)


def boleto() -> str:
    colunas = {
        "Com Pix": Capacidade.HIBRIDO,
        "Alteração": Capacidade.ALTERACAO,
        "Baixa": Capacidade.BAIXA,
        "PDF do banco": Capacidade.PDF,
        "Webhook": Capacidade.WEBHOOK,
        "Registro assíncrono": Capacidade.EMISSAO_ASSINCRONA,
        "Recorrência": Capacidade.RECORRENCIA,
    }
    linhas = [
        [
            classe.nome_exibicao,
            f"`{nome}`",
            *(_sim(c in classe.capacidades) for c in colunas.values()),
            f"[notas]({NOTAS}/{nome}-duvidas.md)",
        ]
        for nome, classe in _cobranca()
    ]
    return _tabela(("Banco", "Adapter", *colunas, "Contrato"), linhas)


def instrucoes() -> str:
    colunas = {
        "Prorrogação": TipoInstrucao.PRORROGACAO,
        "Abatimento": TipoInstrucao.ABATIMENTO,
        "Protesto": TipoInstrucao.PROTESTO,
        "Negativação": TipoInstrucao.NEGATIVACAO,
        "Baixa": TipoInstrucao.BAIXA,
    }
    no_registro = {
        "Protesto no registro": Capacidade.PROTESTO_NO_REGISTRO,
        "Negativação no registro": Capacidade.NEGATIVACAO_NO_REGISTRO,
    }
    linhas = [
        [
            classe.nome_exibicao,
            *(_sim(i in (classe.instrucoes or ())) for i in colunas.values()),
            *(_sim(c in classe.capacidades) for c in no_registro.values()),
        ]
        for _, classe in _cobranca()
    ]
    return _tabela(("Banco", *colunas, *no_registro), linhas)


def pix() -> str:
    linhas = [
        [
            perfil.nome_exibicao,
            f"`{nome}`",
            "sandbox do banco" if perfil.validado_sandbox else "servidor de teste",
        ]
        for nome, perfil in sorted(
            PERFIS.items(), key=lambda par: par[1].nome_exibicao.casefold()
        )
    ]
    return _tabela(("Banco", "Perfil", "Onde foi testado"), linhas)


def pagamento() -> str:
    cap = CapacidadePagamento
    colunas = {
        "Boleto": cap.BOLETO,
        "Guia": cap.GUIA,
        "Pix": cap.PIX,
        "Pix copia e cola": cap.PIX_QRCODE,
        "Transferência": cap.TRANSFERENCIA,
        "Cancelamento": cap.CANCELAMENTO,
        "Webhook": cap.WEBHOOK,
    }
    linhas = []
    for nome in registro.listar_adapters_pagamento():
        classe = registro.obter_classe_pagamento(nome)
        tem = classe.capacidades_pagamento
        linhas.append(
            [
                _nome(nome),
                f"`{nome}`",
                *(_sim(c in tem) for c in colunas.values()),
                "local" if cap.LOTE_LOCAL in tem else "do banco",
                _sim(cap.LIBERACAO in tem),
                "homologação do banco"
                if classe.validado_sandbox
                else "servidor de teste",
            ]
        )
    cabecalho = (
        "Banco",
        "Adapter",
        *colunas,
        "Lote",
        "Liberação pela API",
        "Onde foi testado",
    )
    return _tabela(cabecalho, linhas)


TABELAS: dict[str, Callable[[], str]] = {
    "resumo": resumo,
    "boleto": boleto,
    "instrucoes": instrucoes,
    "pix": pix,
    "pagamento": pagamento,
}


def atualizar(texto: str) -> str:
    """Texto da pagina com as tabelas como o codigo as declara hoje."""

    def trocar(achado: re.Match[str]) -> str:
        nome = achado.group(1)
        return f"<!-- tabela:{nome} -->\n\n{TABELAS[nome]()}\n\n<!-- fim:{nome} -->"

    novo, trocas = _BLOCO.subn(trocar, texto)
    if not trocas:
        raise ValueError("pagina sem os marcadores de tabela")
    return novo


if __name__ == "__main__":
    for pagina in PAGINAS:
        pagina.write_text(
            atualizar(pagina.read_text(encoding="utf-8")), encoding="utf-8"
        )
