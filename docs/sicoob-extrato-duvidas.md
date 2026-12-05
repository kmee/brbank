# Sicoob Conta Corrente v4 (saldo e extrato): duvidas

`SicoobExtratoAdapter` (`brbank.adapters.sicoob_extrato`, entry point `sicoob` em
`brbank.adapters_extrato`). `validado_sandbox = False`. O swagger do portal
(`developers.sicoob.com.br`, Conta Corrente) so abre com login. Nada rodou contra o
sandbox.

## Fontes

Lidas como documentacao, nenhum codigo portado.

- Portal: `https://developers.sicoob.com.br/portal/documentacao?slugItem=apis&slugSubItem=conta-corrente`.
- ACBr `ACBrExtratoAPISicoob.pas` (LGPL): URLs de producao e sandbox, corpo
  `resultado` com `saldoAtual`, `saldoAnterior`, `saldoBloqueado`, `saldoLimite` e
  `transacoes[]` (`transactionId`, `tipo` CREDITO/DEBITO, `valor`, `data`, `dataLote`,
  `descricao`, `numeroDocumento`, `cpfCnpj`, `descInfComplementar`). Uma chamada por mes.
- Cliente `lucasmoraes804/SicoobAPI`, `SicoobContaCorrenteV4`:
  `GET /conta-corrente/v4/extrato/{mes}/{ano}` com `numeroContaCorrente`, `diaInicial`,
  `diaFinal`; `GET /conta-corrente/v4/saldo?numeroContaCorrente=`. O XML do pacote diz
  que o extrato cobre no maximo 3 meses e que o saldo devolve o disponivel atual e o
  limite.
- Conector Abstra, operacao `conta_corrente/get_extrato_by_mes_by_ano`: os mesmos
  parametros, mais `agruparCNAB`. `conta_corrente/get_saldo` pede `numeroContaCorrente`
  (nao e segmento de path).

## O que o adapter faz

| Item | Valor |
| --- | --- |
| Producao | `https://api.sicoob.com.br/conta-corrente/v4/extrato/{mes}/{ano}` |
| Sandbox | `https://sandbox.sicoob.com.br/sicoob/sandbox/conta-corrente/v4/extrato/{mes}/{ano}` |
| Token | o mesmo da cobranca, sem `client_secret`, escopo `cco_extrato`; header `client_id` |
| Conta | `numeroContaCorrente` = conta + DV, sem zero a esquerda |
| Recorte | `diaInicial` e `diaFinal` do periodo, que tem de caber num mes |
| Agrupamento | `agruparCNAB=false` |
| Saldo na pagina | `saldoAnterior` (ANTERIOR, data `desde`) e `saldoAtual` (FINAL, data `ate`) |

Bloqueio, limite e bloqueio judicial nao viram `SaldoExtrato`. `GET /saldo` nao e
chamado: e a posicao de agora, e num mes passado nao e o `saldoAtual` daquele extrato.
Poupanca (`/poupanca/...`) e outra API e nao esta neste adapter. Nao ha paginacao na
resposta: `cursor` e recusado.

O teto de 3 meses e lido em meses civis, incluindo o corrente. Em dezembro, outubro
passa e setembro nao.

## Duvidas

1. **Escopo.** Fontes citam `cco_extrato`, `cco_saldo` e, em codigo antigo,
   `cco_consulta` com `openid`. O adapter manda so `cco_extrato`, configuravel em
   `escopos`, no mesmo estilo da cobranca.
2. **`saldoAnterior` com `diaInicial`.** Nao esta dito se o saldo anterior e o do mes
   ou o do dia pedido. O adapter data esse saldo em `desde`.
3. **Sandbox.** O sandbox de cobranca publica token fixo. Nao conferimos se o mesmo
   token vale para conta corrente. `token_sandbox` existe para quando valer.
