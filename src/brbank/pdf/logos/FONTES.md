# Logos dos bancos no boleto em PDF

Um SVG por banco, com o codigo de compensacao no nome (`237.svg`). Todos vem do Wikimedia
Commons, marcados como dominio publico (logotipo so de texto e formas simples, abaixo do
limite de originalidade). Continuam marcas registradas dos bancos: aqui servem so para
identificar o banco no cabecalho do boleto, como no boleto que o proprio banco emite.

Arquivos copiados em 08/12/2026, com ajustes que nao mudam o desenho, para o fpdf2 ler sem
aviso: `viewBox` igual a largura e altura em 033, 341 e 748; `metadata`, `title` e
`sodipodi:namedview` removidos em 033, 041 e 237. Banco sem arquivo (hoje o Safra, 422) sai
com o nome em texto.

| Arquivo | Banco | Origem (Wikimedia Commons) | Licenca |
|---|---|---|---|
| 001.svg | Banco do Brasil | File:Banco do Brasil Logo.svg | Dominio publico |
| 033.svg | Santander | File:Banco santander logo.svg | Dominio publico |
| 041.svg | Banrisul | File:Banrisul (Logo 2015).svg | Dominio publico |
| 077.svg | Banco Inter | File:Logo do banco Inter (2023).svg | Dominio publico |
| 104.svg | Caixa | File:Caixa Econômica Federal logo 2026.svg | Dominio publico |
| 136.svg | Unicred | File:Logotipo do Unicred.svg | Dominio publico |
| 208.svg | BTG Pactual | File:Btg-logo-blue.svg | Dominio publico |
| 237.svg | Bradesco | File:Banco Bradesco logo.svg | Dominio publico |
| 336.svg | C6 Bank | File:Logo C6 Bank.svg | Dominio publico |
| 341.svg | Itau Unibanco | File:Itaú Unibanco logo 2023.svg | Dominio publico |
| 748.svg | Sicredi | File:Logotipo do Sicredi (2016).svg | Dominio publico |
| 756.svg | Sicoob | File:Logotipo do Sicoob.svg | Dominio publico |

Para trocar ou incluir um logo: SVG que o fpdf2 leia, licenca livre conferida na pagina do
arquivo, linha nesta tabela. O teste `test_logos_embutidos_abrem_e_cabem_no_cabecalho`
confere que cada um abre e cabe no cabecalho.
