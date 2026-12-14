"""Ayudas de arranque para el modo desarrollo (las usa run.py).

Problema que resuelven: en Windows, `.venv\\Scripts\\python.exe` es un lanzador que abre el Python
real como proceso hijo. Si se cierra Visual Studio sin detener el back, ese hijo queda vivo y sin
dueño, ocupando el puerto 8000 con el código viejo. Por eso:

- `liberar_puerto`: al arrancar, si el puerto lo tiene un back anterior de ESTA carpeta, lo cierra.
  Si lo tiene otro programa, no lo toca y avisa.
- `vigilar_dueno`: mientras corre, si muere el programa que lo inició (Visual Studio, la terminal…)
  el back se cierra solo.

Requiere psutil (dependencia de desarrollo). Sin psutil, run.py arranca igual, sin estas ayudas.
"""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import psutil

CARPETA = Path(__file__).resolve().parent


def _es_back_de_esta_carpeta(proc: psutil.Process) -> bool:
    """Un python que corre run.py o app.main con esta carpeta como directorio de trabajo."""
    try:
        linea = " ".join(proc.cmdline()).lower()
        return (
            "python" in proc.name().lower()
            and ("run.py" in linea or "app.main" in linea)
            and Path(proc.cwd()).resolve() == CARPETA
        )
    except (psutil.Error, OSError):
        return False


def _quien_escucha(puerto: int) -> list[psutil.Process]:
    pids = set()
    for c in psutil.net_connections(kind="tcp"):
        if c.status == psutil.CONN_LISTEN and c.laddr and c.laddr.port == puerto and c.pid:
            pids.add(c.pid)
    return [psutil.Process(p) for p in pids if psutil.pid_exists(p)]


def liberar_puerto(puerto: int) -> None:
    """Cierra un back anterior de esta carpeta que siga ocupando el puerto.

    Lanza RuntimeError si el puerto lo ocupa otro programa (no se toca lo ajeno).
    """
    for proc in _quien_escucha(puerto):
        if proc.pid == os.getpid():
            continue
        if not _es_back_de_esta_carpeta(proc):
            raise RuntimeError(
                f"El puerto {puerto} lo está usando otro programa ({proc.name()}, PID {proc.pid}). "
                "Ciérralo o usa otro puerto."
            )
        # Se cierran también los lanzadores de ese back (el python.exe del .venv que lo abrió).
        familia = [proc] + [p for p in proc.parents() if _es_back_de_esta_carpeta(p)]
        print(f"[arranque] Cerrando un back anterior que seguía abierto en el puerto {puerto} "
              f"(PID {', '.join(str(p.pid) for p in familia)}).", flush=True)
        for p in familia:
            try:
                p.terminate()
            except psutil.Error:
                pass
        psutil.wait_procs(familia, timeout=5)
    # Windows tarda un instante en soltar el puerto.
    for _ in range(20):
        if not _quien_escucha(puerto):
            return
        time.sleep(0.25)


def vigilar_dueno(intervalo: float = 2.0) -> threading.Thread:
    """Cierra este proceso si muere cualquiera de los procesos que lo iniciaron.

    Se anotan los antepasados al arrancar (IDE, terminal, lanzador del .venv). `is_running()`
    compara también la hora de creación, así un PID reutilizado no se confunde con el original.
    """
    antepasados = psutil.Process().parents()

    def vigilar() -> None:
        while True:
            time.sleep(intervalo)
            for p in antepasados:
                if not p.is_running():
                    # La consola suele morir con el IDE: si el aviso falla, se cierra igual.
                    try:
                        print(f"[arranque] Se cerró el programa que inició el back (PID {p.pid}): "
                              "el back se cierra también.", flush=True)
                    except Exception:
                        pass
                    os._exit(0)

    hilo = threading.Thread(target=vigilar, name="vigilar-dueno", daemon=True)
    hilo.start()
    return hilo
