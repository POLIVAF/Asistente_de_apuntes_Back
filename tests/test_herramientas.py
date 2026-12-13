import json

import pytest

from app import herramientas


def test_esquemas_estrictos():
    for h in herramientas.HERRAMIENTAS:
        assert h["strict"] is True
        esquema = h["input_schema"]
        assert esquema["additionalProperties"] is False
        assert set(esquema["required"]) == set(esquema["properties"])


def test_ejecutar(repo):
    assert json.loads(herramientas.ejecutar(repo, "listar_cursos", {}))[0]["curso"] == "Curso API"
    assert "Herramientas" in herramientas.ejecutar(repo, "listar_lecciones", {"curso": "Curso API"})
    assert "Curso MCP" in herramientas.ejecutar(repo, "buscar_notas", {"consulta": "mcp", "curso": ""})
    assert "Sin resultados" in herramientas.ejecutar(repo, "buscar_notas", {"consulta": "zzzz", "curso": ""})
    assert "tool_use" in herramientas.ejecutar(repo, "leer_leccion", {"curso": "Curso API", "numero": 1})


@pytest.mark.parametrize("nombre,entrada", [
    ("leer_leccion", {"curso": "Curso API", "numero": 99}),
    ("leer_leccion", {"curso": "Curso API", "numero": "1"}),
    ("listar_lecciones", {"curso": ""}),
    ("no_existe", {}),
])
def test_errores_se_devuelven_como_error_de_herramienta(repo, nombre, entrada):
    with pytest.raises(herramientas.ErrorHerramienta):
        herramientas.ejecutar(repo, nombre, entrada)
