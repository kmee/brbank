# Itau Account Statement v1 (saldo e extrato): duvidas

`ItauExtratoAdapter` (`brbank.adapters.itau_extrato`, entry point `itau` em
`brbank.adapters_extrato`). `validado_sandbox = False`. A especificacao do portal
so abre com login. Nada rodou contra o Itau.

## Fontes

Grau: **oficial e publico** o que o portal mostra sem login; **terceiros** o contrato
de rota e payload, porque o OpenAPI nao e publico.

- O1. O produto Extrato tem credencial propria:
  `https://devportal.itau.com.br/certificado-dinamico-credenciais` (a experiencia nova
  atende so o Extrato).
- O2. OAuth2 `client_credentials` + mTLS em producao, token de 5 minutos em
  `sts.itau.com.br`, sandbox sem mTLS:
  `https://devportal.itau.com.br/autenticacao-documentacao`.
- T1. `sistem-atc/bank-sdk`, `StatementMethods` e os DTOs `Statement/*`, com a fixture
  de `tests/Feature/ItauStatementTest.php`: host
  `https://account-statement.api.itau.com`, path
  `/account-statement/v1/statements/{statementsId}`, campos `events`, `balances`,
  `pagination`.
- T2. Conector Abstra "Itau Extratos", operacao
  `account_statement/get_statements_by_statement_id`, parametros `statementId`, `type`,
  `start_date`, `end_date`, `page`, `page_size` (os mesmos que T1 envia).

Nao ha pagina publica do Itau com o JSON de resposta. O payload implementado e o da
fixture de T1, conferido no nome dos parametros de T2. Nao foi chutado um path.

## O que o adapter faz

| Item | Valor |
| --- | --- |
| Producao | `GET https://account-statement.api.itau.com/account-statement/v1/statements/{id}` |
| Sandbox | `https://api.itau.com.br/sandbox/account-statement/v1` (padrao de T1, nao confirmado numa pagina do Itau; `url_base` troca) |
| Token | producao `https://sts.itau.com.br/api/oauth/token`; sandbox o mesmo host ja usado na cobranca (`sandbox.devportal.itau.com.br/api/oauth/jwt`) |
| `statementsId` | agencia 4 + conta 7 + DAC 1 |
| `type` | `current_account`, ou `savings_account` se `ContaBancaria.poupanca` |
| Pagina | `page` desde 1, `page_size` 100; `links.next` vazio encerra |
| Lancamento | `events[]`: `operation` C/D, `amount.value`, data `date.accounting` |
| Saldo | `balances[]` na mesma resposta, separado dos eventos |

`saldo_disponivel` e `saldo_disponivel_dia` viram FINAL. Tipo cujo nome contem
"anterior" vira ANTERIOR. `saldo_bloqueado` e `saldo_aplic_aut` ficam de fora.
`saldo_total` so vira FINAL se a pagina nao trouxer saldo disponivel.

`GET /balances` (posicao de agora, sem periodo) existe em T1 e nao e chamado:
a posicao do periodo ja vem em `balances`.

## Duvidas

1. **Host de sandbox.** T1 marca o prefixo como configuravel. O padrao pode nao ser o
   slug que o portal gera para a aplicacao.
2. **Enum completo de `balances[].type`.** T1 lista `saldo_disponivel`, `saldo_total`,
   `saldo_bloqueado`, `saldo_aplic_aut`, `saldo_disponivel_dia` e reticencias. Tipo com
   "anterior" e uma leitura do nome, nao um valor visto na fixture.
3. **Periodo maximo.** Nao achei limite de dias na fixture nem nos parametros. O adapter
   nao inventa um teto.
4. **Escopo OAuth.** A cobranca do Itau nao manda escopo; T1 tambem nao mostra escopo no
   extrato. O adapter nao envia.
