import pytest

from app.agente import Agente
from tests.conftest import ClienteFalso, bloque_herramienta, bloque_texto, respuesta


def test_bucle_con_herramienta(repo, config):
    cliente = ClienteFalso([
        respuesta("tool_use", bloque_herramienta("t1", "buscar_notas", {"consulta": "stop_reason", "curso": ""})),
        respuesta("end_turn", bloque_texto("Se repite mientras sea tool_use (Curso API — Lección 1).")),
    ])
    r = Agente(cliente, repo, config).preguntar("¿Cuándo sigue el bucle?")
    assert r.motivo_fin == "end_turn" and r.pasos == 2
    assert "Lección 1" in r.respuesta
    assert r.herramientas_usadas == [{"nombre": "buscar_notas", "entrada": {"consulta": "stop_reason", "curso": ""}, "error": False}]
    assert r.uso.entrada == 20
    # El segundo envío lleva la respuesta del asistente y un solo mensaje con los tool_result.
    segundo = cliente.llamadas[1]["messages"]
    assert segundo[1]["role"] == "assistant"
    assert segundo[2]["content"][0]["tool_use_id"] == "t1"
    llamada = cliente.llamadas[0]
    assert llamada["model"] == "claude-opus-5-5" and llamada["fallbacks"] == "default"
    assert llamada["output_config"] == {"effort": "medium"}


def test_error_de_herramienta_va_como_is_error(repo, config):
    cliente = ClienteFalso([
        respuesta("tool_use", bloque_herramienta("t1", "leer_leccion", {"curso": "Curso API", "numero": 99})),
        respuesta("end_turn", bloque_texto("No existe esa lección.")),
    ])
    r = Agente(cliente, repo, config).preguntar("Lee la lección 99")
    resultado = cliente.llamadas[1]["messages"][2]["content"][0]
    assert resultado["is_error"] is True and r.herramientas_usadas[0]["error"] is True


def test_conversacion_continua(repo, config):
    cliente = ClienteFalso([respuesta("end_turn", bloque_texto("Hola")), respuesta("end_turn", bloque_texto("Sigo"))])
    agente = Agente(cliente, repo, config)
    primera = agente.preguntar("Hola")
    agente.preguntar("¿Y ahora?", primera.conversacion_id)
    assert len(cliente.llamadas[1]["messages"]) == 3  # user, assistant, user
    with pytest.raises(KeyError):
        agente.preguntar("x", "no-existe")


@pytest.mark.parametrize("motivo", ["max_tokens", "refusal"])
def test_motivos_que_cortan_el_bucle(repo, config, motivo):
    cliente = ClienteFalso([respuesta(motivo)])
    r = Agente(cliente, repo, config).preguntar("x")
    assert r.motivo_fin == motivo and r.pasos == 1 and r.respuesta


def test_limite_de_pasos(repo, config):
    pedir = lambda: respuesta("tool_use", bloque_herramienta("t", "listar_cursos", {}))
    cliente = ClienteFalso([pedir() for _ in range(config.max_pasos)])
    r = Agente(cliente, repo, config).preguntar("x")
    assert r.motivo_fin == "max_pasos" and len(cliente.llamadas) == config.max_pasos


def test_limita_conversaciones_en_memoria(repo, config, monkeypatch):
    monkeypatch.setattr("app.agente.MAX_CONVERSACIONES", 2)
    cliente = ClienteFalso([respuesta("end_turn", bloque_texto(f"r{i}")) for i in range(4)])
    agente = Agente(cliente, repo, config)
    primera = agente.preguntar("uno").conversacion_id
    segunda = agente.preguntar("dos").conversacion_id
    agente.preguntar("sigue", segunda)  # usar la segunda la deja como la más reciente
    tercera = agente.preguntar("tres").conversacion_id
    assert list(agente.conversaciones) == [segunda, tercera]
    with pytest.raises(KeyError):
        agente.preguntar("vuelve", primera)
