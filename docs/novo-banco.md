# Novo banco

Um banco novo é uma classe que implementa `BankAdapter` e um entry point que a registra. Pode morar
aqui ou num pacote seu.

## Em um pacote separado

```toml
[project.entry-points."brbank.adapters"]
meubanco = "meu_pacote.meubanco:MeuBancoAdapter"
```

Depois de instalado, `criar_adapter("meubanco", config)` já funciona. Pagamento e extrato têm grupos
próprios: `brbank.adapters_pagamento` e `brbank.adapters_extrato`.

## O que o adapter declara

```python
class MeuBancoAdapter(BankAdapter):
    banco = "meubanco"
    nome_exibicao = "Meu Banco (999)"
    capacidades = Capacidade.BAIXA | Capacidade.PDF
    instrucoes = frozenset({TipoInstrucao.BAIXA})
    tabela_status = TabelaStatus.criar("1", {"ABERTO": StatusCanonico.REGISTRADO})
```

Quem integra lê isso da classe, sem credencial. Declare só o que a API faz: a suíte de contrato confere
as duas pontas.

## Regras

- Dinheiro em `Decimal`. A conversão para o formato do banco acontece na montagem do pedido.
- Status fora da tabela levanta erro.
- Campo que a documentação do banco não define fica de fora ou é recusado. Anote a dúvida em
  `docs/<banco>-duvidas.md`.
- Nada de dado pessoal ou segredo em log, exceção ou `repr`.
- Código e comentários em português sem acento, como o resto do repositório.

## Testes

1. Escreva um servidor falso em `tests/<banco>_falso.py`, com `httpx.MockTransport`.
2. Inclua o adapter em `FABRICAS`, em `tests/test_contrato.py`. Ele passa pelo mesmo ciclo dos outros.
3. Teste o que é particular do banco em `tests/test_<banco>.py`.
4. Rode `uv run python docs/_tabelas.py` para atualizar as tabelas do README e do site.

## Validar no banco

`validado_sandbox = True` só depois de rodar o ciclo contra o ambiente do próprio banco. Esses testes
ficam em `tests/integracao/`, com a marca `sandbox`, e não rodam por padrão. A credencial vem de
variável de ambiente e nunca entra no repositório:

```bash
BRBANK_SICOOB_SANDBOX_CLIENT_ID=... BRBANK_SICOOB_SANDBOX_TOKEN=... \
    uv run pytest -m sandbox tests/integracao
```

O Sicoob publica credencial de teste para todos. O Banco do Brasil pede uma aplicação "Em teste" no
portal ([passo a passo](https://github.com/kmee/brbank/blob/main/docs/bb-homologacao.md)). Os demais
exigem cadastro ou conta. Se você é cliente de um deles e pode rodar o ciclo, essa é a contribuição que
mais ajuda.
