"""Servidor falso da Multipag do Sicredi sobre httpx.MockTransport.

Segue as referencias do portal developers.sicredi.com.br (lidas em 01/12/2026):
token por formulario em `/thirdparty/auth/token`, criacao por tipo em
`/v1/pagamentos/{boletos,tributos/barras,pix/chave,pix/dados-bancarios}` com
`conta`, `cooperativa` e `documento` no corpo, consulta por `idTransacao` com os
cabecalhos `x-conta`, `x-cooperativa` e `x-documento`, cancelamento por
`PATCH .../cancelamentos` com corpo vazio na resposta. O corpo de erro nao tem
formato documentado: o falso responde texto simples.
"""

import json
import uuid

import httpx

PREFIXO = "/sb/multipag-pagamento-sandbox/"
TOKEN = "/sb/thirdparty/auth/token"
ASSOCIADO = ("conta", "cooperativa", "documento")
COMUNS = (*ASSOCIADO, "dataPagamento", "valorPagamento", "idTransacao")
OBRIGATORIOS = {
    "v1/pagamentos/boletos": ("codigoBarra",),
    "v1/pagamentos/tributos/barras": ("codigoBarra",),
    "v1/pagamentos/pix/chave": ("chavePix", "documentoBeneficiario"),
    "v1/pagamentos/pix/dados-bancarios": (
        "agenciaBeneficiario",
        "ispbBeneficiario",
        "contaBeneficiario",
        "tipoContaBeneficiario",
        "documentoBeneficiario",
        "nomeBeneficiario",
    ),
}
COLECAO = {
    "v1/pagamentos/boletos": "boletos",
    "v1/pagamentos/tributos/barras": "tributos",
    "v1/pagamentos/pix/chave": "pix",
    "v1/pagamentos/pix/dados-bancarios": "pix",
}
CONSULTA = {
    "v1/pagamentos/boletos/": "boletos",
    "v1/pagamentos/tributos/barras/": "tributos",
    "v1/pagamentos/pix/": "pix",
}
CAMPO_ID = {
    "boletos": "idPagamentoBoleto",
    "tributos": "idPagamentoTributosBarra",
    "pix": "idPagamentoPix",
}


class SicrediPagamentoFalso:
    def __init__(self) -> None:
        self.chamadas: list[tuple[str, str]] = []
        self.corpos: list[tuple[str, dict]] = []
        self.cabecalhos: list[dict[str, str]] = []
        self.escopos_pedidos: list[str] = []
        self.pagamentos: dict[str, dict[str, dict]] = {
            "boletos": {},
            "tributos": {},
            "pix": {},
        }
        # Status da criacao e das consultas.
        self.status_criacao = "RECEBIDO"
        self.status_consulta = "SUCESSO"
        self.falhas: dict[str, list] = {}
        self.cancelados: list[str] = []

    def cliente(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self.tratar))

    def de_rota(self, rota: str) -> list[dict]:
        return [c for r, c in self.corpos if r == rota]

    def tratar(self, requisicao: httpx.Request) -> httpx.Response:
        caminho = requisicao.url.path
        self.chamadas.append((requisicao.method, caminho))
        if caminho == TOKEN:
            pedido = dict(
                p.split("=", 1) for p in requisicao.content.decode().split("&")
            )
            self.escopos_pedidos.append(pedido.get("scope", ""))
            if not pedido.get("client_secret") or not pedido.get("scope"):
                return httpx.Response(401, text="Credenciais invalidas")
            return httpx.Response(
                200,
                json={
                    "access_token": "tok",
                    "token_type": "Bearer",
                    "expires_in": 3600,
                    "scope": pedido["scope"],
                },
            )
        self.cabecalhos.append(dict(requisicao.headers))
        if requisicao.headers.get("authorization") != "Bearer tok":
            return httpx.Response(401, text="Token invalido ou esta expirado")
        rota = caminho.removeprefix(PREFIXO)
        corpo = json.loads(requisicao.content) if requisicao.content else {}
        if corpo:
            self.corpos.append((rota, corpo))
        forcadas = self.falhas.get(rota)
        if forcadas:
            falha = forcadas.pop(0)
            if falha == "timeout":
                raise httpx.ReadTimeout("sem resposta", request=requisicao)
            if falha == 422:
                return httpx.Response(422, text="Regra de negocio impede a criacao")
            return httpx.Response(falha, text=f"HTTP {falha}")
        if requisicao.method == "POST" and rota in OBRIGATORIOS:
            return self._criar(rota, corpo)
        if requisicao.method == "PATCH" and rota.endswith("/cancelamentos"):
            return self._cancelar(rota.removesuffix("/cancelamentos"), corpo)
        if requisicao.method == "GET":
            return self._consultar(rota, requisicao.headers)
        return httpx.Response(404, text="Endpoint ou recurso nao encontrado")

    def _criar(self, rota: str, corpo: dict) -> httpx.Response:
        faltam = [
            c for c in (*COMUNS, *OBRIGATORIOS[rota]) if corpo.get(c) in (None, "")
        ]
        if faltam:
            return httpx.Response(400, text=f"Campos obrigatorios: {', '.join(faltam)}")
        if not isinstance(corpo["valorPagamento"], int | float):
            return httpx.Response(400, text="valorPagamento deve ser numero")
        if len(corpo["cooperativa"]) != 4:
            return httpx.Response(400, text="cooperativa com 4 digitos")
        colecao = COLECAO[rota]
        registro = {
            CAMPO_ID[colecao]: str(uuid.uuid4()),
            **{k: v for k, v in corpo.items() if k not in ASSOCIADO},
            "status": self.status_criacao,
        }
        self.pagamentos[colecao][corpo["idTransacao"]] = registro
        return httpx.Response(200, json=registro)

    def _consultar(self, rota: str, cabecalhos: httpx.Headers) -> httpx.Response:
        if not all(cabecalhos.get(f"x-{c}") for c in ASSOCIADO):
            return httpx.Response(400, text="x-conta, x-cooperativa e x-documento")
        comprovante = rota.endswith("/comprovantes")
        rota = rota.removesuffix("/comprovantes")
        prefixo = next((p for p in CONSULTA if rota.startswith(p)), None)
        if prefixo is None:
            return httpx.Response(404, text="Endpoint ou recurso nao encontrado")
        colecao = CONSULTA[prefixo]
        id_transacao = rota.removeprefix(prefixo)
        registro = self.pagamentos[colecao].get(id_transacao)
        if registro is None:
            return httpx.Response(404, text="Pagamento nao encontrado")
        status = (
            "CANCELADO" if id_transacao in self.cancelados else self.status_consulta
        )
        if comprovante:
            if status != "SUCESSO":
                return httpx.Response(
                    404, text="Pagamento nao encontrado ou nao concluido"
                )
            return httpx.Response(
                200,
                content=b"%PDF-1.4 comprovante",
                headers={"content-type": "application/pdf"},
            )
        resposta = {**registro, "status": status}
        if colecao == "pix" and status == "SUCESSO":
            resposta["endToEnd"] = "E91586982202612011921417Tcr3rB2y"
        return httpx.Response(200, json=resposta)

    def _cancelar(self, rota: str, corpo: dict) -> httpx.Response:
        colecao = {
            "v1/pagamentos/boletos": "boletos",
            "v1/pagamentos/tributos/barras": "tributos",
            "v1/pagamentos/pix": "pix",
        }.get(rota)
        if colecao is None or any(
            not corpo.get(c) for c in (*ASSOCIADO, "idTransacao")
        ):
            return httpx.Response(400, text="Parametros de entrada incorretos")
        id_transacao = corpo["idTransacao"]
        registro = self.pagamentos[colecao].get(id_transacao)
        if registro is None or self.status_consulta == "SUCESSO":
            return httpx.Response(422, text="Pagamento nao pode ser cancelado")
        self.cancelados.append(id_transacao)
        return httpx.Response(200)
