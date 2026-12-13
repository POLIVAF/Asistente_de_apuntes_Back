"""Configuración leída de variables de entorno (.env.local)."""
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

RAIZ_PROYECTO = Path(__file__).resolve().parent.parent
load_dotenv(RAIZ_PROYECTO / ".env.local")

ESFUERZOS_VALIDOS = {"low", "medium", "high", "xhigh", "max"}


@dataclass(frozen=True)
class Config:
    carpeta_notas: Path
    modelo: str
    esfuerzo: str
    max_tokens: int
    max_pasos: int


def cargar_config() -> Config:
    esfuerzo = os.getenv("ASISTENTE_ESFUERZO", "medium")
    if esfuerzo not in ESFUERZOS_VALIDOS:
        raise ValueError(f"ASISTENTE_ESFUERZO inválido: {esfuerzo!r}. Usa uno de {sorted(ESFUERZOS_VALIDOS)}")
    return Config(
        # Por defecto, la carpeta "curso claude" (padre de este proyecto).
        carpeta_notas=Path(os.getenv("ASISTENTE_CARPETA_NOTAS") or RAIZ_PROYECTO.parent),
        modelo=os.getenv("ASISTENTE_MODELO", "claude-opus-5-5"),
        esfuerzo=esfuerzo,
        max_tokens=int(os.getenv("ASISTENTE_MAX_TOKENS", "16000")),
        max_pasos=int(os.getenv("ASISTENTE_MAX_PASOS", "10")),
    )
