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
