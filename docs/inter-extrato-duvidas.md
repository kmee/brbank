# Banco Inter Banking v2 (saldo e extrato): duvidas

`InterExtratoAdapter` (`brbank.adapters.inter_extrato`, entry point `inter` em
`brbank.adapters_extrato`). `validado_sandbox = False`: o sandbox exige integracao cadastrada
e certificado, e nao foi usado. Extrato e saldo foram lidos na producao em 27/12/2026.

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

`GET /banking/v2/saldo` sem `dataSaldo` e a posicao de agora, em `consultar_posicao`: `disponivel`,
bloqueios (`bloqueadoCheque`, `bloqueadoJudicialmente`, `bloqueadoAdministrativo`) e `limite`. Com
`dataSaldo` o banco so devolve `disponivel`, entao esses campos nao entram no saldo do extrato. A
API nao tem saldo de investimento: a aplicacao e o resgate aparecem no extrato com `tipoTransacao`
`INVESTIMENTO`.

No saldo do extrato, `dataReferencia` (dia nao util, exemplo `01/01/2024`) substitui a data
pedida.

## Conferido na producao (27/12/2026)

- O escopo `extrato.read` e as duas rotas respondem como no OpenAPI. Os lancamentos vieram com
  `idTransacao`.
- `valor` vem como texto e com escrita variavel na mesma resposta: `10.0` e `10.00`.
  Por isso o id do lancamento usa o valor lido, com dois decimais.
- `dataInclusao` traz data e hora. Existe um campo `dataEfetivacao`, fora do OpenAPI lido.
- A mesma linha teve o mesmo id em consultas de 5 e de 60 dias.
- Saldo de sabado, domingo e feriado: `dataReferencia` e o ultimo dia util, mas `disponivel` ja
  inclui o movimento do fim de semana. Quem monta extrato diario deve conferir se o saldo
  anterior mais os lancamentos da o saldo final antes de usar os dois.
- Periodo sem movimento: 200, `transacoes` vazia, `totalPaginas` 0 e `ultimaPagina` **false**.
  Pagina vazia encerra a leitura.
- Saldo de um dia util ja fechado: o do dia pedido, entao o dia anterior a `desde` serve de
  saldo anterior.
- `GET /saldo` respondeu 500 em tres tentativas seguidas e 200 na quarta. As novas tentativas do
  transporte cobriram.

- O saldo sem `dataSaldo` trouxe os cinco valores, com zero onde nao ha bloqueio nem limite.
- `detalhes` do Pix enviado pela API traz `codigoSolicitacao` e `endToEndId`; o recebido traz
  `endToEndId` e, quando vem de cobranca, `txId`.

## Duvidas

1. **Paginacao tradicional acima de 10000.** A doc manda usar scroll. O adapter para na
   pagina em que `ultimaPagina` e true e nao abre scroll.
2. **Linha do dia.** Falta ver se algum campo do id muda entre o dia do lancamento e o seguinte.
