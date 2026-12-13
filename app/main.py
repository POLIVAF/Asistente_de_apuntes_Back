"""API web del Asistente de apuntes. Documentación interactiva en /docs."""
from functools import lru_cache

import anthropic
from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.trustedhost import TrustedHostMiddleware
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


@app.get("/salud")
def salud(repo: RepositorioNotas = Depends(obtener_repo)):
    cfg = cargar_config()
    return {"estado": "ok", "cursos": len(repo.cursos()), "modelo": cfg.modelo, "esfuerzo": cfg.esfuerzo}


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


@app.post("/preguntar")
def preguntar(datos: Pregunta, agente: Agente = Depends(obtener_agente)):
    """Pregunta en lenguaje natural sobre los apuntes. Consume créditos de la API de Claude."""
    try:
        r = agente.preguntar(datos.pregunta, datos.conversacion_id)
    except KeyError as e:
        raise HTTPException(404, str(e.args[0])) from e
    except anthropic.AuthenticationError as e:
        raise HTTPException(401, SIN_CREDENCIALES) from e
    except TypeError as e:
        # El SDK lanza TypeError cuando no encuentra ninguna credencial configurada.
        if "authentication" not in str(e):
            raise
        raise HTTPException(401, SIN_CREDENCIALES) from e
    except anthropic.RateLimitError as e:
        raise HTTPException(429, "Límite de uso de la API alcanzado; intenta más tarde.") from e
    except anthropic.APIStatusError as e:
        raise HTTPException(502, f"Error de la API de Claude ({e.status_code}): {e.message}") from e
    except anthropic.APIConnectionError as e:
        raise HTTPException(503, "No se pudo conectar con la API de Claude.") from e
    return {
        "conversacion_id": r.conversacion_id,
        "respuesta": r.respuesta,
        "motivo_fin": r.motivo_fin,
        "pasos": r.pasos,
        "herramientas_usadas": r.herramientas_usadas,
        "uso": vars(r.uso),
    }
