# Sicredi API Multipag (DDA): duvidas

`SicrediDdaAdapter` (`brbank.adapters.sicredi_dda`, entry point `sicredi` em `brbank.adapters_dda`):
consulta dos boletos em aberto contra o CNPJ da conta. `validado_sandbox = False`: so servidor falso.

## Fontes

Portal `developers.sicredi.com.br`, lidas em 28/12/2026: `public/docs/dda.md` e
`public/reference/consultarboletosporpagadoreletronico.md`. A pagina avisa que a consulta esta em fase
de piloto e pode mudar.

## Infraestrutura

| Item | Valor |
| --- | --- |
| Base | `https://mtls-api-parceiro.sicredi.com.br/multipag` (sandbox `.../sb/multipag-sandbox`, que nao e o do pagamento) |
| Rota | `GET /v1/dda/boletos` |
| Token e mTLS | os mesmos do pagamento (`docs/sicredi-pagamento-duvidas.md`) |
| Escopo | `multipag.dda.consultar` |
| Associado | cabecalhos `x-conta`, `x-cooperativa` e `x-documento` |
| Adesao | a conta precisa estar cadastrada como Pagador Eletronico, pelo Internet Banking ou app |

## Decisoes

| Regra do banco | O que o adapter faz |
| --- | --- |
| So boletos em aberto | `so_abertos = True`: quem sai da lista foi pago ou cancelado, sem como saber |
| Filtro por vencimento, ate 30 dias por consulta | le em blocos, de `dias_vencidos` (60) a `dias_a_frente` (180) |
| Ate 100 itens por pagina, com o total da lista | cada pagina repete o ultimo item da anterior; se ele nao voltar, se o total mudar ou se faltar item prometido, marca `instavel` |
| Sandbox pede `dataInicio` igual a data do dia | no sandbox o periodo comeca hoje, mesmo com `desde` |
| `titulos` na referencia, `boletos` no guia | aceita os dois |
| `numeroDocumento` com 19 digitos nos exemplos | acima de 15 caracteres nao vira `numero_documento` |
| Juros, multa e desconto como regra | ficam so em `resposta_bruta` |
| Beneficiario final diferente do beneficiario | vai em `sacador_documento` e `sacador_nome` |
| Sem rota de ativacao e sem webhook | capacidade so de `CONSULTA` |

Boleto sem linha digitavel valida, sem valor, sem beneficiario ou com codigo de barras que nao
corresponde a linha e pulado e contado em `PaginaDebitos.ignorados`.

O exemplo de resposta do sandbox no guia traz uma linha digitavel que nao confere os digitos: um boleto
assim sera contado como ilegivel no primeiro teste.

## Duvidas para o sandbox e o Sicredi

1. A lista vem em `titulos` ou em `boletos`?
2. `x-conta`: com ou sem o digito (`conta_com_digito`)?
3. O que e o `numeroDocumento`: o numero do titulo ou um codigo do banco?
4. O boleto pago sai da lista na hora ou no dia seguinte?
5. A conta sem cadastro de Pagador Eletronico responde erro ou lista vazia?
6. Boleto agendado para pagamento continua na lista?
7. Limite de TPS da consulta (padrao do adapter: 2 por segundo).
