"""Servidor falso da consulta de boletos DDA do Sicredi sobre httpx.MockTransport.

Segue o guia `dda` e a referencia `consultarboletosporpagadoreletronico` do portal
developers.sicredi.com.br (lidos em 28/12/2026): periodo de vencimento de ate 30
dias, pagina de ate 100 itens e so boletos em aberto.
"""

from collections.abc import Callable
from datetime import date
from decimal import Decimal

import httpx

from brbank.instrumento import codigo_barras_da_linha
from brbank.simulador.dados import montar_linha_digitavel

BASES = ("/sb/multipag-sandbox/", "/multipag/")
TOKENS = ("/sb/thirdparty/auth/token", "/thirdparty/auth/token")
PAGADOR = "11111111000111"
BENEFICIARIO = "35849668000192"


def titulo(n: int, vencimento: date, **campos) -> dict:
    """Item da resposta, com linha digitavel e codigo de barras validos."""
    valor = Decimal(100 + n)
    linha = montar_linha_digitavel(
        banco="748", valor=valor, vencimento=vencimento, semente=f"dda-{n}"
    )
    base = {
        "cpfCnpjPagador": PAGADOR,
        "nomeBeneficiario": f"FORNECEDOR {n}",
        "cpfCnpjBeneficiario": BENEFICIARIO,
        "nomeBeneficiarioFinal": f"FORNECEDOR {n}",
        "cpfCnpjBeneficiarioFinal": BENEFICIARIO,
        "numeroDocumento": f"NF{n}",
        "dataVencimento": vencimento.isoformat(),
        "dataEmissao": "2026-12-01",
        "valorTitulo": float(valor),
        "codigoBarras": codigo_barras_da_linha(linha),
        "linhaDigitavel": linha,
        "dataLimitePagamento": vencimento.isoformat(),
        "descontos": [{"codigoDesconto": 0, "valorPercentualDesconto": 0}],
        "juros": {"codigoJuros": 5, "valorPercentualJuros": 0},
        "multa": {"codigoMulta": 3, "valorPercentualMulta": 0},
    }
    return {**base, **campos}


class SicrediDdaFalso:
    def __init__(self, titulos: list[dict] | None = None) -> None:
        self.titulos = list(titulos or [])
        self.chave_lista = "titulos"
        self.com_total = True
        # Quantos titulos o banco entrega de fato, mesmo prometendo mais no total.
        self.visiveis: int | None = None
        self.extra: dict = {}
        self.consultas: list[dict[str, str]] = []
        self.cabecalhos: list[dict[str, str]] = []
        self.caminhos: list[str] = []
        self.escopos_pedidos: list[str] = []
        self.ao_responder: Callable[[], None] | None = None
        self._falha: tuple[int, str] | None = None

    def falhar(self, status: int, texto: str) -> None:
        self._falha = (status, texto)

    def cliente(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.tratar))

    def tratar(self, requisicao: httpx.Request) -> httpx.Response:
        caminho = requisicao.url.path
        if caminho in TOKENS:
            campos = httpx.QueryParams(requisicao.content.decode())
            self.escopos_pedidos.append(campos.get("scope", ""))
            return httpx.Response(
                200,
                json={
                    "access_token": "tok",
                    "token_type": "Bearer",
                    "expires_in": 3600,
                },
            )
        if caminho not in [f"{base}v1/dda/boletos" for base in BASES]:
            return httpx.Response(404, text="Endpoint ou recurso nao encontrado")
        if requisicao.headers.get("authorization") != "Bearer tok":
            return httpx.Response(401, text="Token invalido ou esta expirado")
        self.caminhos.append(caminho)
        self.cabecalhos.append(dict(requisicao.headers))
        consulta = dict(requisicao.url.params)
        self.consultas.append(consulta)
        if self._falha:
            return httpx.Response(self._falha[0], text=self._falha[1])
        return self._listar(consulta, requisicao.headers)

    def _listar(self, consulta: dict, cabecalhos: httpx.Headers) -> httpx.Response:
        for nome in ("x-conta", "x-cooperativa", "x-documento"):
            if not cabecalhos.get(nome):
                return httpx.Response(400, text=f"{nome} obrigatorio")
        inicio = date.fromisoformat(consulta["dataInicio"])
        fim = date.fromisoformat(consulta["dataFim"])
        primeiro, ultimo = int(consulta["itemInicial"]), int(consulta["itemFinal"])
        if not 0 <= (fim - inicio).days <= 30:
            return httpx.Response(400, text="periodo maximo de 30 dias")
        if primeiro < 1 or not 0 <= ultimo - primeiro < 100:
            return httpx.Response(400, text="pagina maxima de 100 itens")
        achados = [
            t
            for t in self.titulos
            if inicio <= date.fromisoformat(t["dataVencimento"]) <= fim
        ]
        itens = [
            {"numeroItem": n, **t}
            for n, t in enumerate(
                achados[: self.visiveis][primeiro - 1 : ultimo], primeiro
            )
        ]
        corpo = {
            "idLista": "261228000000001",
            "itemInicial": primeiro,
            "itemFinal": primeiro + len(itens) - 1,
            "dataHoraLista": "2026-12-28T10:00:00.1",
            **self.extra,
            self.chave_lista: self.extra.get(self.chave_lista, itens),
        }
        if self.com_total:
            corpo["quantidadeTotalItensLista"] = len(achados)
        if self.ao_responder:
            self.ao_responder()
        return httpx.Response(200, json=corpo)
