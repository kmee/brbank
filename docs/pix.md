# Pix

`pix_bacen` fala a API Pix padronizada pelo Banco Central (`/cob`, `/cobv`, `/webhook` e devolução).
O que muda de um banco para outro (endereço, escopos, cabeçalhos) fica num perfil:

```python
from brbank import Orquestrador
from brbank.adapters.pix_bacen import PixBacenAdapter, PixBacenConfig

config = PixBacenConfig(
    perfil="sicoob",
    conta="matriz",
    chave_pix="...",
    client_id="...",
    ambiente="producao",
    certificado_pem=certificado,
    chave_pem=chave,
)
adapter = PixBacenAdapter(config)

cobranca = await Orquestrador(adapter).emitir(titulo)
cobranca.pix_copia_cola
cobranca.txid
```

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

O `Titulo` é o mesmo do boleto. `modalidade` na configuração escolhe entre cobrança imediata (`cob`)
e com vencimento (`cobv`); juros, multa, desconto e abatimento só existem na `cobv`.

O `txid` sai da conta e da `chave_idempotencia`, então repetir o pedido com a mesma chave aponta para a
mesma cobrança.

## Pix dentro do boleto

Muitos bancos devolvem o Pix junto com o boleto. Nesse caso use o adapter de boleto do banco e leia
`registrado.pix_copia_cola`. A coluna "Boleto com Pix" em [Bancos](bancos.md) mostra quais.

## Devolver um Pix

```python
from decimal import Decimal

devolucao = await adapter.devolver_pix(e2eid, "devolucao-1", Decimal("50.00"))
```

A devolução não muda o status do título.

## Ler um Pix copia e cola

`ler_brcode` funciona sem rede. Ele confere o CRC e devolve chave, valor, recebedor e `txid`:

```python
from brbank import ler_brcode

qr = ler_brcode(texto)
qr.valor, qr.nome, qr.dinamico
```

No QR dinâmico, valor e recebedor ficam no banco de quem recebe, e só o banco de quem paga os confere.
