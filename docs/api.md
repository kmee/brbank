# Referência da API

O que está aqui sai das docstrings do código. Tudo o que aparece nesta página pode ser importado
direto de `brbank`, salvo quando indicado.

## Cobrança

::: brbank.modelos.Titulo
::: brbank.modelos.Pessoa
::: brbank.modelos.Endereco
::: brbank.modelos.Encargos
::: brbank.modelos.Instrucao
::: brbank.modelos.TipoInstrucao
::: brbank.modelos.TituloRegistrado
::: brbank.modelos.EventoCanonico
::: brbank.modelos.CanalLiquidacao
::: brbank.modelos.MotivoBaixa
::: brbank.status.StatusCanonico
::: brbank.capacidades.Capacidade
::: brbank.adapter.BankAdapter

## Orquestrador

::: brbank.orquestrador.Orquestrador
::: brbank.orquestrador.ResultadoEmissao

O repositório de chaves fica em `brbank.orquestrador`:

::: brbank.orquestrador.RepositorioIdempotencia

## Registro de adapters

::: brbank.registro
    options:
      show_root_heading: false
      show_root_toc_entry: false
      members:
        - listar_adapters
        - obter_classe
        - criar_adapter
        - listar_adapters_pagamento
        - obter_classe_pagamento
        - criar_adapter_pagamento
        - listar_adapters_extrato
        - obter_classe_extrato
        - criar_adapter_extrato

`registrar_adapter`, para testes e plugins sem pacote, fica em `brbank.registro`.

## Pagamento

::: brbank.pagamento.LotePagamento
::: brbank.pagamento.Pagamento
::: brbank.pagamento.DestinoPix
::: brbank.pagamento.ContaBancaria
::: brbank.pagamento.LoteRegistrado
::: brbank.pagamento.PagamentoRegistrado
::: brbank.pagamento.StatusPagamento
::: brbank.pagamento.StatusLote
::: brbank.pagamento.AdapterPagamento

## Extrato

::: brbank.extrato.LancamentoExtrato
::: brbank.extrato.SaldoExtrato
::: brbank.extrato.PaginaExtrato
::: brbank.extrato.AdapterExtrato

## DDA

::: brbank.dda.DebitoDda
::: brbank.dda.AdapterDda

## Recorrência

::: brbank.recorrencia.Assinatura
::: brbank.recorrencia.AdapterRecorrencia

## Instrumentos

::: brbank.instrumento
    options:
      show_root_heading: false
      show_root_toc_entry: false
      members:
        - normalizar_codigo_barras
        - normalizar_linha_digitavel
        - codigo_barras_da_linha
        - linha_digitavel_do_codigo
        - vencimento_do_boleto
        - tipo_codigo
        - ler_brcode
        - BrCode

## Boleto em PDF

Importe de `brbank.pdf`.

::: brbank.pdf.boleto.gerar_boleto_pdf
::: brbank.pdf.boleto.BoletoPdf
::: brbank.pdf.boleto.Carteira
::: brbank.pdf.boleto.ConfigBoleto

## Erros

::: brbank.erros
    options:
      show_root_heading: false
      show_root_toc_entry: false
      members:
        - ErroBrbank
        - Validacao
        - CredenciaisRecusadas
        - NaoSuportado
        - Duplicado
        - Indisponivel
        - AdapterNaoEncontrado
