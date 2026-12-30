import pytest

from app.agente import CORTADA, DETENIDA, Agente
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


def test_en_vivo_entrega_eventos(repo, config):
    from types import SimpleNamespace as NS
    cliente = ClienteFalso([
        respuesta("tool_use", bloque_texto("Busco..."), bloque_herramienta("t1", "listar_cursos", {})),
        respuesta("end_turn", bloque_texto("Hay dos cursos (Curso API — Lección 1).")),
    ])
    eventos = list(Agente(cliente, repo, config).preguntar_en_vivo("¿Qué cursos hay?"))
    tipos = [e["tipo"] for e in eventos]
    assert tipos[0] == "inicio" and tipos[-1] == "fin"
    assert tipos.index("herramienta") < tipos.index("paso", 2)
    texto_paso_2 = "".join(e["texto"] for e in eventos[tipos.index("paso", 2):] if e["tipo"] == "texto")
    assert texto_paso_2 == "Hay dos cursos (Curso API — Lección 1)."
    assert eventos[-1]["resultado"].respuesta == texto_paso_2
    assert eventos[[i for i, t in enumerate(tipos) if t == "herramienta"][0]]["nombre"] == "listar_cursos"


def test_fallback_a_mitad_no_reenvia_ni_ejecuta_lo_rechazado():
    from types import SimpleNamespace as NS
    from app.agente import _para_historial
    pensar = NS(type="thinking")
    vieja = NS(type="tool_use", id="viejo")
    texto = NS(type="text", text="parcial")
    marca = NS(type="fallback")
    nueva = NS(type="tool_use", id="nuevo")
    assert _para_historial([pensar, texto, vieja, marca, nueva]) == [texto, marca, nueva]
    sin = [pensar, texto]
    assert _para_historial(sin) is sin


def _textos(mensajes):
    """(rol, texto) de cada mensaje, para comparar historiales sin importar el tipo de bloque."""
    def texto(c):
        return c if isinstance(c, str) else "".join(b["text"] if isinstance(b, dict) else b.text for b in c)
    return [(m["role"], texto(m["content"])) for m in mensajes]


def test_un_turno_detenido_queda_en_la_conversacion(repo, config):
    cliente = ClienteFalso([respuesta("end_turn", bloque_texto("Uno, dos, tres.")), respuesta("end_turn", bloque_texto("Cuatro."))])
    agente = Agente(cliente, repo, config)
    turno = agente.preguntar_en_vivo("Cuenta")
    cid = next(turno)["conversacion_id"]
    assert next(e for e in turno if e["tipo"] == "texto")["texto"] == "Uno, "
    turno.close()  # botón Detener
    agente.preguntar("sigue", cid)
    enviados = _textos(cliente.llamadas[1]["messages"])
    assert enviados == [("user", "Cuenta"), ("assistant", f"Uno,\n\n{DETENIDA}"), ("user", "sigue")]


def test_detener_tras_usar_una_herramienta_deja_un_historial_valido(repo, config):
    cliente = ClienteFalso([
        respuesta("tool_use", bloque_texto("Busco."), bloque_herramienta("t1", "listar_cursos", {})),
        respuesta("end_turn", bloque_texto("ok")),
    ])
    agente = Agente(cliente, repo, config)
    turno = agente.preguntar_en_vivo("¿Qué cursos hay?")
    cid = next(turno)["conversacion_id"]
    next(e for e in turno if e["tipo"] == "herramienta")
    turno.close()
    agente.preguntar("sigue", cid)
    mensajes = cliente.llamadas[1]["messages"]
    assert [m["role"] for m in mensajes] == ["user", "assistant", "user", "assistant", "user"]
    assert mensajes[2]["content"][0]["tool_use_id"] == "t1"  # el tool_use conserva su tool_result
    assert _textos(mensajes[3:4]) == [("assistant", DETENIDA)]  # sin repetir el texto del paso anterior


def test_un_turno_detenido_no_pisa_otro_posterior(repo, config):
    cliente = ClienteFalso([respuesta("end_turn", bloque_texto("primero")), respuesta("end_turn", bloque_texto("segundo"))])
    agente = Agente(cliente, repo, config)
    turno = agente.preguntar_en_vivo("a")
    cid = next(turno)["conversacion_id"]
    next(e for e in turno if e["tipo"] == "texto")
    agente.preguntar("b", cid)  # llega antes de que se cierre el turno detenido
    turno.close()
    assert _textos(agente.conversaciones[cid]) == [("user", "b"), ("assistant", "segundo")]


def test_una_respuesta_cortada_por_largo_queda_sin_bloques_a_medias(repo, config):
    from types import SimpleNamespace as NS
    cortada = respuesta("max_tokens", NS(type="thinking", thinking=""), bloque_texto("Parte uno"),
                        bloque_herramienta("t1", "buscar_notas", {}))
    cliente = ClienteFalso([cortada, respuesta("end_turn", bloque_texto("Parte dos"))])
    agente = Agente(cliente, repo, config)
    r = agente.preguntar("Explica")
    assert r.respuesta == "Parte uno"
    agente.preguntar("sigue", r.conversacion_id)
    assert _textos(cliente.llamadas[1]["messages"]) == [
        ("user", "Explica"), ("assistant", f"Parte uno\n\n{CORTADA}"), ("user", "sigue")]


def test_el_limite_de_pasos_queda_en_la_conversacion(repo, config):
    pedir = [respuesta("tool_use", bloque_herramienta(f"t{i}", "listar_cursos", {})) for i in range(config.max_pasos)]
    cliente = ClienteFalso([*pedir, respuesta("end_turn", bloque_texto("ok"))])
    agente = Agente(cliente, repo, config)
    agente.preguntar("sigue", agente.preguntar("x").conversacion_id)
    enviados = cliente.llamadas[-1]["messages"]
    assert enviados[0]["content"] == "x" and enviados[-2]["role"] == "assistant"
    assert enviados[-2]["content"].endswith(CORTADA)


def test_un_rechazo_no_se_guarda(repo, config):
    agente = Agente(ClienteFalso([respuesta("refusal", bloque_texto("no"))]), repo, config)
    assert agente.conversaciones[agente.preguntar("x").conversacion_id] == []
