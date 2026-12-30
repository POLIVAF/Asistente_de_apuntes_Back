"""Bucle del agente (lección "El bucle del agente explicado"): enviar, ejecutar herramientas, repetir."""
import uuid
from collections import OrderedDict
from collections.abc import Iterator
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

# Aviso para Claude al final de un turno que no terminó, para que entienda un "sigue".
DETENIDA = "[Respuesta interrumpida: el usuario la detuvo.]"
CORTADA = "[Respuesta interrumpida: llegó al límite de largo o de pasos.]"


class Agente:
    def __init__(self, cliente: anthropic.Anthropic, repo: RepositorioNotas, config: Config):
        self.cliente = cliente
        self.repo = repo
        self.config = config
        # Conversaciones en memoria: se pierden al reiniciar (para persistirlas hace falta BD).
        # Se guardan como máximo MAX_CONVERSACIONES; al pasarse se descarta la usada hace más tiempo.
        self.conversaciones: OrderedDict[str, list] = OrderedDict()

    def preguntar(self, pregunta: str, conversacion_id: str | None = None) -> Respuesta:
        """Responde de una vez (sin streaming)."""
        for evento in self._turno(pregunta, conversacion_id, en_vivo=False):
            if evento["tipo"] == "fin":
                return evento["resultado"]
        raise RuntimeError("El turno terminó sin resultado")

    def preguntar_en_vivo(self, pregunta: str, conversacion_id: str | None = None) -> Iterator[dict]:
        """Igual que preguntar, pero entrega eventos mientras trabaja (streaming):
        inicio, paso, texto (fragmentos), latido (sin contenido), herramienta y fin (con el resultado completo)."""
        yield from self._turno(pregunta, conversacion_id, en_vivo=True)

    def _turno(self, pregunta: str, conversacion_id: str | None, en_vivo: bool) -> Iterator[dict]:
        if conversacion_id is None:
            conversacion_id = uuid.uuid4().hex
            self.conversaciones[conversacion_id] = []
            while len(self.conversaciones) > MAX_CONVERSACIONES:
                self.conversaciones.popitem(last=False)
        elif conversacion_id not in self.conversaciones:
            raise KeyError(f"No existe la conversación {conversacion_id!r}")
        else:
            self.conversaciones.move_to_end(conversacion_id)
        yield {"tipo": "inicio", "conversacion_id": conversacion_id}

        # Copia de trabajo: se guarda al terminar el turno (si falla o se rechaza, no se guarda).
        previos = self.conversaciones[conversacion_id]
        mensajes = list(previos)
        mensajes.append({"role": "user", "content": pregunta})
        resultado = Respuesta(conversacion_id=conversacion_id, respuesta="", motivo_fin="")
        try:
            yield from self._pasos(previos, mensajes, resultado, en_vivo)
        except GeneratorExit:  # botón Detener: main.py cierra el generador
            self._guardar_cortado(previos, mensajes, resultado, DETENIDA)
            raise
        yield {"tipo": "fin", "resultado": resultado}

    def _pasos(self, previos: list, mensajes: list, resultado: Respuesta, en_vivo: bool) -> Iterator[dict]:
        """Las vueltas del bucle. Completa `mensajes` y `resultado`, y guarda la conversación al terminar."""
        for paso in range(1, self.config.max_pasos + 1):
            resultado.pasos = paso
            resultado.respuesta = ""  # texto recibido en este paso
            yield {"tipo": "paso", "numero": paso}
            parametros = dict(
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
            if en_vivo:
                # Las entradas de las herramientas son cortas: no hace falta eager_input_streaming.
                with self.cliente.beta.messages.stream(**parametros) as flujo:
                    for evento in flujo:
                        if evento.type == "content_block_delta" and evento.delta.type == "text_delta":
                            resultado.respuesta += evento.delta.text
                            yield {"tipo": "texto", "texto": evento.delta.text}
                        else:
                            # Sin texto todavía (p. ej. pensando): devuelve el control para poder detener el turno.
                            yield {"tipo": "latido"}
                    respuesta = flujo.get_final_message()
            else:
                respuesta = self.cliente.beta.messages.create(**parametros)
            resultado.uso.sumar(respuesta.usage)
            resultado.motivo_fin = respuesta.stop_reason
            contenido = _para_historial(respuesta.content)
            # Se devuelve el contenido sin cambios (incluye bloques de pensamiento).
            mensajes.append({"role": "assistant", "content": contenido})

            if respuesta.stop_reason == "tool_use":
                resultado.respuesta = ""  # ya quedó en mensajes
                antes = len(resultado.herramientas_usadas)
                mensajes.append({"role": "user", "content": self._ejecutar_herramientas(contenido, resultado)})
                for usada in resultado.herramientas_usadas[antes:]:
                    yield {"tipo": "herramienta", **usada}
                continue
            if respuesta.stop_reason == "pause_turn":
                continue
            if respuesta.stop_reason == "end_turn":
                resultado.respuesta = _texto(respuesta)
                self.conversaciones[resultado.conversacion_id] = mensajes
            elif respuesta.stop_reason == "refusal":
                resultado.respuesta = "El modelo no pudo responder esta pregunta por sus políticas de seguridad."
            else:
                # max_tokens u otro motivo: se corta para no pagar la misma solicitud en bucle.
                resultado.respuesta = _texto(respuesta)
                mensajes.pop()  # puede traer pensamiento o una herramienta a medias: solo se guarda el texto
                self._guardar_cortado(previos, mensajes, resultado, CORTADA)
                resultado.respuesta = resultado.respuesta or f"Respuesta incompleta (motivo: {respuesta.stop_reason})."
            return

        resultado.motivo_fin = "max_pasos"
        resultado.respuesta = f"Se alcanzó el máximo de {self.config.max_pasos} pasos sin una respuesta final."
        self._guardar_cortado(previos, mensajes, resultado, CORTADA)

    def _guardar_cortado(self, previos: list, mensajes: list, resultado: Respuesta, aviso: str) -> None:
        """Guarda un turno que no llegó al final, para que Claude recuerde lo mismo que se ve en pantalla."""
        # Si la conversación avanzó con otra pregunta o ya se descartó, no se toca.
        if self.conversaciones.get(resultado.conversacion_id) is not previos:
            return
        texto = f"{resultado.respuesta.strip()}\n\n{aviso}".strip()
        self.conversaciones[resultado.conversacion_id] = [*mensajes, {"role": "assistant", "content": texto}]

    def _ejecutar_herramientas(self, contenido: list, resultado: Respuesta) -> list[dict]:
        # Todos los tool_result van juntos en un solo mensaje de usuario.
        bloques = []
        for bloque in contenido:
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


def _para_historial(contenido: list) -> list:
    """Contenido del asistente listo para devolverlo a la API.

    Si en streaming el modelo se cambió a mitad de respuesta (fallback), antes del último bloque
    "fallback" solo se conserva el texto: el pensamiento y las llamadas a herramientas del intento
    rechazado no se reenvían ni se ejecutan. Sin fallback, el contenido va sin cambios.
    """
    ultimo = max((i for i, b in enumerate(contenido) if b.type == "fallback"), default=None)
    if ultimo is None:
        return contenido
    return [b for b in contenido[:ultimo] if b.type == "text"] + list(contenido[ultimo:])
