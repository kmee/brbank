# Inter: edicao da cobranca (Cobranca v3)

Fonte: OpenAPI oficial da Cobranca v3, em developers.inter.co, lida em 26/12/2026.

| Tema | O que a API diz | O que o adapter faz |
|---|---|---|
| Rota | `PATCH /cobranca/v3/cobrancas/{codigoSolicitacao}`, escopo `boleto-cobranca.write` | `enviar_instrucao` com `PRORROGACAO` |
| O que edita | `dataVencimento` (hoje ou futuro) e `valorNominal` (de 2,50 a 99.999.999,99) | so o vencimento |
| Resposta | `status` (`PROCESSANDO`, `SUCESSO`, `FALHA`) e `codigoEdicao` | recusa imediata vira `Validacao` |
| Acompanhamento | `GET /cobranca/v3/cobrancas/edicao/{codigoEdicao}`, ate 30 minutos | tres consultas de 2 segundos; depois devolve o titulo sem `vencimento` |
| Limite | 10 edicoes por minuto | o transporte repete no 429 |
| Vencimento atual | `cobranca.dataVencimento` na consulta | `TituloRegistrado.vencimento` |

## Conferido em producao (26/12/2026)

- Vencimento trocado no site do banco: a consulta passa a trazer a data nova em
  `dataVencimento`, e a linha digitavel continua a mesma.
- Prorrogacao pela API (`PATCH`): 200 na edicao, `SUCESSO` na primeira consulta, 2 s
  depois, e a consulta da cobranca ja com a data nova.

## Em aberto

- O valor editado no site do banco tambem volta na consulta (`valorNominal`), e
  `TituloRegistrado` nao o expoe.
- `MARCADO_RECEBIDO` (o cedente marca no site que recebeu por fora) sai como `LIQUIDADO` com
  `canal_liquidacao` `FORA_DO_BANCO`. Falta ver no banco real o que vem em
  `valorTotalRecebido` e em `origemRecebimento`.
