# Sicredi API Multipag (pagamentos): duvidas

`SicrediPagamentoAdapter` (`brbank.adapters.sicredi_pagamento`, entry point `sicredi` em
`brbank.adapters_pagamento`): boleto, tributo e concessionaria com codigo de barras, Pix por chave e
por dados bancarios. `validado_sandbox = False`: so servidor falso. O sandbox exige o certificado do
associado (o mesmo de producao) e usa dados pre-montados.

## Fontes

Portal `developers.sicredi.com.br`, versoes `.md` listadas em `https://developers.sicredi.com.br/llms.txt`,
lidas em 01/12/2026: `public/docs/getting-started-multipag`, as paginas de aprovacao digital,
situacao de pagamento, codigos de erro e glossario (os nomes dessas paginas levam acento na URL),
`guia-de-pagamento-de-boletos`, `guia-de-pagamentos-de-tributos`, `guia-de-pagamentos-pix`,
`webhook`, `comprovantes`, `dda` e as referencias `public/reference/<rota>.md` de cada rota abaixo. As paginas com a URL versionada
(`v1.0_update_version_doc_multipag_example/...`) respondem 404.

## Infraestrutura

| Item | Valor |
| --- | --- |
| Base | `https://mtls-api-parceiro.sicredi.com.br/multipag` (sandbox `.../sb/multipag-pagamento-sandbox`) |
| Token | `POST .../thirdparty/auth/token` (sandbox `.../sb/thirdparty/auth/token`), form com `grant_type=client_credentials`, `client_id`, `client_secret`, `scope`; Bearer de 60 min |
| mTLS | em toda chamada; "o mesmo certificado e usado em Sandbox e em producao" |
| Escopos | `multipag.boleto.pagar`, `.boleto.consultar`, `.tributos.pagar`, `.tributos.consultar`, `.pix.pagar`, `.pix.consultar` (e `multipag.dda.consultar`) |
| Associado | `conta`, `cooperativa` (4 digitos) e `documento` (CPF ou CNPJ) no corpo de toda criacao e cancelamento; `x-conta`, `x-cooperativa` e `x-documento` nas consultas e comprovantes |

## Rotas usadas

| Tipo | Criar | Consultar | Cancelar | Comprovante |
| --- | --- | --- | --- | --- |
| Boleto | `POST /v1/pagamentos/boletos` | `GET .../boletos/{idTransacao}` | `PATCH .../boletos/cancelamentos` | `GET .../{idTransacao}/comprovantes` |
| Tributo e concessionaria | `POST /v1/pagamentos/tributos/barras` | `GET .../barras/{idTransacao}` | `PATCH .../barras/cancelamentos` | idem |
| Pix | `POST /v1/pagamentos/pix/chave` ou `/pix/dados-bancarios` | `GET .../pix/{idTransacao}` | `PATCH .../pix/cancelamentos` | idem |

Comprovante em PDF so para status SUCESSO. Cancelamento responde 200 com corpo vazio, ou 422 "Pagamento
nao pode ser cancelado".

## Escolhas do adapter

- **Um por vez** (`LOTE_LOCAL`): nao ha rota de lote; `consultar_lote` levanta `NaoSuportado`.
- **`idTransacao`** gerado pelo adapter: UUID5 (32 hexadecimais) da conta e da chave de idempotencia da
  linha, o mesmo a cada envio da mesma linha. Por ser nosso, um envio sem resposta ainda pode ser
  consultado (`INDETERMINADO` com `id_banco`).
- **`id_banco` com o tipo**: `boleto:<id>`, `tributo:<id>`, `pix:<id>`. O cancelamento do contrato de
  pagamentos so recebe os ids, e cada tipo tem a sua rota.
- **Status**: RECEBIDO -> `EM_PROCESSAMENTO` (a pagina de situacao diz "pagamento recebido para
  processamento imediato"), AGENDADO -> `AGENDADO`, SUCESSO -> `PAGO`, CANCELADO -> `CANCELADO`,
  ERRO -> `REJEITADO`. Os status de aprovacao, se vierem no `status`: AGUARDANDO_APROVACAO ->
  `AGUARDANDO_APROVACAO`, APROVADO -> `EM_PROCESSAMENTO`, NAO_APROVADO -> `CANCELADO`, EXPIRADO ->
  `EXPIRADO`. Status desconhecido na criacao vira `INDETERMINADO`; na consulta, erro de validacao.
- **Sem retry automatico** nas criacoes: nao ha chave de idempotencia documentada.
- **Pix por chave** exige `documentoBeneficiario`: o adapter recusa a linha sem `DestinoPix.documento`.
  A chave segue o formato do contrato (telefone `+55DDDnumero`, e-mail em minusculas, aleatoria com
  tracos, CPF ou CNPJ so numeros).
- **Pix por dados bancarios** exige ISPB, nome e documento; agencia de ate 4 digitos; conta com o
  digito; `tipoContaBeneficiario` CORRENTE ou POUPANCA.
- **Boleto**: `cpfCnpjBeneficiario` vai quando a linha tem o documento (o banco confere com o
  beneficiario do boleto, nao com o beneficiario final).
- **Conta do associado**: o exemplo manda `conta` "000001" sem dizer se leva o digito; padrao sem o
  digito, `conta_com_digito=True` troca.
- **Erro**: o corpo nao tem formato documentado; o motivo da linha recusada leva o texto da resposta,
  ja mascarado, depois da mensagem.

## O que nao existe na documentacao publica

| Item | Consequencia |
| --- | --- |
| TED e transferencia entre contas Sicredi | sem `TRANSFERENCIA`: o Pix por dados bancarios faz o papel |
| Pix copia e cola | sem `PIX_QRCODE` |
| Lote | `LOTE_LOCAL` |
| Chave de idempotencia; o que acontece com `idTransacao` repetido | sem retry; perguntar ao Sicredi |
| Campo do status de aprovacao nas respostas | aceito no `status` se vier; perguntar ao Sicredi |
| Formato do corpo de erro | texto da resposta no motivo |
| Alcada e assinatura conjunta na aprovacao | o banco exige aprovacao no canal digital; regras de alcada nao documentadas |
| Limite de TPS da Multipag | 2 por segundo por padrao (`requisicoes_por_segundo`) |
| Lista de eventos e retentativas do webhook (so producao) | webhook nao implementado (`WEBHOOK` nao declarada) |

## Aprovacao no canal digital

"os pagamentos iniciados por API exigem aprovacao em um canal digital (aplicativo ou Internet Banking)
para garantir que a transacao seja segura e autentica"; "A solicitacao e aceita de forma imediata
(resposta sincrona), mas a efetivacao so ocorre apos a aprovacao no canal digital." Sem acao ate a
data de pagamento, o pagamento expira. A pagina inicial diz "Quando habilitada pela cooperativa": a
aprovacao pode depender da cooperativa. Nao ha rota de aprovacao: `LIBERACAO` nao e declarada, e quem
consome a biblioteca deve tratar o pagamento como efetivado pelo banco (pedir o segundo fator no envio).

## Adesao (pre-requisito comercial)

Manifestacao de interesse a cooperativa, analise e negociacao; termo de adesao assinado pelo Usuario
Master do associado no Internet Banking ou App; ID de Adesao por e-mail; cadastro no portal do
desenvolvedor com o e-mail do associado; chamado de acesso a API com CNPJ e ID de Adesao; credenciais
de producao so depois dos testes no sandbox, so para o e-mail do associado. A pagina avisa que a
solucao "ainda nao possui cobertura pelo Fundo Garantidor" e tem "limites diarios e por transacao".

## Duvidas para o sandbox e o Sicredi

1. `conta` do associado: com ou sem o digito?
2. Em que campo chega o status de aprovacao (AGUARDANDO_APROVACAO, NAO_APROVADO, EXPIRADO)?
3. `idTransacao` repetido: o banco recusa (e com qual codigo) ou cria outro pagamento?
4. O `endToEnd` do Pix ja vem na criacao ou so na consulta?
5. Formato do corpo de erro (400 e 422) e codigos de negocio.
6. Limite de TPS e limites diarios e por transacao da Multipag.
7. A aprovacao no canal digital e obrigatoria para toda cooperativa ou depende de habilitacao?
