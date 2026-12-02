"""Interface abstrata dos bancos (B2)."""

from abc import ABC, abstractmethod
from collections.abc import Mapping
from typing import ClassVar

from brbank.capacidades import Capacidade
from brbank.erros import NaoSuportado
from brbank.modelos import (
    EventoCanonico,
    Instrucao,
    TipoInstrucao,
    Titulo,
    TituloRegistrado,
)
from brbank.status import TabelaStatus


class BankAdapter(ABC):
    banco: ClassVar[str]
    capacidades: ClassVar[Capacidade]
    tabela_status: ClassVar[TabelaStatus]
    # Nome para telas (ex.: "Itaú (341)"); vazio: quem exibe usa `banco`.
    nome_exibicao: ClassVar[str] = ""
    # Digitos do nosso numero que o gerador do chamador deve produzir, nos
    # adapters cuja configuracao aceita `gerar_nosso_numero`. None: o banco ou
    # o gateway gera o numero (ou o adapter nao aceita gerador).
    digitos_nosso_numero: ClassVar[int | None] = None
    # So vira True depois de rodar contra o ambiente real do banco.
    validado_sandbox: ClassVar[bool] = False
    # Instrucoes que `enviar_instrucao` executa nesta API; as outras levantam
    # `NaoSuportado` antes de chamar o banco. None: o adapter nao declarou, e quem
    # usa a biblioteca trata todas como possiveis.
    instrucoes: ClassVar[frozenset[TipoInstrucao] | None] = None

    @classmethod
    def instrucoes_da_config(
        cls, ajustes: Mapping[str, object]
    ) -> frozenset[TipoInstrucao] | None:
        """Instrucoes aceitas com estas configuracoes publicas da conta (sem segredo).

        Por padrao, as da classe; o adapter cujo produto muda o que o banco aceita
        sobrescreve (ex.: o Bradesco nao protesta o boleto com QR Code).
        """
        return cls.instrucoes

    def suporta(self, capacidade: Capacidade) -> bool:
        return capacidade in self.capacidades

    def exigir(self, capacidade: Capacidade) -> None:
        if not self.suporta(capacidade):
            raise NaoSuportado(f"{self.banco} nao declara {capacidade.name}")

    def exigir_encargos(self, titulo: Titulo) -> None:
        """Recusa, antes de chamar o banco, o encargo que o adapter nao envia no
        registro. Todo `registrar_titulo` chama no inicio; a suite de contrato
        confere."""
        if titulo.encargos.protesto_dias is not None:
            self.exigir(Capacidade.PROTESTO_NO_REGISTRO)
        if titulo.encargos.negativacao_dias is not None:
            self.exigir(Capacidade.NEGATIVACAO_NO_REGISTRO)

    @abstractmethod
    async def registrar_titulo(self, titulo: Titulo) -> TituloRegistrado: ...

    @abstractmethod
    async def consultar_titulo(self, id_banco: str) -> TituloRegistrado: ...

    @abstractmethod
    async def enviar_instrucao(
        self, id_banco: str, instrucao: Instrucao
    ) -> TituloRegistrado: ...

    @abstractmethod
    async def baixar_titulo(self, id_banco: str) -> TituloRegistrado: ...

    @abstractmethod
    def parse_webhook(
        self,
        corpo: bytes | str | list | dict,
        cabecalhos: Mapping[str, str] | None = None,
    ) -> list[EventoCanonico]:
        """Converte o webhook em eventos. Nao confirma pagamento: reconsulte."""

    async def obter_pdf(self, id_banco: str) -> bytes:
        """PDF do boleto. Adapters com a capacidade PDF sobrescrevem."""
        self.exigir(Capacidade.PDF)
        raise NaoSuportado(f"{self.banco} declara PDF mas nao implementa obter_pdf")

    async def aclose(self) -> None:
        return None
