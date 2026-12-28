# brbank

Biblioteca Python assincrona para emitir e acompanhar boletos e cobrancas Pix em
bancos brasileiros por uma interface unica. Nao importa nada do Odoo: o modulo
`l10n_br_payment` e uma das faces possiveis.

Licenca MIT. Python 3.10+ (o 3.10 e o do Odoo 16.0; `brbank._compat` cobre o que so
existe no 3.11) e `cryptography>=38`, para conviver com o pyOpenSSL da imagem do Odoo. **Alfa:** so o
Sicoob (boleto e perfil Pix) foi validado em sandbox de banco (`validado_sandbox = True`); os
demais trazem `False` e o contrato vem da documentacao publica e de fontes de terceiros, com as
duvidas em `docs/<banco>-duvidas.md`.
Estado: primeira fatia (modelo canonico, contrato
de adapter, transporte, autenticacao, orquestrador e os adapters da tabela abaixo).

## Bancos suportados

Todos os adapters passam pela mesma suite de contrato (registrar, consultar, baixar) contra um
servidor falso. "Fonte do contrato" diz de onde veio o comportamento implementado: **Odoo** =
portado de um modulo que ja roda em producao; **oficial** = especificacao publicada pelo banco
(OpenAPI, WSDL ou portal); **publica e terceiros** = documentacao publica, integracoes e SDKs de
terceiros, porque o portal do banco exige login; **sandbox e swagger** = conferido no sandbox real
do banco e no swagger publicado. O detalhe e as duvidas de cada banco estao em
`docs/<banco>-duvidas.md`.

| Banco | Adapter (entry point) | Produto | Capacidades declaradas | Fonte do contrato |
| --- | --- | --- | --- | --- |
| Asaas (gateway) | `asaas` | API v3: boleto, Pix e fatura hospedada, chave de API | hibrido, alteracao, baixa, PDF, webhook, Pix cob e cobv | oficial (OpenAPI) |
| Inter (077) | `inter` | Cobranca v3, boleto hibrido | hibrido, so hibrido, alteracao, baixa, PDF, webhook | Odoo e OpenAPI oficial |
| PinBank | `pinbank` | Boleto, envelope AES-CBC | baixa | Odoo |
| Banco do Brasil (001) | `bb` | Cobranca v2 | alteracao, baixa, protesto no registro | homologacao |
| Banrisul (041) | `banrisul` | Cobranca v1, boleto hibrido | hibrido, alteracao, baixa, PDF | oficial |
| Bradesco (237) | `bradesco` | Cobranca convencional e com QR Code (`hibrido=True`) | alteracao, baixa, hibrido e webhook por config | oficial |
| BTG Pactual (208) | `btg` | Banking Collections, bolepix | hibrido, alteracao, baixa, PDF, webhook, emissao assincrona | oficial |
| C6 Bank (336) | `c6` | Bolepix v2, boleto hibrido | hibrido, alteracao, baixa, PDF, webhook | oficial |
| Caixa (104) | `caixa` | SIGCB, webservice SOAP | hibrido, alteracao, baixa | oficial (WSDL) |
| Itau (341) | `itau` | Cobranca v2 (CASH) e Bolecode | hibrido (com `bolecode`), alteracao, baixa, emissao assincrona | publica e terceiros (especificacao exige login) |
| Safra (422) | `safra` | Cobranca v1 | so registro e consulta | publica e terceiros |
| Safrapay (gateway Safra) | `safrapay` | Gateway v2: boleto ou Pix (QR de 30 min), MerchantToken | alteracao, baixa, PDF, webhook, Pix cob, emissao e instrucao assincronas | oficial (portal de desenvolvedores) |
| Santander (033) | `santander` | Gestao de Boletos v2 (workspace) | hibrido (com chave Pix), alteracao, baixa, PDF, webhook | oficial |
| Sicoob (756) | `sicoob` | Cobranca v3, boleto hibrido | hibrido, alteracao, baixa, PDF | sandbox e swagger |
| Sicredi (748) | `sicredi` | Cobranca v2 | hibrido, alteracao, baixa, webhook, protesto e negativacao no registro | publica e terceiros |
| Unicred (136) | `unicred` | Cobranca, API key + usuario | baixa, PDF, webhook cifrado, emissao assincrona | oficial |

Cada adapter declara tambem, como atributos da classe, `nome_exibicao` (o nome que as telas
mostram, ex.: "Itaú (341)") e `digitos_nosso_numero` (quantos digitos o `gerar_nosso_numero` da
configuracao deve produzir; `None` quando o banco ou o gateway gera o numero). Os perfis Pix tem
`nome_exibicao` tambem. Quem integra le dali, sem tabela propria por banco.

Cada adapter declara em `instrucoes` (atributo da classe, lido sem instanciar) quais
`TipoInstrucao` o `enviar_instrucao` executa; as outras levantam `NaoSuportado` antes de chamar o
banco, e a suite de contrato confere as duas pontas. Quando o produto muda o que o banco aceita, o
metodo de classe `instrucoes_da_config(ajustes)` responde pelas configuracoes publicas da conta,
sem segredo (o Bradesco com `hibrido` nao protesta nem negativa). Hoje: prorrogacao, abatimento e baixa em
Asaas, Banrisul, BB, BTG, Caixa e Sicredi; mais protesto em Itau e BB (com `dias_protesto`),
Santander e Sicoob; Bradesco tambem negativa (protesto e negativacao so sem QR Code); C6 e Inter so
prorrogam e baixam; Safrapay prorroga e baixa o boleto e so baixa o Pix; Unicred so baixa; PinBank, Safra e o Pix nenhuma.

Protesto automatico no registro: `Encargos.protesto_dias` (dias depois do vencimento, minimo 1;
`None` = sem protesto) vai no registro do adapter que declara `Capacidade.PROTESTO_NO_REGISTRO`.
Hoje o BB (`quantidadeDiasProtesto`, validado na homologacao, `docs/bb-duvidas.md`) e o Sicredi
(`diasProtestoAuto`, ate 99 dias). Negativacao automatica no registro, do mesmo jeito:
`Encargos.negativacao_dias` com `Capacidade.NEGATIVACAO_NO_REGISTRO`, hoje so o Sicredi
(`diasNegativacaoAuto`, ate 99 dias). Os dois campos sao excludentes: o modelo recusa o titulo
com ambos. Os outros adapters recusam o titulo com `NaoSuportado` antes de chamar o banco, em
vez de registrar sem o protesto ou a negativacao pedidos; quem integra consulta a capacidade
antes de oferecer o campo. O protesto e a negativacao por instrucao depois do registro continuam
em `enviar_instrucao`.

Pix (BACEN `/cob`, `/cobv`, `/webhook`) por um adapter generico, `pix_bacen`, com um perfil por PSP
(host, escopos, headers e quirks): Inter, Banco do Brasil, Sicoob, Sicredi, Itau, Bradesco,
Santander e Efi. Capacidades: Pix cob e cobv, webhook, baixa.

O Asaas e o primeiro gateway: um adapter de cobranca por API key, sem convenio bancario, que serve
boleto, Pix ou a fatura hospedada (`billing_type` da configuracao). Ele tambem implementa o protocolo
opcional de **recorrencia** (`brbank.recorrencia`, capacidade `RECORRENCIA`): `criar_assinatura`,
`alterar_assinatura`, `suspender`, `reativar`, `encerrar`, `listar_cobrancas` e, para cartao sem dado
de cartao na biblioteca, `criar_checkout` (pagina hospedada, capacidade `CHECKOUT`). O gateway gera a
cobranca de cada ciclo e avisa pelo webhook de cobranca (`EventoCanonico.id_recorrencia`); os eventos
de assinatura e de checkout chegam por `parse_webhook_recorrencia`. Fora desta lista por enquanto:
BNB, os demais gateways (Mercado Pago, PagBank e Stone, sob demanda) e
a variante ECOMM do Sicredi. Banco novo = um adapter com `BankAdapter`
e um entry point em `brbank.adapters`.

## Detalhe da liquidacao

`TituloRegistrado` e `EventoCanonico` trazem, desde a 0.0.14, o detalhe para conciliar sem
adivinhar: `canal_liquidacao` (`CanalLiquidacao`: `PIX`, `CODIGO_BARRAS`, `CARTORIO`,
`DEBITO_CONTA`, `FORA_DO_BANCO`, `OUTRO`), `data_credito`, `valor_tarifa`, `valor_juros_multa`, `valor_desconto`,
`valor_abatimento` e `motivo_baixa` (`MotivoBaixa`: `SOLICITACAO`, `DECURSO_PRAZO`, `PROTESTO`,
`DUPLICIDADE`, `JUDICIAL`, `OUTRO`). Todos sao opcionais e `None` quer dizer "o banco nao
informou", nunca zero. O adapter so preenche o que a resposta do banco traz, com fonte oficial;
nada e calculado (a tarifa nunca e `valor - valor_pago`, o creditado nunca vira tarifa).
`FORA_DO_BANCO` quer dizer que o beneficiario marcou o titulo como recebido (hoje, so o Inter): o
titulo esta quitado, mas nenhum valor entrou na conta. Os campos
de liquidacao so vem com o titulo `LIQUIDADO` e o motivo so com ele `BAIXADO`. Codigo do banco
fora da tabela vira `OUTRO`; campo ausente fica `None`. `valor_juros_multa` soma juros e multa so
quando o banco os separa em dois campos oficiais.

C = consulta (`consultar_titulo`), W = webhook (`parse_webhook`), - = o banco nao informa ou a
fonte oficial nao basta.

| Banco | Canal | Credito | Tarifa | Juros e multa | Desconto | Abatimento | Motivo da baixa | Fonte |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Banco do Brasil | C | C | - | C | C | C | C | OpenAPI Cobrancas 3.2.2 (`codigoTipoLiquidacao`, `dataCreditoLiquidacao`, `valorJuroMoraRecebido` + `valorMultaRecebido`, `valorDescontoUtilizado`, `valorAbatimentoTotal`, `codigoTipoBaixaTitulo`) |
| Bradesco | C (so 62 cartorio e 51 Pix no hibrido) | - | - | - | - | - | C | Tabela 1 de status dos manuais 1.6.4 e com QR Code 1.0.5 (`codStatus`) |
| Santander | C, W | C, W | - | W | C | C | - | OpenAPI 1.0.0 (`settlementData`) e guia oficial (status Liquidado = linha digitavel; webhook `paymentType`, `creditDate`, `interestValue` + `fine`) |
| Inter | C, W | - | - | - | - | - | C | OpenAPI da Cobranca v3 no portal (`origemRecebimento` na consulta e no callback, `motivoCancelamento` na consulta) |
| Banrisul | - | C | C | C | C | C | - | OpenAPI da API Cobranca 1.6.1 (`titulo.operacoes`) |
| Sicoob | - | - | - | - | - | C | - | Swagger v3 3.0.8.0 (`valorAbatimento`) |
| Sicredi | - | C (previsto) | - | C | C | C | - | OpenAPI publico da Cobranca 3.9.1 (`dadosLiquidacao`, `dataPrevisaoPagamento`) |
| C6 | C, W | C | - | - | - | - | - | bankslip-v2-api 1.2.0 e webhook-api (`payment_type`/`payment_method`, `credit_date`) |
| Unicred | W | W | W | W | W | W | C, W | Paginas do portal (`docs/unicred-duvidas.md`): webhook `pagamento`, `credito`, `tarifa`, `codigoSituacao`; consulta `motivo` |
| Pix BACEN | C, W | - | - | C, W | C, W | C, W | C | `openapi.yaml` da API Pix do BACEN (`pix[].componentesValor`, status `REMOVIDA_*`) |
| Asaas | - | C, W | - | C, W | - | - | - | OpenAPI v3 (`creditDate`, `interestValue`) |
| Safrapay | C, W | - | - | - | - | - | C (Pix expirado) | Portal de desenvolvedores (`paymentType` 4 boleto sem QR e 8 Pix; `Expired` do Pix) |

Sem detalhe: Itau (a especificacao exige login; so ha fonte de terceiros), Caixa (os textos de
situacao vem do ACBr e `CANAL_PAGAMENTO` e texto livre sem dominio no XSD), BTG (sem tabela de
`paymentMethod` e `settledAt` e data de liquidacao, nao de credito), Safra (sem fonte oficial) e
PinBank (a doc oficial publica nao diz se juros e multa sao os pagos, e o webhook ainda nao e
tratado). Ficaram de fora tambem: a tarifa do Santander (`settlementDutyValue` sem descricao) e o
desconto e o abatimento do webhook dele (guia e OpenAPI trocam os nomes), o canal do Sicredi (vem
na `situacao` detalhada, que a tabela de status ainda nao traduz), o canal do Banrisul e o motivo da
baixa onde o banco nao da o texto (Santander) ou nao descreve o codigo (Inter `EXPIRADO`, BB 90
"baixa automatica", que vira `OUTRO`). Nada disso foi validado contra banco real.

## Pagamento e extrato

`brbank.pagamento` define o contrato opcional `AdapterPagamento` (capacidades
`CapacidadePagamento`): pagamento so em lote (`LotePagamento` de um tipo: boleto, guia, Pix ou
transferencia), aceite e estado por linha, `reservar_numero_lote` antes do envio (o chamador
grava o numero e resolve um timeout consultando, nunca reenviando), `liberar_lote`,
`consultar_lote`, `consultar_pagamento` e `cancelar_pagamentos`. Os adapters de pagamento ficam
no entry point `brbank.adapters_pagamento` (`listar_adapters_pagamento`,
`obter_classe_pagamento`): o Odoo descobre o que cada banco suporta pelas
`capacidades_pagamento` da classe, sem instanciar.

**Pix copia e cola** (`TipoPagamento.PIX_QRCODE`, capacidade `PIX_QRCODE`): o `Pagamento` leva o
BR Code inteiro em `brcode` (conferido por `ler_brcode`; o valor tem de bater com o do QR
estatico que tem valor) e `pagar_com_juros_multa` para QR de cobranca com vencimento. O banco do
pagador le e valida o QR (e o JWS do dinamico); a biblioteca so manda o texto.

**Lote local** (capacidade `LOTE_LOCAL`): banco que paga um por vez tambem implementa
`pagar_lote`, mas envia linha a linha; o numero do lote e local, `consultar_lote` nao existe e cada
linha se acompanha por `consultar_pagamento` ou webhook. Linha sem resposta no envio de um
pagamento que executa na hora volta `INDETERMINADO` (pode ter sido pago: conferir antes de
reenviar) e as seguintes nao saem (`RECUSADO`, motivo `NAO_ENVIADO`). As chamadas que movem
dinheiro sem chave de idempotencia no banco saem sem retry automatico.

**Aprovacao no canal do banco** (0.0.14): `StatusPagamento.AGUARDANDO_APROVACAO` e o pagamento
aceito que espera alguem da empresa aprovar no internet banking, fora da API (nao e final, nada foi
pago); `StatusPagamento.EXPIRADO` e o que nao foi aprovado no prazo e nao sera pago (final, como
`CANCELADO`, e entra como final em `status_lote_local`). Hoje so o Inter os devolve: `APROVACAO`,
`AGUARDANDO_APROVACAO` e `APROVACAO_EXPIRADA` do OpenAPI do Banking, que ate a 0.0.13 viravam
`ACEITO` e `CANCELADO`. Quem consome a biblioteca e trata estado desconhecido de forma conservadora
continua seguro: o pagamento do Inter que antes vinha `ACEITO` ou `CANCELADO` passa a ficar
pendente de decisao ate o consumidor conhecer os estados novos.

| Banco | Adapter (`brbank.adapters_pagamento`) | Tipos | Lote | Validacao |
| --- | --- | --- | --- | --- |
| Banco do Brasil | `bb` (`bb_pagamento`, Pagamentos em Lote v1) | boleto, guia, Pix (chave e conta), transferencia | do banco, com liberacao | homologacao (2026-10-28) |
| Sicoob | `sicoob` (`sicoob_pagamento`, Pagamentos Pix v2) | Pix copia e cola, Pix por chave e por conta | local | sandbox parcial: o QR nao executa no sandbox (`docs/sicoob-pagamento-duvidas.md`) |
| Inter | `inter` (`inter_pagamento`, Banking v2) | Pix copia e cola, Pix por chave e por conta, boleto, guia | local | so servidor falso (`docs/inter-pagamento-duvidas.md`) |
| Santander | `santander` (`santander_pagamento`, Payment Hub 1.1.7) | boleto, guia, Pix copia e cola, Pix por chave e por conta, transferencia | local, com autorizacao por `autorizar_lote` | so servidor falso, contrato oficial (`docs/santander-pagamento-duvidas.md`) |
| Itau | `itau` (`itau_pagamento`, SISPAG v1) | Pix copia e cola, Pix por chave e por conta | local | so servidor falso, contrato de terceiros: a especificacao exige login (`docs/itau-pagamento-duvidas.md`) |
| Bradesco | `bradesco` (`bradesco_pagamento`, APIs do portal Developers) | Pix por chave e por conta, boleto, guia, transferencia | local, paga na hora, sem liberacao | so servidor falso, contrato oficial (`docs/bradesco-pagamento-duvidas.md`) |
| Sicredi | `sicredi` (`sicredi_pagamento`, API Multipag) | Pix por chave e por conta, boleto, guia (tributo e concessionaria) | local, aprovacao no canal digital do banco | so servidor falso, contrato oficial (`docs/sicredi-pagamento-duvidas.md`) |

O BB nao tem pagamento por QR na API de lote (so chave e conta).

`brbank.extrato` define `AdapterExtrato`: `listar_lancamentos(conta, desde, ate, cursor)`
paginado, lancamentos (`LancamentoExtrato`, valor positivo com sinal C/D) separados das linhas
de saldo. No Odoo o consumidor e um provider do `account_statement_import_online` da OCA.
Os adapters ficam no entry point `brbank.adapters_extrato` (`listar_adapters_extrato`,
`obter_classe_extrato`): o chamador le `capacidades_extrato` sem instanciar. Nenhum extrato
foi validado em sandbox (`validado_sandbox = False`).

| Banco | Adapter (`brbank.adapters_extrato`) | Saldo | Lancamentos | Fonte |
| --- | --- | --- | --- | --- |
| Banco do Brasil | `bb` (`bb_extrato`, Extratos v2) | sim (historico 0 e 999 no proprio extrato) | sim, pagina de ate 120, periodo de 31 dias | OpenAPI oficial; sem certificado de homologacao (`docs/bb-homologacao.md`) |
| Inter | `inter` (`inter_extrato`, Banking v2) | sim (`GET /banking/v2/saldo`, campo `disponivel`) | sim (`GET /banking/v2/extrato/completo`, 90 dias, pagina desde 0) | OpenAPI oficial (`docs/inter-extrato-duvidas.md`) |
| Itau | `itau` (`itau_extrato`, Account Statement v1) | sim (`balances` do extrato: disponivel vira FINAL) | sim (`GET /account-statement/v1/statements/{agencia+conta+dac}`) | publica e terceiros: a spec do portal exige login (`docs/itau-extrato-duvidas.md`) |
| Sicoob | `sicoob` (`sicoob_extrato`, Conta Corrente v4) | sim (`saldoAnterior` e `saldoAtual` no extrato) | sim, um mes por chamada, ultimos 3 meses | portal Conta Corrente; swagger exige login (`docs/sicoob-extrato-duvidas.md`) |

O `GET /saldo` do Sicoob (posicao de agora, sem periodo) nao entra na pagina do extrato:
num periodo passado ele nao e o saldo daquele mes. Poupanca do Sicoob e outra API e fica
de fora. O Itau tambem tem `GET /balances` (posicao rapida, sem periodo); a pagina usa os
`balances` que ja vem com os lancamentos.

## Boleto, guia e Pix copia e cola

`brbank.instrumento` tem funcoes puras, sem rede, para o instrumento de um pagamento:
`normalizar_linha_digitavel` e `normalizar_codigo_barras` conferem os DVs do boleto (47 digitos) e
da guia de arrecadacao (48 digitos, modulo 10 ou 11 pelo identificador de valor),
`codigo_barras_da_linha` e `linha_digitavel_do_codigo` convertem um no outro, `tipo_codigo` diz se
e boleto ou guia, e `ler_brcode` le o Pix copia e cola (confere o CRC16 e devolve chave, URL do QR
dinamico, valor, nome e cidade do recebedor e txid), e `vencimento_do_boleto` tira o vencimento
do fator do codigo de barras (com o reinicio do fator em 22/02/2025). Codigo que nao confere
levanta `ValueError`; nada e inventado.

## Boleto em PDF

Para os bancos cuja API nao entrega o PDF do boleto (Banco do Brasil e Bradesco, por exemplo),
`brbank.pdf` gera o recibo do pagador e a ficha de compensacao no leiaute Febraban, um boleto por
pagina A4. Requer o extra `pdf` (`pip install "brbank[pdf]"`: fpdf2 e qrcode, os mesmos que o
brazilfiscalreport ja traz para a localizacao brasileira do Odoo).

```python
from brbank.pdf import BoletoPdf, Carteira, gerar_boleto_pdf

carteira = Carteira(banco="001", agencia_codigo="1607 / 3128557", carteira="17")
pdf = gerar_boleto_pdf([BoletoPdf(titulo, registrado, carteira)])  # bytes
```

Os dados vem do `Titulo` e do `TituloRegistrado` que o banco devolveu: nada e calculado por banco.
O codigo de barras e a linha digitavel sao conferidos entre si e com o valor do titulo (divergencia
levanta `Validacao`); se o banco devolveu so um dos dois, o outro e derivado. No boleto hibrido
(`pix_copia_cola` preenchido), o recibo traz o QR do Pix e o texto do copia e cola, e a ficha traz
o QR ao lado das instrucoes. O banco aparece pelo codigo e pelo nome, sem logomarca;
`ConfigBoleto(logo=...)` poe o logo do beneficiario no recibo.

## DDA (boletos a pagar)

O lado de pagar: `brbank.dda` define o contrato opcional `AdapterDda` (capacidades `CapacidadeDda`:
ativacao, consulta, resumo, alteracao, webhook), no mesmo padrao da recorrencia. O `BtgAdapter` o
implementa: `ativar_dda`, `desativar_dda`, `listar_debitos(cnpj, desde, cursor)` (paginado),
`resumo_debitos`, `alterar_debito(cnpj, id, oculto=...)` e `parse_webhook_dda` (eventos
`authorized-direct-debits.*`; `parse_webhook` da cobranca passou a ignorar familias desconhecidas).
Cada boleto vira um `DebitoDda` (identidade: CNPJ do pagador mais linha digitavel normalizada).
Rotas, suposicoes e duvidas: `docs/btg-dda-duvidas.md`.

O DDA em classe propria fica no entry point `brbank.adapters_dda` (`listar_adapters_dda`,
`obter_classe_dda`). Hoje so o Sicredi (`sicredi`, `sicredi_dda`, API Multipag): so consulta, so boletos
em aberto (`so_abertos`), em blocos de 30 dias (`docs/sicredi-dda-duvidas.md`).

Para quem renova token em varios processos (Odoo com varios workers), `BtgConfig` aceita um
`armazem` (`brbank.auth.ArmazemToken`: `ler`, `gravar` e uma `trava` entre processos) e
`ler_refresh_token` (le o refresh token vigente dentro da trava, porque o BTG pode rotacionar). O
consentimento OAuth tem `url_autorizacao(...)` e `trocar_codigo(...)` (Authorization Code com PKCE
S256; `gerar_pkce()` gera o par).

O simulador da API do BTG, para testes e e2e (so stdlib):
`python -m brbank.simulador --porta 8899 --semente demo`. Ver `docs/simulador.md`.

**Validacao em sandbox.** Um adapter (ou perfil Pix) so passa a `validado_sandbox = True` depois
de rodar o ciclo contra o ambiente real do banco. Hoje: `sicoob` e o perfil Pix `sicoob`
(2026-10-20), o `bb`, o perfil Pix `bb` e o `bb_pagamento` (2026-10-28, homologacao do BB com
credencial de aplicacao "Em teste", em `tests/integracao/test_bb_homologacao.py`). Os outros seguem `False`: Inter e PinBank herdam a logica de modulos Odoo em
producao, mas o adapter da biblioteca ainda nao rodou contra o banco. O `sicoob_pagamento`
rodou contra o sandbox em 2026-10-29 (Pix por chave, por conta, consulta e webhook), mas segue
`False` porque a rota do QR no sandbox devolve sempre o exemplo de erro.

Os testes contra sandbox ficam em `tests/integracao/`, marcados `sandbox`, fora da execucao padrao
e pulados sem credencial. A credencial vem so de variavel de ambiente, nunca do repo:

```bash
BRBANK_SICOOB_SANDBOX_CLIENT_ID=... BRBANK_SICOOB_SANDBOX_TOKEN=... \
    uv run pytest -m sandbox tests/integracao
```

O Sicoob publica credencial de teste para todos (Client ID e token fixos na pagina Sandbox do
portal, para boleto e Pix). O BB exige uma aplicacao "Em teste" no portal: o teste le o arquivo
de credencial que o portal baixa (`BRBANK_BB_HM_CREDENCIAIS`, ver `docs/bb-homologacao.md`),
que nunca entra no repo. Banrisul, BTG, C6, Inter, Itau, Santander, Sicredi e Efi exigem
cadastro de aplicacao ou conta (o sandbox responde 401/403 sem credencial) e ficam para quando
houver credencial. O sandbox do Sicoob valida a requisicao contra o swagger, mas responde
exemplos fixos (boleto) ou aleatorios (Pix): prova rota, corpo, cabecalhos e codigos HTTP, nao a
transicao de estado nem o OAuth/mTLS de producao. Detalhe em `docs/sicoob-duvidas.md` e
`docs/pix-duvidas.md`.

## Uso

```python
from brbank import Orquestrador
from brbank.adapters.inter import InterAdapter, InterConfig

config = InterConfig(
    conta="matriz",
    client_id="...",
    client_secret="...",
    conta_corrente="123456",
    ambiente="sandbox",
    certificado_pem=cert_bytes,
    chave_pem=chave_bytes,  # vindos do cofre
)
adapter = InterAdapter(config)
orquestrador = Orquestrador(adapter, concorrencia=10)

registrado = await orquestrador.emitir(titulo)  # idempotente por chave
resultados = await orquestrador.emitir_em_varios(lote)  # falha isolada por titulo
```

Um banco novo e um pacote que registra o adapter no entry point `brbank.adapters`:

```toml
[project.entry-points."brbank.adapters"]
inter = "brbank.adapters.inter:InterAdapter"
pinbank = "brbank.adapters.pinbank:PinbankAdapter"
sicoob = "brbank.adapters.sicoob:SicoobAdapter"

sicredi = "brbank.adapters.sicredi:SicrediAdapter"

pix_bacen = "brbank.adapters.pix_bacen:PixBacenAdapter"
```

O `PinbankAdapter` usa OAuth2 `password` e payload cifrado AES-CBC (`EnvelopeAesCbc`),
registra, consulta e baixa por `NossoNumero`, e nao tem webhook nem PDF. Contrato em
aberto: `docs/pinbank-duvidas.md`.

O `SicoobAdapter` (Cobranca Bancaria v3, boleto hibrido) usa OAuth2 `client_credentials`
sem `client_secret` (a identidade e o mTLS), header `client_id`, id do titulo = nosso
numero, registra, consulta, baixa, envia instrucao (prorrogacao, abatimento, protesto) e
baixa o PDF da segunda via. Sem webhook. A especie do documento e a sigla (`"DM"`, `"DS"`...),
nao numero. **`validado_sandbox = True`** (2026-10-20, sandbox publico do Sicoob); OAuth/mTLS
e escopos de producao seguem sem prova. Duvidas: `docs/sicoob-duvidas.md`.

O `BancoDoBrasilAdapter` (`bb`, API Cobranca v2, convenio de 6 ou 7 digitos) usa OAuth2
`client_credentials` e a chave `gw-dev-app-key` em query param; registra, consulta, baixa,
prorroga e abate, sem webhook nem PDF. Nasce com `validado_sandbox = False`: ver
`docs/bb-duvidas.md`.

O `BradescoAdapter` (`bradesco`, APIs de cobranca do portal Bradesco Developers) usa OAuth2
`client_credentials` sobre mTLS (o fluxo legado com JWT nao e coberto); registra, consulta,
baixa, prorroga e abate, com protesto e negativacao no convencional, boleto com QR Code por
`hibrido=True` e webhook por `webhook=True`, que so dispara reconsulta. A API nao tem PDF. Segue
com `validado_sandbox = False`: ver `docs/bradesco-duvidas.md`.

O `SicrediAdapter` (API de Cobranca v2, OAuth2 `password`) registra, consulta, baixa e
altera (prorrogacao e abatimento); webhook sem assinatura exige reconsulta. Nasce com
`validado_sandbox = False`; contrato em aberto: `docs/sicredi-duvidas.md`.

O `PixBacenAdapter` fala a API Pix do BACEN (`/cob`, `/cobv`, `/webhook`, devolucao) e
muda de banco por `PerfilPsp`: `inter`, `bb`, `sicoob`, `sicredi`, `itau`, `bradesco`,
`santander` e `efi` (BNB sem perfil). So o perfil `sicoob` tem `validado_sandbox = True`; os
demais esperam o sandbox. O `txid` vem da chave de idempotencia (e e sempre o `id_banco`, mesmo
que o PSP devolva outro), o copia-e-cola e o `txid` chegam em
`TituloRegistrado`, e `CONCLUIDA` sem Pix na consulta nao liquida. Duvidas e quirks:
`docs/pix-duvidas.md`.

```python
config = PixBacenConfig(
    perfil="sicoob",
    conta="matriz",
    chave_pix="...",
    client_id="...",
    ambiente="producao",
    certificado_pem=cert,
    chave_pem=chave,
)
adapter = PixBacenAdapter(config)
```

`brbank.criar_adapter("inter", config)` resolve pelo nome e
`adapter.suporta(Capacidade.PDF)` consulta as capacidades em runtime.

## Regras

- Valores em `Decimal` (float e recusado). Percentuais em unidade de percentual.
- Nome, documento e endereco ficam fora do `repr`; log, erro e resposta bruta
  passam por `brbank.mascara.mascarar`.
- Retry so para 429, 5xx e erro de transporte. Status desconhecido no banco
  levanta erro, nunca vira "pago".
- Pedido de token recusado com 4xx: se o corpo traz um erro OAuth2 definitivo
  (`invalid_client`, `unauthorized_client`, `invalid_grant`, `invalid_scope`,
  `unsupported_grant_type`, RFC 6749 secao 5.2), levanta `CredenciaisRecusadas`
  (subclasse de `Validacao`, sem retry: alguem precisa corrigir a credencial).
  Qualquer outro 4xx (sem corpo, erro desconhecido, `invalid_request`, 403, 404...)
  pode ser passageiro: o pedido e repetido ate 3 vezes (esperas de 0,5 s e 1 s, pelo
  `dormir` do adapter) e, se continuar, vira `Indisponivel` (retryable). A mensagem
  traz o status HTTP e o `error`/`error_description`; a resposta bruta sai sem
  token, segredo nem credencial `Basic`/`Bearer` ecoada.
- Webhook gera `EventoCanonico` e nao confirma nada: reconsulte antes de liquidar.
