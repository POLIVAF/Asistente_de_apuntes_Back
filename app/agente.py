"""Bucle del agente (lección "El bucle del agente explicado"): enviar, ejecutar herramientas, repetir."""
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field

import anthropic

from . import herramientas
from .config import Config
from .notas import RepositorioNotas

SISTEMA = """Eres el Asistente de apuntes de un estudiante de los cursos de Anthropic Academy.
Respondes en español usando SOLO la información de sus apuntes, que consultas con las herramientas.

Cómo trabajar:
- Busca primero con buscar_notas; si hace falta detalle, lee la lección con leer_leccion.
- Cita siempre de dónde sale cada dato con el formato (Curso — Lección N).
- Si los apuntes no cubren la pregunta, dilo claramente y no inventes.
- Respuestas breves y claras, con ejemplos de los apuntes cuando ayuden."""

# Beta de fallback del lado del servidor: si el modelo rechaza una solicitud por sus filtros
# de seguridad, la API la reintenta en el modelo recomendado para esa categoría.
BETAS = ["server-side-fallback-2026-07-01"]


@dataclass
class Uso:
    entrada: int = 0
    salida: int = 0
    cache_leida: int = 0
    cache_creada: int = 0

    def sumar(self, usage) -> None:
        self.entrada += usage.input_tokens or 0
        self.salida += usage.output_tokens or 0
        self.cache_leida += getattr(usage, "cache_read_input_tokens", 0) or 0
        self.cache_creada += getattr(usage, "cache_creation_input_tokens", 0) or 0


@dataclass
class Respuesta:
    conversacion_id: str
    respuesta: str
    motivo_fin: str
    herramientas_usadas: list[dict] = field(default_factory=list)
    pasos: int = 0
    uso: Uso = field(default_factory=Uso)


# Tope de conversaciones en memoria, para que muchas preguntas nuevas no llenen la RAM.
MAX_CONVERSACIONES = 100


class Agente:
    def __init__(self, cliente: anthropic.Anthropic, repo: RepositorioNotas, config: Config):
        self.cliente = cliente
        self.repo = repo
        self.config = config
        # Conversaciones en memoria: se pierden al reiniciar (para persistirlas hace falta BD).
        # Se guardan como máximo MAX_CONVERSACIONES; al pasarse se descarta la usada hace más tiempo.
        self.conversaciones: OrderedDict[str, list] = OrderedDict()

    def preguntar(self, pregunta: str, conversacion_id: str | None = None) -> Respuesta:
        if conversacion_id is None:
            conversacion_id = uuid.uuid4().hex
            self.conversaciones[conversacion_id] = []
            while len(self.conversaciones) > MAX_CONVERSACIONES:
                self.conversaciones.popitem(last=False)
        elif conversacion_id not in self.conversaciones:
            raise KeyError(f"No existe la conversación {conversacion_id!r}")
        else:
            self.conversaciones.move_to_end(conversacion_id)

        # Copia de trabajo: solo se guarda si el turno termina bien.
        mensajes = list(self.conversaciones[conversacion_id])
        mensajes.append({"role": "user", "content": pregunta})
        resultado = Respuesta(conversacion_id=conversacion_id, respuesta="", motivo_fin="")

        for paso in range(1, self.config.max_pasos + 1):
            resultado.pasos = paso
            respuesta = self.cliente.beta.messages.create(
                model=self.config.modelo,
                max_tokens=self.config.max_tokens,
                system=SISTEMA,
                tools=herramientas.HERRAMIENTAS,
                messages=mensajes,
                output_config={"effort": self.config.esfuerzo},
                cache_control={"type": "ephemeral"},  # system + tools + historial se reutilizan entre pasos
                betas=BETAS,
                fallbacks="default",
            )
            resultado.uso.sumar(respuesta.usage)
            resultado.motivo_fin = respuesta.stop_reason
            # Se devuelve el contenido sin cambios (incluye bloques de pensamiento).
            mensajes.append({"role": "assistant", "content": respuesta.content})

            if respuesta.stop_reason == "tool_use":
                mensajes.append({"role": "user", "content": self._ejecutar_herramientas(respuesta, resultado)})
                continue
            if respuesta.stop_reason == "pause_turn":
                continue
            if respuesta.stop_reason == "end_turn":
                resultado.respuesta = _texto(respuesta)
                self.conversaciones[conversacion_id] = mensajes
                return resultado
            if respuesta.stop_reason == "refusal":
                resultado.respuesta = "El modelo no pudo responder esta pregunta por sus políticas de seguridad."
                return resultado
            # max_tokens u otro motivo: se corta para no pagar la misma solicitud en bucle.
            resultado.respuesta = _texto(respuesta) or f"Respuesta incompleta (motivo: {respuesta.stop_reason})."
            return resultado

        resultado.motivo_fin = "max_pasos"
        resultado.respuesta = f"Se alcanzó el máximo de {self.config.max_pasos} pasos sin una respuesta final."
        return resultado

    def _ejecutar_herramientas(self, respuesta, resultado: Respuesta) -> list[dict]:
        # Todos los tool_result van juntos en un solo mensaje de usuario.
        bloques = []
        for bloque in respuesta.content:
            if bloque.type != "tool_use":
                continue
            entrada = bloque.input if isinstance(bloque.input, dict) else {}
            try:
                contenido, error = herramientas.ejecutar(self.repo, bloque.name, entrada), False
            except herramientas.ErrorHerramienta as e:
                contenido, error = f"Error: {e}", True
            resultado.herramientas_usadas.append({"nombre": bloque.name, "entrada": entrada, "error": error})
            bloques.append({"type": "tool_result", "tool_use_id": bloque.id, "content": contenido, "is_error": error})
        return bloques


def _texto(respuesta) -> str:
    return "\n".join(b.text for b in respuesta.content if b.type == "text").strip()
