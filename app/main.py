"""API web del Asistente de apuntes. Documentación interactiva en /docs."""
import json
import logging
from functools import lru_cache
from itertools import chain

import anthropic
from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .agente import Agente
from .config import cargar_config
from .notas import RepositorioNotas

app = FastAPI(title="Asistente de apuntes", version="0.1.0")

# Contra DNS rebinding: una web maliciosa podría hacer que el navegador llame a 127.0.0.1:8000
# usando su propio dominio. Solo se aceptan peticiones dirigidas a este equipo.
HOSTS_PERMITIDOS = ["localhost", "127.0.0.1"]
app.add_middleware(TrustedHostMiddleware, allowed_hosts=HOSTS_PERMITIDOS)

SIN_CREDENCIALES = "Sin credenciales de Claude: ejecuta `ant auth login` o define ANTHROPIC_API_KEY en .env.local."


@lru_cache
def obtener_repo() -> RepositorioNotas:
    return RepositorioNotas(cargar_config().carpeta_notas)


@lru_cache
def obtener_agente() -> Agente:
    # El cliente toma las credenciales de `ant auth login` o de ANTHROPIC_API_KEY.
    return Agente(anthropic.Anthropic(), obtener_repo(), cargar_config())


class Pregunta(BaseModel):
    pregunta: str = Field(min_length=1, max_length=4000)
    conversacion_id: str | None = Field(default=None, description="Para seguir una conversación anterior")


# Sube cada vez que el back gana algo que el front necesita (2 = /preguntar/en-vivo). El front la
# compara para avisar "reinicia el back" si quedó corriendo una versión anterior.
VERSION_API = 2


@app.get("/salud")
def salud(repo: RepositorioNotas = Depends(obtener_repo)):
    cfg = cargar_config()
    return {"estado": "ok", "cursos": len(repo.cursos()), "modelo": cfg.modelo, "esfuerzo": cfg.esfuerzo,
            "version_api": VERSION_API}


@app.get("/cursos")
def cursos(repo: RepositorioNotas = Depends(obtener_repo)):
    return repo.cursos()


@app.get("/cursos/{curso}/lecciones")
def lecciones(curso: str, repo: RepositorioNotas = Depends(obtener_repo)):
    try:
        return [{"numero": l.numero, "titulo": l.titulo} for l in repo.lecciones(curso)]
    except KeyError as e:
        raise HTTPException(404, str(e.args[0])) from e


@app.get("/cursos/{curso}/lecciones/{numero}")
def leccion(curso: str, numero: int, repo: RepositorioNotas = Depends(obtener_repo)):
    try:
        l, texto = repo.leer(curso, numero)
    except KeyError as e:
        raise HTTPException(404, str(e.args[0])) from e
    return {"curso": l.curso, "numero": l.numero, "titulo": l.titulo, "texto": texto}


@app.get("/buscar")
def buscar(q: str, curso: str | None = None, repo: RepositorioNotas = Depends(obtener_repo)):
    try:
        return repo.buscar(q, curso)
    except KeyError as e:
        raise HTTPException(404, str(e.args[0])) from e


@app.post("/recargar")
def recargar(repo: RepositorioNotas = Depends(obtener_repo)):
    """Vuelve a leer las carpetas de cursos (después de agregar notas nuevas)."""
    repo.recargar()
    return {"cursos": len(repo.cursos())}


def _error_http(e: Exception) -> HTTPException | None:
    """Traduce los errores del agente y del SDK a respuestas HTTP con un mensaje claro."""
    if isinstance(e, KeyError):
        return HTTPException(404, str(e.args[0]))
    if isinstance(e, anthropic.AuthenticationError):
        return HTTPException(401, SIN_CREDENCIALES)
    if isinstance(e, TypeError) and "authentication" in str(e):
        # El SDK lanza TypeError cuando no encuentra ninguna credencial configurada.
        return HTTPException(401, SIN_CREDENCIALES)
    if isinstance(e, anthropic.RateLimitError):
        return HTTPException(429, "Límite de uso de la API alcanzado; intenta más tarde.")
    if isinstance(e, anthropic.APIStatusError):
        return HTTPException(502, f"Error de la API de Claude ({e.status_code}): {e.message}")
    if isinstance(e, anthropic.APIConnectionError):
        return HTTPException(503, "No se pudo conectar con la API de Claude.")
    return None


def _como_json(r) -> dict:
    return {
        "conversacion_id": r.conversacion_id,
        "respuesta": r.respuesta,
        "motivo_fin": r.motivo_fin,
        "pasos": r.pasos,
        "herramientas_usadas": r.herramientas_usadas,
        "uso": vars(r.uso),
    }


@app.post("/preguntar")
def preguntar(datos: Pregunta, agente: Agente = Depends(obtener_agente)):
    """Pregunta en lenguaje natural sobre los apuntes. Consume créditos de la API de Claude."""
    try:
        r = agente.preguntar(datos.pregunta, datos.conversacion_id)
    except Exception as e:
        http = _error_http(e)
        if http is None:
            raise
        raise http from e
    return _como_json(r)


class RespuestaEnVivo(StreamingResponse):
    """Al terminar, o si el navegador corta (botón Detener), cierra el turno del agente y con él la
    conexión con Claude. Starlette no cierra los generadores: quedaría abierta gastando créditos."""

    def __init__(self, contenido, turno):
        super().__init__(contenido, media_type="text/event-stream",
                         headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
        self.turno = turno

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.turno.close()


@app.post("/preguntar/en-vivo")
def preguntar_en_vivo(datos: Pregunta, agente: Agente = Depends(obtener_agente)):
    """Igual que /preguntar, pero responde con eventos (Server-Sent Events) mientras el agente trabaja:
    inicio, paso, texto, herramienta, fin o error. Consume créditos de la API de Claude."""
    eventos = agente.preguntar_en_vivo(datos.pregunta, datos.conversacion_id)
    try:
        primero = next(eventos)  # valida la conversación antes de abrir el flujo (404 normal)
    except KeyError as e:
        raise HTTPException(404, str(e.args[0])) from e

    def flujo():
        try:
            for evento in chain([primero], eventos):
                if evento["tipo"] == "latido":
                    yield ": latido\n\n"  # comentario SSE: el front lo ignora
                    continue
                if evento["tipo"] == "fin":
                    evento = {"tipo": "fin", **_como_json(evento["resultado"])}
                yield f"data: {json.dumps(evento, ensure_ascii=False)}\n\n"
        except Exception as e:  # el flujo ya empezó: el error viaja como un evento más
            http = _error_http(e)
            if http is None:
                logging.exception("Error inesperado en /preguntar/en-vivo")
                http = HTTPException(500, "Error inesperado en el back.")
            error = {"tipo": "error", "estado": http.status_code, "detalle": http.detail}
            yield f"data: {json.dumps(error, ensure_ascii=False)}\n\n"

    return RespuestaEnVivo(flujo(), eventos)
