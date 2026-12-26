# Erros e segurança

## Erros

Todos herdam de `ErroBrbank` e têm `retryable`, que diz se repetir a mesma chamada pode funcionar.

| Erro | Quando | Repetir? |
| --- | --- | --- |
| `Indisponivel` | 429, 5xx ou falha de rede | sim |
| `Validacao` | dado recusado, pela biblioteca ou pelo banco | não |
| `CredenciaisRecusadas` | o servidor de token recusou a credencial de vez | não, alguém precisa corrigir |
| `NaoSuportado` | o banco não faz essa operação | não |
| `Duplicado` | o título já existe no banco | consulte `erro.id_banco` |
| `AdapterNaoEncontrado` | nenhum adapter com esse nome | não |

```python
from brbank import CredenciaisRecusadas, ErroBrbank

try:
    await orquestrador.emitir(titulo)
except CredenciaisRecusadas:
    ...  # mantenha na fila e avise uma pessoa
except ErroBrbank as erro:
    if erro.retryable:
        ...  # volta para a fila
    else:
        ...  # mostre str(erro) a quem emitiu
```

`CredenciaisRecusadas` e `NaoSuportado` são tipos de `Validacao`: capture-os antes dela.

A mensagem traz o motivo que o banco deu, quando ele explica. `erro.status_http` e
`erro.resposta_bruta` ajudam no diagnóstico.

## Novas tentativas

O transporte repete sozinho em 429, 5xx e falha de rede, até quatro vezes, com espera crescente, e
respeita o `Retry-After` do banco. Um 401 renova o token e repete uma vez.

No pedido de token, a recusa definitiva do OAuth2 (`invalid_client`, `invalid_grant` e semelhantes)
levanta `CredenciaisRecusadas` na hora. Outro 4xx pode ser passageiro: o pedido é repetido até três
vezes e, se continuar, vira `Indisponivel`.

Nova tentativa depois de timeout pede cuidado quando a operação cria algo no banco. Veja o que fazer na
[cobrança](cobranca.md#se-a-resposta-do-registro-se-perder) e no
[pagamento](pagamento.md#se-a-resposta-nao-chegar).

## Dados pessoais e credenciais

- Nome, documento, endereço e e-mail ficam fora do `repr` dos modelos. Segredos ficam fora do `repr`
  das configurações.
- `resposta_bruta` e os erros passam por um mascaramento que troca por `***` os campos pessoais e os
  segredos que ele conhece pelo nome. Cada banco dá nomes diferentes aos campos, então guarde
  `resposta_bruta` com o mesmo cuidado dos dados do pagador.
- O certificado e a chave só tocam o disco durante a montagem do contexto TLS, em memória
  (`/dev/shm`) quando o sistema oferece.

!!! tip "Log do httpx"

    O `httpx` registra a URL de cada chamada no nível `INFO`, e alguns bancos recebem identificadores
    na URL. Em produção, suba o nível dele:

    ```python
    import logging

    logging.getLogger("httpx").setLevel(logging.WARNING)
    ```

Achou um dado sensível onde não devia? Escreva para `info@kmee.com.br` em vez de abrir uma issue
pública.

## Datas

"Hoje" é a data de Brasília, mesmo num servidor em UTC. Entre 21h e meia-noite as duas diferem, e um
boleto do dia pareceria vencido.
