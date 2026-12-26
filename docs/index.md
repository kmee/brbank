---
title: brbank
description: Boleto, Pix, pagamento, extrato e DDA dos bancos brasileiros pela mesma interface, em Python assíncrono.
hide:
  - navigation
  - toc
---

<div class="capa" markdown>
<div class="capa-texto" markdown>

# Os bancos brasileiros numa interface só

Boleto, Pix, pagamento, extrato e DDA em Python assíncrono. Você monta o título e escolhe o banco. A
biblioteca cuida do token, do mTLS, do formato de cada API e da tradução dos status.

```bash
pip install brbank
```

[Primeiros passos](comecar.md){ .md-button .md-button--primary }
[Ver os bancos](bancos.md){ .md-button }

</div>
<div class="capa-codigo" markdown>

```python
from brbank import Orquestrador, criar_adapter

adapter = criar_adapter("sicoob", config)
banco = Orquestrador(adapter)

boleto = await banco.emitir(titulo)
boleto.linha_digitavel
boleto.pix_copia_cola

boleto = await adapter.consultar_titulo(boleto.id_banco)
if boleto.status == "LIQUIDADO":
    print(boleto.valor_pago, boleto.canal_liquidacao)
```

</div>
</div>

## O que cada banco cobre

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

A última coluna mostra o que já rodou contra o ambiente de teste do próprio banco. O restante passa
pela mesma suíte de testes, contra servidores que imitam cada API. A biblioteca está em fase alfa:
antes de ligar um banco em produção, rode o seu ciclo na homologação dele.

## Por onde seguir

<div class="indice" markdown>

- [**Cobrança**](cobranca.md)

    Registro, instruções, protesto, detalhe da liquidação e webhook.

- [**Pix**](pix.md)

    Cobrança imediata e com vencimento pela API do Banco Central.

- [**Pagamento**](pagamento.md)

    Boleto, guia, Pix e transferência, em lote do banco ou linha a linha.

- [**Extrato e DDA**](extrato-dda.md)

    Lançamentos, saldo e os boletos emitidos contra o seu CNPJ.

- [**Boleto em PDF**](pdf.md)

    Recibo e ficha de compensação quando o banco não entrega o arquivo.

- [**Erros e segurança**](erros-seguranca.md)

    O que repetir, o que não repetir e como cuidar dos dados do pagador.

</div>

## Três regras do código

**Status desconhecido nunca vira "pago".** Um código fora da tabela do adapter levanta erro na
consulta, em vez de liquidar o título por suposição.

**Dinheiro é `Decimal`.** O modelo recusa `float` na entrada.

**`None` quer dizer "o banco não informou".** Tarifa, juros e data de crédito só aparecem quando a
resposta do banco traz o dado. A biblioteca não calcula esses valores por conta própria.
