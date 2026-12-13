import pytest


def test_cursos_ignora_carpetas_sin_lecciones(repo):
    assert repo.cursos() == [{"curso": "Curso API", "lecciones": 2}, {"curso": "Curso MCP", "lecciones": 1}]


def test_lecciones_ordenadas(repo):
    assert [l.titulo for l in repo.lecciones("Curso API")] == ["El bucle del agente", "Herramientas"]


def test_leer_y_errores(repo):
    leccion, texto = repo.leer("Curso API", 2)
    assert "input_schema" in texto and leccion.numero == 2
    with pytest.raises(KeyError):
        repo.leer("Curso API", 9)
    with pytest.raises(KeyError):
        repo.lecciones("No existe")


def test_buscar_sin_tildes_y_por_curso(repo):
    r = repo.buscar("introduccion mcp")
    assert r[0]["curso"] == "Curso MCP"
    assert repo.buscar("herramienta", curso="Curso MCP") == []
    assert repo.buscar("stop_reason")[0]["leccion"] == 1
    assert repo.buscar("a de") == []  # palabras cortas no cuentan
