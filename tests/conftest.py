from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from app.config import Config
from app.notas import RepositorioNotas


@pytest.fixture
def carpeta(tmp_path: Path) -> Path:
    curso = tmp_path / "Curso API"
    curso.mkdir()
    (curso / "Lección 1 - El bucle del agente.txt").write_text(
        "Lección 1 - El bucle del agente\n\nSe repite mientras stop_reason sea tool_use.\n", encoding="utf-8")
    (curso / "Lección 2 - Herramientas.txt").write_text(
        "Lección 2 - Herramientas\n\nUna herramienta tiene name, description e input_schema.\n", encoding="utf-8")
    otro = tmp_path / "Curso MCP"
    otro.mkdir()
    (otro / "Lección 1 - Introducción a MCP.txt").write_text("MCP conecta servicios de terceros.\n", encoding="utf-8")
    (tmp_path / "wiki").mkdir()  # carpeta sin lecciones: se ignora
    return tmp_path


@pytest.fixture
def repo(carpeta) -> RepositorioNotas:
    return RepositorioNotas(carpeta)


@pytest.fixture
def config(carpeta) -> Config:
    return Config(carpeta_notas=carpeta, modelo="claude-opus-5-5", esfuerzo="medium", max_tokens=1000, max_pasos=4)


def bloque_texto(texto):
    return NS(type="text", text=texto)


def bloque_herramienta(id_, nombre, entrada):
    return NS(type="tool_use", id=id_, name=nombre, input=entrada)


def respuesta(stop_reason, *bloques):
    uso = NS(input_tokens=10, output_tokens=5, cache_read_input_tokens=0, cache_creation_input_tokens=0)
    return NS(stop_reason=stop_reason, content=list(bloques), usage=uso)


class ClienteFalso:
    """Imita client.beta.messages.create devolviendo respuestas preparadas, sin llamar a la API."""

    def __init__(self, respuestas):
        self.respuestas = list(respuestas)
        self.llamadas = []
        self.beta = NS(messages=NS(create=self._create, stream=self._stream))

    def _create(self, **kwargs):
        self.llamadas.append({**kwargs, "messages": list(kwargs["messages"])})
        return self.respuestas.pop(0)

    def _stream(self, **kwargs):
        return FlujoFalso(self._create(**kwargs))


class FlujoFalso:
    """Imita el gestor de client.beta.messages.stream: emite el texto en fragmentos y luego el mensaje final."""

    def __init__(self, mensaje):
        self.mensaje = mensaje

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def __iter__(self):
        for bloque in self.mensaje.content:
            if bloque.type == "text":
                for i in range(0, len(bloque.text), 5):
                    yield NS(type="content_block_delta", delta=NS(type="text_delta", text=bloque.text[i:i + 5]))

    def get_final_message(self):
        return self.mensaje
