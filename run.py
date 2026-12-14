"""Punto de inicio para IDEs (Visual Studio, PyCharm, VS Code): levanta el back en http://127.0.0.1:8000.

Desde la terminal sigue sirviendo: uv run uvicorn app.main:app --reload --reload-dir app --port 8000

Antes de arrancar cierra un back anterior de esta carpeta que haya quedado abierto, y mientras corre
se cierra solo si se cierra el programa que lo inició (ver arranque.py).
"""

import sys

import uvicorn

PUERTO = 8000

if __name__ == "__main__":
    try:
        from arranque import liberar_puerto, vigilar_dueno
    except ImportError:  # sin psutil: se arranca igual, sin las ayudas
        print("[arranque] psutil no está instalado (uv sync): no se revisa el puerto ni se vigila al IDE.")
    else:
        try:
            liberar_puerto(PUERTO)
        except RuntimeError as e:
            sys.exit(f"[arranque] {e}")
        vigilar_dueno()
    # Sin --reload: así el depurador del IDE se engancha al mismo proceso.
    uvicorn.run("app.main:app", host="127.0.0.1", port=PUERTO)
