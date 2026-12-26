# Pagamento

Pagar boleto, guia, Pix e transferência tem um contrato próprio, `AdapterPagamento`, com adapters
separados dos de cobrança.

!!! warning "Este módulo move dinheiro"

    Só o adapter do Banco do Brasil rodou contra a homologação do banco. Antes de usar outro em
    produção, faça o ciclo completo na homologação dele, com valores pequenos.

<!-- tabela:pagamento -->

| Banco | Adapter | Boleto | Guia | Pix | Pix copia e cola | Transferência | Cancelamento | Webhook | Lote | Liberação pela API | Onde foi testado |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Banco do Brasil (001) | `bb` | sim | sim | sim | - | sim | sim | - | do banco | sim | homologação do banco |
| Bradesco (237) | `bradesco` | sim | sim | sim | - | sim | sim | - | local | - | servidor de teste |
| Banco Inter (077) | `inter` | sim | sim | sim | sim | - | sim | sim | local | - | servidor de teste |
| Itaú (341) | `itau` | - | - | sim | sim | - | - | - | local | - | servidor de teste |
| Santander (033) | `santander` | sim | sim | sim | sim | sim | - | - | local | sim | servidor de teste |
| Sicoob (756) | `sicoob` | - | - | sim | sim | - | - | sim | local | - | servidor de teste |
| Sicredi (748) | `sicredi` | sim | sim | sim | - | - | sim | - | local | - | servidor de teste |

<!-- fim:pagamento -->

## Enviar um lote

```python
from datetime import date
from brbank import (
    ContaBancaria,
    DestinoPix,
    LotePagamento,
    Pagamento,
    TipoChavePix,
    TipoPagamento,
    criar_adapter_pagamento,
)

adapter = criar_adapter_pagamento("bb", config)
numero = await adapter.reservar_numero_lote()
# Grave o número no seu sistema antes de enviar.

lote = LotePagamento(
    chave_idempotencia="folha-2027-01",
    tipo=TipoPagamento.PIX,
    numero=numero,
    conta_debito=ContaBancaria(agencia="1234", conta="567890", digito="1"),
    pagamentos=(
        Pagamento(
            chave_idempotencia="folha-2027-01-001",
            tipo=TipoPagamento.PIX,
            valor="1500.00",
            data=date(2027, 1, 5),
            pix=DestinoPix(tipo_chave=TipoChavePix.EMAIL, chave="maria@example.com"),
        ),
    ),
)
enviado = await adapter.pagar_lote(lote)

for linha in enviado.pagamentos:
    print(linha.chave_idempotencia, linha.status, linha.motivos)
```

Um lote tem um só tipo de pagamento. O aceite e o estado vêm por linha.

No Inter e no Sicredi quem define a conta debitada é a configuração do adapter, e `conta_debito` não é
comparada com ela. Com mais de uma conta, crie um adapter por conta.

## Se a resposta não chegar

Um timeout não diz se o banco recebeu o pedido. O número reservado antes do envio existe para esse
caso: consulte o lote por ele e só reenvie se o banco não o conhecer.

Nos bancos de lote local, a linha sem resposta volta `INDETERMINADO`: pode ter sido paga. As linhas
seguintes não saem e voltam `RECUSADO` com o motivo `NAO_ENVIADO`. Confira a linha indeterminada pela
consulta, pelo extrato ou pelo webhook antes de tentar de novo.

No Inter, no Sicoob e no Sicredi, uma resposta que chega ilegível ou com HTTP 408 ou 409 hoje também
aparece como `RECUSADO`, mesmo que o banco tenha pago. Se `motivos` não trouxer uma recusa clara do
banco, confira do mesmo jeito antes de reenviar.

## Do banco ou local

| | Lote do banco | Lote local |
| --- | --- | --- |
| Quem agrupa | o banco | a biblioteca, que envia linha a linha |
| Acompanhar | `consultar_lote` | `consultar_pagamento` ou webhook |
| Quando paga | depois de `liberar_lote` | no envio, salvo quando o banco pede aprovação |

O Santander separa envio e autorização: `pagar_lote` cria os pagamentos e `autorizar_lote` faz o
dinheiro sair.

## Estados

| Status | Final | Quer dizer |
| --- | --- | --- |
| `ACEITO`, `AGENDADO`, `EM_PROCESSAMENTO` | não | o banco recebeu |
| `AGUARDANDO_APROVACAO` | não | alguém da empresa precisa aprovar no internet banking |
| `INDETERMINADO` | não | sem resposta no envio; confira antes de reenviar |
| `PAGO` | sim | pago |
| `RECUSADO`, `REJEITADO` | sim | o banco não aceitou ou não executou |
| `CANCELADO`, `EXPIRADO` | sim | não será pago |
| `DEVOLVIDO` | sim | foi pago e o valor voltou |

## Pix copia e cola

Use `TipoPagamento.PIX_QRCODE` com o código inteiro em `brcode`. A biblioteca confere o CRC e, no QR
estático com valor, exige que `valor` seja o mesmo. `pagar_com_juros_multa=True` autoriza o banco a
somar os encargos de uma cobrança vencida.

O Banco do Brasil não paga por QR Code na API de lote, só por chave ou conta.

## Linha digitável e código de barras

`Pagamento.codigo_barras` recebe os 44 dígitos do código de barras. Para partir da linha digitável:

```python
from brbank import normalizar_codigo_barras, tipo_codigo, vencimento_do_boleto

codigo = normalizar_codigo_barras(linha_digitavel)  # confere os dígitos
tipo_codigo(codigo)  # BOLETO ou GUIA
vencimento_do_boleto(codigo)  # já com o reinício do fator em 2025
```

Código que não confere levanta `ValueError`.
