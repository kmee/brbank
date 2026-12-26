# Primeiros passos

## Instalar

```bash
pip install brbank
```

Precisa de Python 3.10 ou mais novo. O gerador de [boleto em PDF](pdf.md) é um extra:

```bash
pip install "brbank[pdf]"
```

## Emitir o primeiro boleto

O Sicoob publica uma credencial de teste aberta (Client ID e token fixos, na página Sandbox do
portal de desenvolvedores). Com ela dá para rodar este exemplo sem ser cliente do banco.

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

O sandbox do Sicoob confere a requisição e devolve sempre a mesma resposta de exemplo. Ele prova que
o pedido está certo, mas o boleto que volta não é o seu.

## O que você acabou de usar

| Peça | Papel |
| --- | --- |
| `SicoobConfig` | Credenciais e dados do convênio. Cada banco tem a sua, com os campos que ele exige. |
| `SicoobAdapter` | Fala com a API do banco. Todos têm os mesmos métodos. |
| `Titulo` | O boleto, igual para qualquer banco. |
| `Orquestrador` | Guarda o resultado por `chave_idempotencia` e isola a falha de cada título no lote. |
| `TituloRegistrado` | O que o banco devolveu: status, linha digitável, código de barras, Pix. |

A `chave_idempotencia` é sua: use algo que identifique a parcela no seu sistema e não mude entre uma
tentativa e outra. O orquestrador guarda os resultados em memória; em produção, passe um
`repositorio` que grave no seu banco de dados, para o resultado sobreviver a um reinício. Leia também o
que fazer quando [a resposta do registro se perde](cobranca.md#se-a-resposta-do-registro-se-perder).

## Emitir vários

```python
resultados = await Orquestrador(adapter, concorrencia=10).emitir_em_varios(titulos)

for r in resultados:
    if r.ok:
        print(r.chave, r.registrado.linha_digitavel)
    else:
        print(r.chave, "falhou:", r.erro)
```

A ordem da saída é a da entrada, e a falha de um título não derruba os outros.

## Certificado do banco

A maior parte dos bancos exige mTLS em produção. O certificado e a chave vão em bytes, direto do seu
cofre de segredos:

```python
config = InterConfig(
    conta="matriz",
    client_id="...",
    client_secret="...",
    conta_corrente="123456",
    certificado_pem=certificado,
    chave_pem=chave,
)
```

## Um adapter por conta

O adapter guarda o cliente HTTP e o token de uma conta. Crie um por conta bancária, reaproveite
enquanto o processo viver e feche com `aclose()`. Ele pertence ao event loop em que foi usado: quem
chama `asyncio.run()` a cada tarefa cria um adapter novo em cada uma.

## Descobrir bancos em tempo de execução

```python
from brbank import Capacidade, listar_adapters, obter_classe

for nome in listar_adapters():
    classe = obter_classe(nome)
    print(nome, classe.nome_exibicao, Capacidade.WEBHOOK in classe.capacidades)
```

As capacidades, as instruções aceitas e o nome para exibir em tela ficam na classe, então a consulta
não precisa de credencial.
