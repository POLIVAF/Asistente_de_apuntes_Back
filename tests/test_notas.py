import pytest

from app import notas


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


def test_un_archivo_que_no_es_utf8_no_rompe_la_busqueda(repo, carpeta):
    (carpeta / "Curso API" / "Lección 3 - Antigua.txt").write_bytes("Una lección del Bloc de notas".encode("cp1252"))
    repo.recargar()
    assert repo.buscar("bloc")[0]["extracto"] == "Una lección del Bloc de notas"
    assert repo.leer("Curso API", 3)[1] == "Una lección del Bloc de notas"
    assert repo.buscar("stop_reason")[0]["leccion"] == 1


def test_un_archivo_borrado_no_rompe_la_busqueda(repo, carpeta):
    (carpeta / "Curso API" / "Lección 2 - Herramientas.txt").unlink()
    assert repo.buscar("stop_reason")[0]["leccion"] == 1
    assert repo.buscar("input_schema") == []
    with pytest.raises(KeyError, match="recargar"):
        repo.leer("Curso API", 2)


def test_buscar_no_vuelve_a_leer_lo_que_no_cambio(repo, monkeypatch):
    leidas = []
    original = notas.leer_texto
    monkeypatch.setattr(notas, "leer_texto", lambda ruta: leidas.append(ruta) or original(ruta))
    primera = repo.buscar("herramienta")
    assert len(leidas) == 3
    assert repo.buscar("herramienta") == primera
    assert len(leidas) == 3


def test_buscar_ve_una_nota_editada_sin_recargar(repo, carpeta):
    assert repo.buscar("novedad") == []
    (carpeta / "Curso API" / "Lección 2 - Herramientas.txt").write_text("Una novedad, otra novedad", encoding="utf-8")
    assert [(r["leccion"], r["puntaje"]) for r in repo.buscar("novedad")] == [(2, 2)]
    assert repo.buscar("input_schema") == []


def test_nombres_con_tildes_separadas_como_en_mac(repo, carpeta):
    import unicodedata
    curso = carpeta / unicodedata.normalize("NFD", "Introducción")
    curso.mkdir()
    (curso / unicodedata.normalize("NFD", "Lección 1 - Búsqueda.txt")).write_text("Hola MCP", encoding="utf-8")
    repo.recargar()
    assert {"curso": "Introducción", "lecciones": 1} in repo.cursos()
    leccion, texto = repo.leer("Introducción", 1)
    assert (leccion.titulo, texto) == ("Búsqueda", "Hola MCP")
