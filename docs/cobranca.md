# Cobrança

Todo adapter de boleto tem os mesmos métodos:

| Método | O que faz |
| --- | --- |
| `registrar_titulo(titulo)` | registra o boleto no banco |
| `consultar_titulo(id_banco)` | devolve o estado atual |
| `enviar_instrucao(id_banco, instrucao)` | prorroga, abate, protesta, negativa ou baixa |
| `baixar_titulo(id_banco)` | baixa o boleto |
| `obter_pdf(id_banco)` | PDF do banco, quando ele oferece |
| `parse_webhook(corpo, cabecalhos)` | converte o aviso do banco em eventos |

Para emitir, prefira o `Orquestrador`: ele guarda o resultado por `chave_idempotencia`, não chama o
banco de novo quando já tem a resposta e, se o banco informar qual título já existe, consulta em vez de
falhar.

## Se a resposta do registro se perder

Um timeout não diz se o banco registrou o boleto, e o transporte tenta de novo sozinho. Quando o banco
reconhece o título repetido pelo nosso número ou por uma chave, a nova tentativa não duplica. Quando é
o banco que gera o nosso número e ele não recebe chave nenhuma, o segundo pedido pode virar um segundo
boleto.

Até a biblioteca tratar esse caso, depois de um `Indisponivel` no registro procure o título no banco
pelo `seu_numero` antes de emitir de novo, e confira as emissões do dia contra a lista de boletos do
banco. Onde a configuração aceita `gerar_nosso_numero`, use uma função que devolva sempre o mesmo número
para o mesmo título.

## Juros, multa e desconto

```python
from decimal import Decimal
from brbank import Encargos

encargos = Encargos(
    multa_percentual=Decimal("2"),  # 2%
    juros_mensal_percentual=Decimal("1"),  # 1% ao mês
    desconto_percentual=Decimal("5"),
    desconto_dias_antes=5,  # até 5 dias antes do vencimento
)
```

Percentual vai em unidade de percentual: `2` quer dizer 2%. O desconto exige os dois campos juntos.
Encargo que o banco não aceita levanta erro antes da chamada.

## Instruções

```python
from datetime import date
from brbank import Instrucao, TipoInstrucao

await adapter.enviar_instrucao(
    registrado.id_banco,
    Instrucao(
        chave_idempotencia="fatura-1001-1-prorroga",
        tipo=TipoInstrucao.PRORROGACAO,
        nova_data_vencimento=date(2027, 2, 10),
    ),
)
```

Cada banco aceita um conjunto diferente, na [tabela de instruções](bancos.md#instrucoes). O que o
banco não faz levanta `NaoSuportado` sem chamar a API.

## Protesto e negativação automáticos

`Encargos.protesto_dias` e `Encargos.negativacao_dias` vão no registro do boleto e contam a partir do
vencimento. Um título leva um ou outro, nunca os dois.

| Banco | Protesto no registro | Negativação no registro |
| --- | --- | --- |
| Banco do Brasil | sim, validado na homologação | - |
| Sicredi | sim, até 99 dias | sim, até 99 dias |

Nos outros bancos o título é recusado com `NaoSuportado`, em vez de sair sem o protesto que você
pediu. Consulte `Capacidade.PROTESTO_NO_REGISTRO` antes de mostrar o campo em tela.

## Status

| Status | Quer dizer |
| --- | --- |
| `PENDENTE_REGISTRO` | o banco recebeu e ainda não confirmou; consulte de novo |
| `REGISTRADO` | em aberto, pode ser pago |
| `LIQUIDADO` | pago |
| `BAIXADO` | encerrado sem pagamento |
| `REJEITADO` | o banco recusou |

Código que o adapter não conhece levanta `Validacao`.

## Webhook

```python
eventos = adapter.parse_webhook(corpo, cabecalhos)

for evento in eventos:
    titulo = await adapter.consultar_titulo(evento.referencia)
```

O evento é um aviso. Consulte o banco antes de baixar a fatura no seu sistema. `evento.chave_dedup`
serve para descartar o aviso repetido.

## Detalhe da liquidação

`TituloRegistrado` e `EventoCanonico` trazem o que o banco informou sobre o pagamento:

| Campo | Conteúdo |
| --- | --- |
| `canal_liquidacao` | `PIX`, `CODIGO_BARRAS`, `CARTORIO`, `DEBITO_CONTA`, `FORA_DO_BANCO` ou `OUTRO` |
| `data_credito` | quando o valor entra na sua conta |
| `valor_tarifa` | tarifa da liquidação |
| `valor_juros_multa` | juros e multa pagos, somados |
| `valor_desconto`, `valor_abatimento` | o que foi descontado |
| `motivo_baixa` | `SOLICITACAO`, `DECURSO_PRAZO`, `PROTESTO`, `DUPLICIDADE`, `JUDICIAL` ou `OUTRO` |

`None` quer dizer que o banco não informou, nunca zero. Nada é calculado: a tarifa não é a diferença
entre o valor e o valor pago.

`FORA_DO_BANCO` aparece quando o beneficiário marcou o boleto como recebido no site do banco (hoje, só
o Inter). O título está quitado, mas nenhum valor entrou na conta.

### O que cada banco informa

C = na consulta, W = no webhook, - = o banco não informa ou a fonte oficial não basta.

| Banco | Canal | Crédito | Tarifa | Juros e multa | Desconto | Abatimento | Motivo da baixa |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Asaas | - | C, W | - | C, W | - | - | - |
| Banco do Brasil | C | C | - | C | C | C | C |
| Banrisul | - | C | C | C | C | C | - |
| Bradesco | C, só cartório e Pix | - | - | - | - | - | C |
| C6 Bank | C, W | C | - | - | - | - | - |
| Inter | C, W | - | - | - | - | - | C |
| Pix (API do BACEN) | C, W | - | - | C, W | C, W | C, W | C |
| Safrapay | C, W | - | - | - | - | - | C, Pix expirado |
| Santander | C, W | C, W | - | W | C | C | - |
| Sicoob | - | - | - | - | - | C | - |
| Sicredi | - | C, previsto | - | C | C | C | - |
| Unicred | W | W | W | W | W | W | C, W |

BTG, Caixa, Itaú, PinBank e Safra ainda não trazem esse detalhe, porque a documentação que temos não
define os campos com segurança.

??? note "Fonte de cada campo"

    - **Asaas:** OpenAPI v3 (`creditDate`, `interestValue`).
    - **Banco do Brasil:** OpenAPI Cobranças 3.2.2 (`codigoTipoLiquidacao`, `dataCreditoLiquidacao`,
      `valorJuroMoraRecebido` + `valorMultaRecebido`, `valorDescontoUtilizado`,
      `valorAbatimentoTotal`, `codigoTipoBaixaTitulo`).
    - **Banrisul:** OpenAPI da API Cobrança 1.6.1 (`titulo.operacoes`).
    - **Bradesco:** tabela 1 de status dos manuais 1.6.4 e com QR Code 1.0.5 (`codStatus`: 62 é
      cartório e 51 é Pix no boleto com QR Code).
    - **C6 Bank:** bankslip-v2-api 1.2.0 e webhook-api (`payment_type`, `payment_method`,
      `credit_date`).
    - **Inter:** OpenAPI da Cobrança v3 (`origemRecebimento` na consulta e no callback,
      `motivoCancelamento` na consulta).
    - **Pix:** `openapi.yaml` da API Pix do BACEN (`pix[].componentesValor`, status `REMOVIDA_*`).
    - **Safrapay:** portal de desenvolvedores (`paymentType` 4 é boleto sem QR Code e 8 é Pix;
      `Expired` do Pix).
    - **Santander:** OpenAPI 1.0.0 (`settlementData`) e guia oficial (status Liquidado é linha
      digitável; webhook com `paymentType`, `creditDate`, `interestValue` + `fine`). A tarifa
      (`settlementDutyValue`) não tem descrição, e o guia e o OpenAPI trocam os nomes do desconto e do
      abatimento no webhook, por isso ficaram de fora.
    - **Sicoob:** swagger v3 3.0.8.0 (`valorAbatimento`).
    - **Sicredi:** OpenAPI público da Cobrança 3.9.1 (`dadosLiquidacao`, `dataPrevisaoPagamento`).
    - **Unicred:** páginas do portal: webhook com `pagamento`, `credito`, `tarifa` e
      `codigoSituacao`; consulta com `motivo`.

## Recorrência

O Asaas gera a cobrança de cada ciclo sozinho. O adapter dele implementa `AdapterRecorrencia`:
`criar_assinatura`, `alterar_assinatura`, `suspender_assinatura`, `reativar_assinatura`,
`encerrar_assinatura`, `listar_cobrancas` e `criar_checkout`, que abre uma página hospedada para o
pagador informar o cartão. Nenhum dado de cartão passa pela biblioteca.

A cobrança nova chega pelo webhook comum, com `evento.id_recorrencia` preenchido. Os eventos de
assinatura e de checkout saem de `parse_webhook_recorrencia`.
