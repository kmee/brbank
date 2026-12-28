# Changelog

O que muda em cada versão do `brbank`, da mais nova para a mais antiga. O formato segue o
[Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/). A biblioteca está em fase alfa:
uma versão `0.0.x` pode mudar comportamento, e a mudança vem descrita aqui.

## [Não lançado]

### Adicionado
- DDA do Sicredi (`SicrediDdaAdapter`, API Multipag): lista os boletos em aberto contra o CNPJ, de 60
  dias vencidos a 180 dias à frente. Só servidor falso até agora (`docs/sicredi-dda-duvidas.md`).
- Entry point `brbank.adapters_dda`, com `listar_adapters_dda`, `obter_classe_dda` e
  `criar_adapter_dda`. O DDA do BTG continua no adapter de cobrança.
- `AdapterDda.so_abertos` (o banco não lista pagos nem cancelados), `AdapterDda.periodo_dda`
  (vencimentos que a consulta cobre), `PaginaDebitos.ignorados` (boletos ilegíveis) e
  `PaginaDebitos.instavel` (a lista mudou entre as páginas).

## [0.0.29] - 2026-12-27

### Adicionado
- `LancamentoExtrato`: `identificador` (endToEnd do Pix ou código de barras), `momento` (data e
  hora) e `contrapartida_nome`. Com eles o ERP liga o lançamento ao pagamento e monta o recibo.
  Hoje só no Inter; nos outros bancos ficam vazios.

### Corrigido
- Extrato do Inter: `contrapartida_banco` traz o nome do banco da outra parte. Antes trazia o
  código de afiliado, que não é o banco.

## [0.0.28] - 2026-12-27

### Adicionado
- `AdapterExtrato.consultar_posicao`: o saldo de agora, com o total bloqueado, o bloqueio judicial e
  o limite. Hoje só no Inter; os outros bancos levantam `NaoSuportado`.
- `AdapterExtrato.dividir_periodo`: o período em partes que o banco aceita numa consulta (90 dias
  no Inter, um mês do calendário nos outros) (#52).

### Alterado
- Extrato do Inter: `requisicoes_por_segundo` já vem no limite do banco, 10 consultas por minuto.
  Uma leitura (lançamentos e os dois saldos) leva uns 12 segundos (#52).

### Corrigido
- Extrato do Inter: a leitura de um período sem movimento não terminava. O banco responde zero
  páginas com `ultimaPagina` falso, e o cursor pedia a página seguinte para sempre (#52).
- Extrato de BB, Inter, Itaú e Sicoob: `id_lancamento` usa o valor lido, com dois decimais. Antes
  usava o texto do banco, e o Inter escreve `10.0` e `10.00` na mesma resposta: se a escrita
  mudasse, a mesma linha entraria duas vezes na importação. **Os ids mudam** em relação às
  versões anteriores (#52).

### Conferido no banco real
- Extrato, saldo e posição da conta do Inter.

## [0.0.27] - 2026-12-26

### Adicionado
- `CanalLiquidacao.FORA_DO_BANCO`: o título foi marcado como recebido pelo beneficiário, sem
  dinheiro no banco. Hoje só o Inter informa ("Marcar como recebido" no site) (#50).

### Alterado
- Inter: a cobrança `MARCADO_RECEBIDO` continua `LIQUIDADO`, agora com
  `canal_liquidacao = FORA_DO_BANCO`. Antes vinha igual a um boleto pago (#50).

### Conferido no banco real
- Prorrogação do vencimento do Inter pela API.

### Não conferido no banco real
- Cobrança do Inter marcada como recebida.

## [0.0.26] - 2026-12-26

### Adicionado
- Inter: prorrogação do vencimento por `enviar_instrucao`, pela edição de cobrança da API v3 (#48).
- `TituloRegistrado.vencimento`: a data que está no banco, mesmo se alguém a trocar no site ou no
  app. Hoje só o Inter preenche; nos outros fica `None` (#48).
- Extrato e saldo da conta para Itaú, Inter e Sicoob, no contrato `AdapterExtrato` (#46).
- PDF do boleto: logo do banco no cabeçalho e linha do desconto por antecipação nas instruções (#47).

### Alterado
- Inter: o adapter passa a declarar `ALTERACAO` e `INSTRUCAO_ASSINCRONA` (#48).
- PDF do boleto: o logo entra no lugar do nome do banco, quando há logo (#47).

### Não conferido no banco real
- Edição de cobrança do Inter pela API.
- Extratos de Itaú, Inter e Sicoob.

## [0.0.25] - 2026-12-03

### Adicionado
- Sicredi: protesto automático no registro do boleto (#44).
- Negativação automática no registro: `Encargos.negativacao_dias` e
  `Capacidade.NEGATIVACAO_NO_REGISTRO`, hoje só no Sicredi (#44).

### Alterado
- Protesto e negativação no mesmo título são recusados pelo modelo (#44).

## [0.0.24] - 2026-12-02

### Adicionado
- Banco do Brasil: protesto em dias no registro do boleto, validado na homologação (#42).
- Sicredi: pagamento a fornecedores pela API Multipag (#40).

### Alterado
- Banco sem `Capacidade.PROTESTO_NO_REGISTRO` recusa o título com `NaoSuportado`, em vez de
  registrar sem o protesto (#42).

## [0.0.23] - 2026-12-01

### Adicionado
- `CredenciaisRecusadas`, para a recusa definitiva da credencial (#35).

### Corrigido
- Token: a recusa que pode ser passageira é repetida e termina como `Indisponivel` (#35).
- Mensagens do token e do PDF em português (#36).

## [0.0.22] - 2026-11-30

### Adicionado
- PDF do boleto: abatimento e desconto impressos (#32).

### Corrigido
- Sicredi: juros percentual ao mês pelo manual da Cobrança 3.9, instrução com código 0075 repetida
  depois e complemento no endereço do pagador (#31).
- PDF do boleto: nosso número do Bradesco no formato do banco e Pix copia e cola numa linha só (#32).

## [0.0.21] - 2026-11-20

### Adicionado
- Banco do Brasil: instrução de protesto, validada na homologação (#29).

## [0.0.20] - 2026-11-19

### Adicionado
- Safrapay: boleto, Pix e webhook (#26).
- Cada adapter declara o nome de exibição e a quantidade de dígitos do nosso número (#27).

### Corrigido
- Bradesco: situações 51 e 65 conforme a resposta do banco (#24).

## [0.0.19] - 2026-11-18

### Adicionado
- Cada adapter declara as instruções que executa, com `instrucoes` e `instrucoes_da_config`.

### Corrigido
- Bradesco: credencial mTLS por upload do certificado público.
- Sicredi: situações, eventos e PDF pelo OpenAPI público 3.9.1.

## [0.0.18] - 2026-11-15

### Corrigido
- Bradesco: registro convencional com todo o leiaute do manual (#21).

## [0.0.17] - 2026-11-15

### Corrigido
- A recusa do banco traz o motivo que ele deu (#19).

## [0.0.16] - 2026-11-15

### Adicionado
- Boleto em PDF, com recibo do pagador e ficha de compensação: extra `brbank[pdf]` (#16).

### Corrigido
- Bradesco: Pix pela documentação oficial (#17).

## [0.0.15] - 2026-11-15

### Corrigido
- Sicredi: a espécie do documento passa a ir no registro.

## [0.0.14] - 2026-11-11

### Adicionado
- Detalhe da liquidação e aprovação de pagamento.

## [0.0.13] - 2026-10-31

### Corrigido
- A data usada é a de Brasília, não a do servidor, inclusive em imagem sem base de fusos.

## [0.0.12] - 2026-10-31

### Corrigido
- Santander, Itaú e Bradesco: cobrança conforme a documentação oficial.

## [0.0.11] - 2026-10-31

Inclui o que estava previsto para a 0.0.10, que não foi publicada.

### Adicionado
- Pagamentos por Santander, Itaú e Bradesco, com o nome do favorecido.
- Pagamento de Pix copia e cola por Sicoob e Inter, e lote local.

## [0.0.9] - 2026-10-29

### Adicionado
- Instrumentos de pagamento: dígito verificador da guia e Pix copia e cola.

## [0.0.8] - 2026-10-28

### Adicionado
- `AdapterPagamento` e `AdapterExtrato`.
- Banco do Brasil validado na homologação.

## [0.0.7] - 2026-10-27

### Corrigido
- CNPJs fictícios verificados e nomes novos dos módulos do Odoo (#7).

## [0.0.6] - 2026-10-27

### Adicionado
- DDA do pagador, armazém de token e simulador do BTG (#6).

## [0.0.5] - 2026-10-24

### Adicionado
- Asaas: cobrança, Pix e assinaturas (#4).

## [0.0.4] - 2026-10-20

### Corrigido
- Sicoob: boleto e Pix validados no sandbox do banco (#3).

## [0.0.3] - 2026-10-20

### Adicionado
- Boleto de Itaú, Bradesco, Santander, BTG, C6, Banrisul, Unicred, Caixa e Safra (#2).

## [0.0.2] - 2026-10-20

### Corrigido
- Funciona no Python 3.10 do Odoo 16.0 (#1).

## [0.0.1] - 2026-10-19

Primeira versão no PyPI.

### Adicionado
- Boleto de Inter, PinBank, Sicoob, Banco do Brasil e Sicredi.
- Pix genérico do BACEN, com um perfil por banco.

[Não lançado]: https://github.com/kmee/brbank/compare/v0.0.29...HEAD
[0.0.29]: https://github.com/kmee/brbank/compare/v0.0.28...v0.0.29
[0.0.28]: https://github.com/kmee/brbank/compare/v0.0.27...v0.0.28
[0.0.27]: https://github.com/kmee/brbank/compare/v0.0.26...v0.0.27
[0.0.26]: https://github.com/kmee/brbank/compare/v0.0.25...v0.0.26
[0.0.25]: https://github.com/kmee/brbank/compare/v0.0.24...v0.0.25
[0.0.24]: https://github.com/kmee/brbank/compare/v0.0.23...v0.0.24
[0.0.23]: https://github.com/kmee/brbank/compare/v0.0.22...v0.0.23
[0.0.22]: https://github.com/kmee/brbank/compare/v0.0.21...v0.0.22
[0.0.21]: https://github.com/kmee/brbank/compare/v0.0.20...v0.0.21
[0.0.20]: https://github.com/kmee/brbank/compare/v0.0.19...v0.0.20
[0.0.19]: https://github.com/kmee/brbank/compare/v0.0.18...v0.0.19
[0.0.18]: https://github.com/kmee/brbank/compare/v0.0.17...v0.0.18
[0.0.17]: https://github.com/kmee/brbank/compare/v0.0.16...v0.0.17
[0.0.16]: https://github.com/kmee/brbank/compare/v0.0.15...v0.0.16
[0.0.15]: https://github.com/kmee/brbank/compare/v0.0.14...v0.0.15
[0.0.14]: https://github.com/kmee/brbank/compare/v0.0.13...v0.0.14
[0.0.13]: https://github.com/kmee/brbank/compare/v0.0.12...v0.0.13
[0.0.12]: https://github.com/kmee/brbank/compare/v0.0.11...v0.0.12
[0.0.11]: https://github.com/kmee/brbank/compare/v0.0.9...v0.0.11
[0.0.9]: https://github.com/kmee/brbank/compare/v0.0.8...v0.0.9
[0.0.8]: https://github.com/kmee/brbank/compare/v0.0.7...v0.0.8
[0.0.7]: https://github.com/kmee/brbank/compare/v0.0.6...v0.0.7
[0.0.6]: https://github.com/kmee/brbank/compare/v0.0.5...v0.0.6
[0.0.5]: https://github.com/kmee/brbank/compare/v0.0.4...v0.0.5
[0.0.4]: https://github.com/kmee/brbank/compare/v0.0.3...v0.0.4
[0.0.3]: https://github.com/kmee/brbank/compare/v0.0.2...v0.0.3
[0.0.2]: https://github.com/kmee/brbank/compare/v0.0.1...v0.0.2
[0.0.1]: https://github.com/kmee/brbank/releases/tag/v0.0.1
