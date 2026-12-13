"""Punto de inicio para IDEs (Visual Studio, PyCharm, VS Code): levanta el back en http://127.0.0.1:8000.

Desde la terminal sigue sirviendo: uv run uvicorn app.main:app --reload --reload-dir app --port 8000
"""

import uvicorn

if __name__ == "__main__":
    # Sin --reload: así el depurador del IDE se engancha al mismo proceso.
    uvicorn.run("app.main:app", host="127.0.0.1", port=8000)
