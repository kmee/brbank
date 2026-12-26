# Boleto em PDF

Alguns bancos não entregam o PDF do boleto pela API (Banco do Brasil e Bradesco, por exemplo). Para
eles, `brbank.pdf` gera o recibo do pagador e a ficha de compensação no leiaute da Febraban, um boleto
por página A4.

```bash
pip install "brbank[pdf]"
```

```python
from brbank.pdf import BoletoPdf, Carteira, gerar_boleto_pdf

carteira = Carteira(banco="001", agencia_codigo="1607 / 3128557", carteira="17")
pdf = gerar_boleto_pdf([BoletoPdf(titulo, registrado, carteira)])

with open("boleto.pdf", "wb") as arquivo:
    arquivo.write(pdf)
```

`titulo` é o que você emitiu e `registrado` é o que o banco devolveu. O `titulo` precisa do
`beneficiario`, ou passe `beneficiario=` no `BoletoPdf`.

## O que é conferido

O código de barras e a linha digitável são os do banco. A biblioteca confere os dígitos, um contra o
outro e o valor contra o do título. Se algo não bater, levanta `Validacao` e não imprime. Quando o
banco devolve só um dos dois, o outro é derivado dele.

## O que aparece

- Boleto com Pix sai com o QR Code no recibo e na ficha, e o copia e cola em uma linha só, para a
  cópia não levar quebra de linha.
- O logo do banco vai no cabeçalho. Banco sem logo na biblioteca sai com o nome em texto.
- `ConfigBoleto(logo=...)` põe o logo do beneficiário no topo do recibo.
- `abatimento=` e `desconto=` no `BoletoPdf` mostram a dedução e o valor cobrado.

Se o banco entrega o PDF, prefira o dele: `await adapter.obter_pdf(id_banco)`.
