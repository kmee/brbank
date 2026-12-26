# Extrato e DDA

## Extrato

```python
from datetime import date
from brbank import ContaBancaria, criar_adapter_extrato

adapter = criar_adapter_extrato("inter", config)
conta = ContaBancaria(agencia="0001", conta="1234567", digito="8")

cursor = None
while True:
    pagina = await adapter.listar_lancamentos(
        conta, date(2027, 1, 1), date(2027, 1, 31), cursor
    )
    for lancamento in pagina.lancamentos:
        print(lancamento.data, lancamento.valor_assinado, lancamento.descricao)
    cursor = pagina.cursor_proximo
    if cursor is None:
        break
```

O valor do lançamento é sempre positivo e o sentido vem em `sinal`; `valor_assinado` já junta os dois.
Os saldos ficam em `pagina.saldos`, separados dos lançamentos.

`id_lancamento` serve para não importar o mesmo lançamento duas vezes, mas dois lançamentos iguais no
mesmo dia (duas tarifas, dois Pix do mesmo valor) podem receber o mesmo. Compare também `id_transacao`
quando o banco o informa.

Os limites de período de cada banco estão em [Bancos](bancos.md#extrato). Passar do limite levanta
`Validacao` antes da chamada.

- **Sicoob:** poupança é outra API e fica de fora.
- **Itaú:** a especificação do portal exige login; o adapter foi montado com documentação pública e
  integrações de terceiros.

## DDA

O DDA (Débito Direto Autorizado) mostra os boletos emitidos contra o seu CNPJ. Hoje o BTG Pactual o
implementa:

```python
await adapter.ativar_dda(cnpj)

pagina = await adapter.listar_debitos(cnpj)
for debito in pagina.itens:
    print(debito.vencimento, debito.valor, debito.linha_digitavel)
```

`resumo_debitos` traz os totais, `alterar_debito(cnpj, id, oculto=True)` tira um boleto da lista e
`parse_webhook_dda` lê os avisos do banco.

### Vários processos, um token

O BTG pode trocar o refresh token a cada renovação. Quem roda em vários processos passa um `armazem`
(`brbank.auth.ArmazemToken`: `ler`, `gravar` e uma `trava` entre processos) e uma função
`ler_refresh_token`, e só um processo renova por vez.

### Simulador

A biblioteca traz um simulador da API de DDA do BTG, para testar sem conta no banco:

```bash
python -m brbank.simulador --porta 8899 --semente demo
```

As rotas, os dados da semente e os comandos de administração estão nas
[notas do simulador](https://github.com/kmee/brbank/blob/main/docs/simulador.md).
