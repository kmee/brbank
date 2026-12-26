# CLAUDE.md

Biblioteca `brbank` (cobranca bancaria unificada). Nao importar nada do Odoo.

```bash
uv sync                          # instala (inclui o entry point brbank.adapters)
uv run pytest                    # testes (sem rede: httpx.MockTransport)
uv run pytest --cov=brbank       # cobertura (meta 80% no core)
uv run ruff check .              # lint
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
