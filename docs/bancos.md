# Bancos

Estas tabelas são geradas do que cada adapter declara no código.

## Visão geral

<!-- tabela:resumo -->

| Banco | Boleto | Boleto com Pix | Cobrança Pix | Pagamento | Extrato | DDA | Validado no banco |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Asaas | sim | sim | sim | - | - | - | - |
| Banco do Brasil (001) | sim | - | sim | sim | sim | - | boleto, Pix, pagamento |
| Banco Inter (077) | sim | sim | sim | sim | sim | - | - |
| Banrisul (041) | sim | sim | - | - | - | - | - |
| Bradesco (237) | sim | sim | sim | sim | - | - | - |
| BTG Pactual (208) | sim | sim | - | - | - | sim | - |
| C6 Bank (336) | sim | sim | - | - | - | - | - |
| Caixa (104) | sim | sim | - | - | - | - | - |
| Efí | - | - | sim | - | - | - | - |
| Itaú (341) | sim | sim | sim | sim | sim | - | - |
| PinBank | sim | - | - | - | - | - | - |
| Safra (422) | sim | - | - | - | - | - | - |
| Safrapay (gateway do Safra) | sim | - | sim | - | - | - | - |
| Santander (033) | sim | sim | sim | sim | - | - | - |
| Sicoob (756) | sim | sim | sim | sim | sim | - | boleto, Pix |
| Sicredi (748) | sim | sim | sim | sim | - | - | - |
| Unicred (136) | sim | - | - | - | - | - | - |

<!-- fim:resumo -->

**Validado no banco** quer dizer que o ciclo rodou contra o sandbox ou a homologação do próprio
banco. Os outros adapters passam pela mesma suíte (registrar, consultar, baixar) contra um servidor
que imita a API, montado a partir da documentação do banco.

## Boleto

<!-- tabela:boleto -->

| Banco | Adapter | Com Pix | Alteração | Baixa | PDF do banco | Webhook | Registro assíncrono | Recorrência | Contrato |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Asaas | `asaas` | sim | sim | sim | sim | sim | - | sim | [notas](https://github.com/kmee/brbank/blob/main/docs/asaas-duvidas.md) |
| Banco do Brasil (001) | `bb` | - | sim | sim | - | - | - | - | [notas](https://github.com/kmee/brbank/blob/main/docs/bb-duvidas.md) |
| Banco Inter (077) | `inter` | sim | sim | sim | sim | sim | sim | - | [notas](https://github.com/kmee/brbank/blob/main/docs/inter-duvidas.md) |
| Banrisul (041) | `banrisul` | sim | sim | sim | sim | - | - | - | [notas](https://github.com/kmee/brbank/blob/main/docs/banrisul-duvidas.md) |
| Bradesco (237) | `bradesco` | sim | sim | sim | - | sim | - | - | [notas](https://github.com/kmee/brbank/blob/main/docs/bradesco-duvidas.md) |
| BTG Pactual (208) | `btg` | sim | sim | sim | sim | sim | sim | - | [notas](https://github.com/kmee/brbank/blob/main/docs/btg-duvidas.md) |
| C6 Bank (336) | `c6` | sim | sim | sim | sim | sim | - | - | [notas](https://github.com/kmee/brbank/blob/main/docs/c6-duvidas.md) |
| Caixa (104) | `caixa` | sim | sim | sim | - | - | - | - | [notas](https://github.com/kmee/brbank/blob/main/docs/caixa-duvidas.md) |
| Itaú (341) | `itau` | sim | sim | sim | - | - | sim | - | [notas](https://github.com/kmee/brbank/blob/main/docs/itau-duvidas.md) |
| PinBank | `pinbank` | - | - | sim | - | - | sim | - | [notas](https://github.com/kmee/brbank/blob/main/docs/pinbank-duvidas.md) |
| Safra (422) | `safra` | - | - | - | - | - | - | - | [notas](https://github.com/kmee/brbank/blob/main/docs/safra-duvidas.md) |
| Safrapay (gateway do Safra) | `safrapay` | - | sim | sim | sim | sim | sim | - | [notas](https://github.com/kmee/brbank/blob/main/docs/safrapay-duvidas.md) |
| Santander (033) | `santander` | sim | sim | sim | sim | sim | - | - | [notas](https://github.com/kmee/brbank/blob/main/docs/santander-duvidas.md) |
| Sicoob (756) | `sicoob` | sim | sim | sim | sim | - | - | - | [notas](https://github.com/kmee/brbank/blob/main/docs/sicoob-duvidas.md) |
| Sicredi (748) | `sicredi` | sim | sim | sim | sim | sim | - | - | [notas](https://github.com/kmee/brbank/blob/main/docs/sicredi-duvidas.md) |
| Unicred (136) | `unicred` | - | - | sim | sim | sim | sim | - | [notas](https://github.com/kmee/brbank/blob/main/docs/unicred-duvidas.md) |

<!-- fim:boleto -->

A coluna **Contrato** leva às notas de cada integração: de onde veio cada campo, o que foi conferido
e o que ainda falta confirmar com o banco.

Algumas capacidades dependem da configuração da conta:

- **Asaas:** `billing_type` escolhe boleto, Pix ou a fatura hospedada.
- **Banco do Brasil:** `indicador_pix=True` pede ao banco o QR Code no boleto.
- **Banrisul, BTG, Caixa e Sicredi:** o boleto sai com Pix por padrão; `hibrido=False` desliga.
- **Bradesco:** boleto com QR Code por `hibrido=True` e webhook por `webhook=True`.
- **Inter:** toda cobrança sai com Pix.
- **Itaú:** o boleto com Pix é o produto Bolecode, ligado por padrão; `bolecode=False` desliga.
- **Safrapay:** boleto, ou Pix com QR Code de 30 minutos.
- **Santander:** boleto com Pix quando a conta informa a chave Pix.

### De onde vem cada contrato

| Banco | Produto | Fonte |
| --- | --- | --- |
| Asaas | API v3, por chave de API e sem convênio bancário | OpenAPI oficial |
| Banco do Brasil | Cobrança v2, convênio de 6 ou 7 dígitos | homologação do banco |
| Banrisul | Cobrança v1 | especificação oficial |
| Bradesco | Cobrança convencional e com QR Code | manuais oficiais |
| BTG Pactual | Banking Collections | especificação oficial |
| C6 Bank | Bolepix v2 | especificação oficial |
| Caixa | SIGCB, webservice SOAP | WSDL oficial |
| Inter | Cobrança v3 | OpenAPI oficial e módulo Odoo em produção |
| Itaú | Cobrança v2 e Bolecode | documentação pública e integrações de terceiros (a especificação exige login) |
| PinBank | Boleto com corpo cifrado em AES-CBC | módulo Odoo em produção |
| Safra | Cobrança v1 | documentação pública e integrações de terceiros |
| Safrapay | Gateway v2 | portal de desenvolvedores |
| Santander | Gestão de Boletos v2 | OpenAPI e guias oficiais |
| Sicoob | Cobrança v3 | swagger oficial e sandbox do banco |
| Sicredi | Cobrança v2 | OpenAPI público |
| Unicred | Cobrança, com webhook cifrado | portal de desenvolvedores |

Inter e PinBank herdam a lógica de módulos Odoo que já rodam em produção, mas o adapter da biblioteca
ainda não fez o ciclo completo no ambiente de teste desses bancos.

## Instruções

<!-- tabela:instrucoes -->

| Banco | Prorrogação | Abatimento | Protesto | Negativação | Baixa | Protesto no registro | Negativação no registro |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Asaas | sim | sim | - | - | sim | - | - |
| Banco do Brasil (001) | sim | sim | - | - | sim | sim | - |
| Banco Inter (077) | sim | - | - | - | sim | - | - |
| Banrisul (041) | sim | sim | - | - | sim | - | - |
| Bradesco (237) | sim | sim | sim | sim | sim | - | - |
| BTG Pactual (208) | sim | sim | - | - | sim | - | - |
| C6 Bank (336) | sim | - | - | - | sim | - | - |
| Caixa (104) | sim | sim | - | - | sim | - | - |
| Itaú (341) | sim | sim | sim | - | sim | - | - |
| PinBank | - | - | - | - | - | - | - |
| Safra (422) | - | - | - | - | - | - | - |
| Safrapay (gateway do Safra) | sim | - | - | - | sim | - | - |
| Santander (033) | sim | sim | sim | - | sim | - | - |
| Sicoob (756) | sim | sim | sim | - | sim | - | - |
| Sicredi (748) | sim | sim | - | - | sim | sim | sim |
| Unicred (136) | - | - | - | - | sim | - | - |

<!-- fim:instrucoes -->

Instrução fora da tabela levanta `NaoSuportado` antes de chamar o banco.

- **Banco do Brasil:** também protesta por instrução quando a conta configura `dias_protesto`.
- **Bradesco:** protesto e negativação só no boleto sem QR Code.
- **Safrapay:** o Pix só aceita baixa.

Para saber o que vale numa conta específica, use `classe.instrucoes_da_config(ajustes)`.

## Pix

<!-- tabela:pix -->

| Banco | Perfil | Onde foi testado |
| --- | --- | --- |
| Banco do Brasil | `bb` | sandbox do banco |
| Banco Inter | `inter` | servidor de teste |
| Bradesco | `bradesco` | servidor de teste |
| Efí | `efi` | servidor de teste |
| Itaú | `itau` | servidor de teste |
| Santander | `santander` | servidor de teste |
| Sicoob | `sicoob` | sandbox do banco |
| Sicredi | `sicredi` | servidor de teste |

<!-- fim:pix -->

O adapter é um só, `pix_bacen`, e o perfil escolhe o banco. Veja [Pix](pix.md).

## Pagamento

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

Lote **local** é o banco que paga um por vez: a biblioteca envia linha a linha e o acompanhamento é
por pagamento. Veja [Pagamento](pagamento.md).

## Extrato

| Banco | Adapter | Saldo | Limites |
| --- | --- | --- | --- |
| Banco do Brasil | `bb` | anterior e final, no próprio extrato | 31 dias por consulta |
| Inter | `inter` | disponível | 90 dias |
| Itaú | `itau` | final, no próprio extrato | paginado pelo banco |
| Sicoob | `sicoob` | anterior e atual, no próprio extrato | um mês por chamada, últimos 3 meses |

Nenhum extrato foi validado no ambiente do banco ainda. Veja [Extrato e DDA](extrato-dda.md).
