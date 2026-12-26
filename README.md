# brbank

[![PyPI](https://img.shields.io/pypi/v/brbank?label=PyPI&color=2e6885)](https://pypi.org/project/brbank/)
[![Python](https://img.shields.io/pypi/pyversions/brbank?label=Python&color=2e6885)](https://pypi.org/project/brbank/)
[![CI](https://github.com/kmee/brbank/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/kmee/brbank/actions/workflows/ci.yml)
[![Cobertura](https://img.shields.io/endpoint?url=https%3A%2F%2Fkmee.github.io%2Fbrbank%2Fcobertura.json)](https://github.com/kmee/brbank/actions/workflows/docs.yml)
[![Documentação](https://img.shields.io/badge/docs-kmee.github.io%2Fbrbank-2e6885)](https://kmee.github.io/brbank/)
[![Licença MIT](https://img.shields.io/pypi/l/brbank?label=licen%C3%A7a&color=2e8532)](https://github.com/kmee/brbank/blob/main/LICENSE)

Boleto, Pix, pagamento, extrato e DDA dos bancos brasileiros pela mesma interface, em Python
assíncrono. Você monta um `Titulo` e escolhe o banco; a biblioteca cuida do token, do mTLS, do
formato de cada API e da tradução dos status.

Funciona em qualquer projeto Python 3.10 ou mais novo. Não depende do Odoo.

**[Documentação](https://kmee.github.io/brbank/)** |
[Primeiros passos](https://kmee.github.io/brbank/comecar/) |
[Bancos](https://kmee.github.io/brbank/bancos/) |
[Referência da API](https://kmee.github.io/brbank/api/) |
[Changelog](https://github.com/kmee/brbank/blob/main/CHANGELOG.md)

> **Fase alfa.** Uma versão `0.0.x` pode mudar comportamento, e a mudança vem descrita no
> changelog. A última coluna da tabela mostra o que já rodou contra o ambiente de teste do próprio
> banco; o restante foi testado contra servidores que imitam cada API.

## Bancos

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

O que cada banco aceita em detalhe (instruções, tipos de pagamento, webhook) está em
[Bancos](https://kmee.github.io/brbank/bancos/).

## Instalação

```bash
pip install brbank
pip install "brbank[pdf]"   # com o gerador de boleto em PDF
```

## Um boleto em poucas linhas

O Sicoob publica no portal de desenvolvedores uma credencial de teste aberta, então dá para rodar
este exemplo sem ser cliente do banco:

```python
import asyncio
from datetime import date, timedelta

from brbank import Endereco, Orquestrador, Pessoa, Titulo
from brbank.adapters.sicoob import SicoobAdapter, SicoobConfig

config = SicoobConfig(
    conta="matriz",
    client_id="...",  # da página Sandbox do portal do Sicoob
    token_sandbox="...",  # idem
    ambiente="sandbox",
    numero_cliente=25546454,
    numero_conta_corrente="0",
    codigo_especie_documento="DM",
)

titulo = Titulo(
    chave_idempotencia="fatura-1001-1",
    seu_numero="1001-1",
    valor="150.00",
    vencimento=date.today() + timedelta(days=10),
    pagador=Pessoa(
        nome="Maria de Souza",
        documento="529.982.247-25",
        endereco=Endereco(
            logradouro="Rua das Flores",
            numero="10",
            bairro="Centro",
            cidade="Itajubá",
            uf="MG",
            cep="37500-000",
        ),
    ),
)


async def main():
    adapter = SicoobAdapter(config)
    try:
        registrado = await Orquestrador(adapter).emitir(titulo)
        print(registrado.status, registrado.linha_digitavel)
    finally:
        await adapter.aclose()


asyncio.run(main())
```

Trocar de banco é trocar o adapter e a configuração. `Titulo`, `TituloRegistrado`, os status e os
erros são os mesmos.

## O que vem na biblioteca

- **Cobrança:** registro, consulta, baixa, prorrogação, abatimento, protesto e negativação, com o
  detalhe da liquidação (canal, crédito, tarifa, juros).
- **Pix:** a API do Banco Central (`cob`, `cobv` e webhook) com um perfil por banco.
- **Pagamento:** boleto, guia, Pix (chave, conta e copia e cola) e transferência.
- **Extrato e DDA:** lançamentos e saldo da conta; boletos emitidos contra o seu CNPJ.
- **Recorrência:** assinaturas e checkout hospedado pelo Asaas.
- **Boleto em PDF:** recibo e ficha de compensação para banco cuja API não entrega o arquivo.
- **Funções sem rede:** linha digitável, código de barras, vencimento e leitura do Pix copia e cola.

Dinheiro é sempre `Decimal`. Na consulta da cobrança, status que a biblioteca não conhece vira erro,
nunca "pago". O webhook avisa que algo mudou, e quem confirma o pagamento é a consulta ao banco.

## Desenvolvimento

```bash
uv sync
uv run pytest                        # sem rede
uv run ruff check . && uv run ruff format --check .
uv run --group docs zensical serve   # o site, em http://localhost:8000
```

Para incluir um banco, veja [Novo banco](https://kmee.github.io/brbank/novo-banco/). Achou um
problema? Abra uma [issue](https://github.com/kmee/brbank/issues), sem credencial nem dado de
cliente.

## Licença

[MIT](https://github.com/kmee/brbank/blob/main/LICENSE). Feito pela [KMEE](https://kmee.com.br).
