# Banco Inter Banking v2 (saldo e extrato): duvidas

`InterExtratoAdapter` (`brbank.adapters.inter_extrato`, entry point `inter` em
`brbank.adapters_extrato`). `validado_sandbox = False`: so servidor falso. O sandbox
exige integracao cadastrada e certificado.

## Fontes

- OpenAPI oficial da Banking v2: `https://developers.inter.co/redocusaurus/swagger-banking-yaml.yaml`,
  lido em 05/12/2026. Operacoes `ExtratoComplete` (`GET /banking/v2/extrato/completo`) e
  `Saldo` (`GET /banking/v2/saldo`).
- O extrato simples (`GET /extrato`) e o PDF (`GET /extrato/exportar`) existem no mesmo
  contrato e nao sao usados: o simples nao pagina nem traz `idTransacao`, e o modelo
  canonico nao tem PDF.

## O que o adapter faz

| Rota | Uso |
| --- | --- |
| `GET /banking/v2/extrato/completo` | `listar_lancamentos`: `dataInicio`, `dataFim`, `pagina` (0), `tamanhoPagina` 100 |
| `GET /banking/v2/saldo?dataSaldo=` | na primeira pagina: dia anterior a `desde` (ANTERIOR) e `ate` (FINAL), campo `disponivel` |

Escopo `extrato.read`. mTLS no token e na chamada. `x-conta-corrente` so se
`conta_corrente` estiver na config e bater com a conta pedida (digitos com DV).
Periodo maximo de 90 dias, como o OpenAPI. Paginacao por scroll (acima de 10000
lancamentos) nao e usada.

Bloqueios (`bloqueadoCheque`, `bloqueadoJudicialmente`, `bloqueadoAdministrativo`) e
`limite` nao viram `SaldoExtrato`: o modelo so tem anterior e final, e o saldo liquido
e `disponivel`. `dataReferencia` (dia nao util, exemplo `01/01/2024`) substitui a data
pedida.

## Duvidas

1. **404 do extrato.** O OpenAPI descreve 404 como recurso nao encontrado, sem dizer se
   um periodo sem movimento devolve 404 ou lista vazia. O adapter nao transforma 404 em
   pagina vazia (ao contrario do BB, cuja doc diz isso).
2. **Saldo do dia anterior.** A doc diz que `dataSaldo` devolve o saldo daquele dia. O
   adapter usa o dia anterior a `desde` como ANTERIOR. Nao ha campo de saldo anterior no
   extrato.
3. **Paginacao tradicional acima de 10000.** A doc manda usar scroll. O adapter para na
   pagina em que `ultimaPagina` e true e nao abre scroll.
