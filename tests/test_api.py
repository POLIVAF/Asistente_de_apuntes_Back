import time
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient

from app import main
from app.agente import Agente
from tests.conftest import ClienteFalso, bloque_texto, respuesta


def cliente_http(repo, config, respuestas=()):
    main.app.dependency_overrides[main.obtener_repo] = lambda: repo
    main.app.dependency_overrides[main.obtener_agente] = lambda: Agente(ClienteFalso(respuestas), repo, config)
    return TestClient(main.app, base_url="http://localhost")


def test_endpoints_de_notas(repo, config):
    http = cliente_http(repo, config)
    assert http.get("/cursos").json()[0]["curso"] == "Curso API"
    assert http.get("/cursos/Curso API/lecciones").json()[1]["titulo"] == "Herramientas"
    assert http.get("/cursos/Curso API/lecciones/1").json()["numero"] == 1
    assert http.get("/cursos/Nada/lecciones").status_code == 404
    assert http.get("/buscar", params={"q": "mcp"}).json()[0]["curso"] == "Curso MCP"


def test_preguntar(repo, config):
    http = cliente_http(repo, config, [respuesta("end_turn", bloque_texto("Respuesta"))])
    r = http.post("/preguntar", json={"pregunta": "¿Qué es MCP?"})
    assert r.status_code == 200
    cuerpo = r.json()
    assert cuerpo["respuesta"] == "Respuesta" and cuerpo["uso"]["salida"] == 5
    assert http.post("/preguntar", json={"pregunta": ""}).status_code == 422


def test_sin_credenciales_da_401(repo, config, monkeypatch):
    for var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
        monkeypatch.delenv(var, raising=False)
    import anthropic
    main.app.dependency_overrides[main.obtener_repo] = lambda: repo
    main.app.dependency_overrides[main.obtener_agente] = lambda: Agente(anthropic.Anthropic(), repo, config)
    r = TestClient(main.app, base_url="http://localhost").post("/preguntar", json={"pregunta": "hola"})
    assert r.status_code == 401 and "ant auth login" in r.json()["detail"]


def test_rechaza_host_ajeno(repo):
    """Protección contra DNS rebinding: un dominio ajeno que apunte a 127.0.0.1 recibe 400."""
    main.app.dependency_overrides[main.obtener_repo] = lambda: repo
    cliente = TestClient(main.app, base_url="http://localhost")
    assert cliente.get("/salud", headers={"host": "atacante.example:8000"}).status_code == 400
    assert cliente.get("/salud", headers={"host": "127.0.0.1:8000"}).status_code == 200


def test_salud_informa_version_api(repo, config):
    assert cliente_http(repo, config).get("/salud").json()["version_api"] >= 2


def _eventos(r):
    import json
    return [json.loads(l[6:]) for l in r.text.splitlines() if l.startswith("data: ")]


def test_preguntar_en_vivo(repo, config):
    http = cliente_http(repo, config, [respuesta("end_turn", bloque_texto("Respuesta en vivo"))])
    r = http.post("/preguntar/en-vivo", json={"pregunta": "¿Qué es MCP?"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    eventos = _eventos(r)
    assert eventos[0]["tipo"] == "inicio"
    assert "".join(e["texto"] for e in eventos if e["tipo"] == "texto") == "Respuesta en vivo"
    assert eventos[-1]["tipo"] == "fin" and eventos[-1]["respuesta"] == "Respuesta en vivo"
    assert eventos[-1]["conversacion_id"] == eventos[0]["conversacion_id"]
    perdida = http.post("/preguntar/en-vivo", json={"pregunta": "x", "conversacion_id": "no-existe"})
    assert perdida.status_code == 404


def test_en_vivo_sin_credenciales_envia_evento_de_error(repo, config, monkeypatch):
    for var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
        monkeypatch.delenv(var, raising=False)
    import anthropic
    main.app.dependency_overrides[main.obtener_repo] = lambda: repo
    main.app.dependency_overrides[main.obtener_agente] = lambda: Agente(anthropic.Anthropic(), repo, config)
    r = TestClient(main.app, base_url="http://localhost").post("/preguntar/en-vivo", json={"pregunta": "hola"})
    ultimo = _eventos(r)[-1]
    assert ultimo["tipo"] == "error" and ultimo["estado"] == 401


def _pedir_y_desconectar(aplicacion):
    """Llama a /preguntar/en-vivo por ASGI y corta la conexión al tercer trozo (botón Detener):
    los dos primeros son inicio y paso; el tercero ya viene del flujo con Claude."""
    import asyncio
    import json

    async def correr():
        cortada = asyncio.Event()
        trozos = []
        pedido = [{"type": "http.request", "body": json.dumps({"pregunta": "hola"}).encode(), "more_body": False}]

        async def recibir():
            if pedido:
                return pedido.pop()
            await cortada.wait()
            return {"type": "http.disconnect"}

        async def enviar(mensaje):
            if mensaje["type"] == "http.response.body":
                trozos.append(mensaje["body"])
                if len(trozos) == 3:
                    cortada.set()

        ambito = {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"}, "http_version": "1.1",
                  "method": "POST", "scheme": "http", "path": "/preguntar/en-vivo", "raw_path": b"/preguntar/en-vivo",
                  "query_string": b"", "root_path": "", "client": ("127.0.0.1", 1), "server": ("127.0.0.1", 8000),
                  "headers": [(b"host", b"127.0.0.1:8000"), (b"content-type", b"application/json")]}
        await asyncio.wait_for(aplicacion(ambito, recibir, enviar), timeout=10)

    asyncio.run(correr())


@pytest.mark.parametrize("tipo_delta", ["text_delta", "thinking_delta"])
def test_detener_cierra_la_conexion_con_claude(repo, config, tipo_delta):
    """Si el navegador corta, el flujo con Claude se cierra enseguida, también si aún no hay texto."""
    estado = {"emitidos": 0, "cerrado": False}

    class FlujoLargo:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            estado["cerrado"] = True
            return False

        def __iter__(self):
            for _ in range(200):
                time.sleep(0.01)
                estado["emitidos"] += 1
                yield NS(type="content_block_delta", delta=NS(type=tipo_delta, text="x"))

        def get_final_message(self):
            return respuesta("end_turn", bloque_texto("x"))

    cliente = NS(beta=NS(messages=NS(stream=lambda **_: FlujoLargo())))
    agente = Agente(cliente, repo, config)
    main.app.dependency_overrides[main.obtener_repo] = lambda: repo
    main.app.dependency_overrides[main.obtener_agente] = lambda: agente
    _pedir_y_desconectar(main.app)
    assert estado["cerrado"]
    assert estado["emitidos"] < 100
