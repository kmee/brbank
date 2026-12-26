# CLAUDE.md

Biblioteca `brbank` (cobranca bancaria unificada). Nao importar nada do Odoo.

```bash
uv sync                          # instala (inclui o entry point brbank.adapters)
uv run pytest                    # testes (sem rede: httpx.MockTransport)
uv run pytest --cov=brbank       # cobertura (meta 80% no core)
uv run ruff check .              # lint
uv run python docs/_tabelas.py   # regrava as tabelas de bancos do README e do site
uv run --group docs zensical serve   # o site (kmee.github.io/brbank) em localhost:8000
```

## Layout

- `src/brbank/`: `modelos` (B1), `adapter` (B2), `capacidades` (B3), `registro` (B4),
  `transporte` (B5), `auth` (B6), `envelope` (B7), `erros` (B8), `status` (B9),
  `orquestrador` (B10), `mascara` (LGPD), `documento` (CPF/CNPJ).
- `src/brbank/adapters/<banco>.py`: um adapter por banco, registrado em
  `[project.entry-points."brbank.adapters"]`; os de pagamento (`<banco>_pagamento.py`,
  `AdapterPagamento`) em `"brbank.adapters_pagamento"`.
- `tests/test_contrato.py`: suite comum registrar -> consultar -> baixar; adapter
  novo entra em `FABRICAS` com um servidor falso.

## Documentacao

- `README.md` e a porta de entrada (GitHub e PyPI: links absolutos). O detalhe fica no site, em
  `docs/*.md`, publicado por `.github/workflows/docs.yml` a cada push no `main`.
- README e paginas do site em portugues com acento. As notas `docs/<banco>-duvidas.md` seguem como
  estao e nao entram no site.
- As tabelas entre `<!-- tabela:... -->` e `<!-- fim:... -->` saem do codigo: nunca editar a mao.
  `tests/test_documentacao.py` reprova tabela velha.
- PR que muda comportamento atualiza a pagina correspondente em `docs/`.

## Regras

- Dinheiro sempre `Decimal`. Nunca logar nem guardar PII/segredo em claro: usar `mascarar`.
- CNPJ alfanumerico: A-Z sem letras vedadas, DV por ASCII-48.
- Adapter portado de modulo Odoo: citar a origem no docstring e listar divergencias.
- Idioma: codigo, nomes (inclusive privados e de teste), comentarios, docstrings e mensagens em
  portugues sem acento. Excecoes so o que ja e API publica (`BankAdapter`, `parse_webhook`,
  `aclose`) e os termos de protocolo (campos OAuth2, nomes da API do banco). Nome publico ja
  publicado no PyPI nao muda sem apelido e aviso de depreciacao.
- PR que muda o que a biblioteca faz entra no `CHANGELOG.md`, em "Não lançado". O PR `[REL]` passa
  esses itens para a versao nova, e o texto dela e o do release no GitHub.
- Texto sem travessao nem caractere tipografico (so teclado QWERTY). Commits:
  `[ADD]`/`[FIX]` em portugues, sem Co-Authored-By, trailer `Assisted-by: Claude`.
