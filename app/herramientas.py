"""Herramientas que Claude puede pedir. Claude decide cuándo usarlas; este código las ejecuta."""
import json

from .notas import RepositorioNotas

HERRAMIENTAS = [
    {
        "name": "listar_cursos",
        "description": (
            "Lista los cursos disponibles en los apuntes del usuario y cuántas lecciones tiene cada uno. "
            "Úsala cuando no sepas en qué curso buscar o el usuario pregunte qué cursos hay."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": [], "additionalProperties": False},
        "strict": True,
    },
    {
        "name": "listar_lecciones",
        "description": (
            "Lista las lecciones (número y título) de un curso. El nombre del curso debe ser exactamente "
            "uno de los que devuelve listar_cursos."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"curso": {"type": "string", "description": "Nombre exacto del curso"}},
            "required": ["curso"],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "name": "buscar_notas",
        "description": (
            "Busca por palabras clave en los apuntes y devuelve las lecciones más relevantes con un extracto. "
            "Úsala primero para encontrar dónde se habla de un tema; luego lee la lección con leer_leccion. "
            "Usa palabras clave concretas (ej. 'stop_reason tool_use'), no frases largas."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "consulta": {"type": "string", "description": "Palabras clave a buscar"},
                "curso": {
                    "type": "string",
                    "description": "Limitar a un curso (nombre exacto) o cadena vacía para buscar en todos",
                },
            },
            "required": ["consulta", "curso"],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "name": "leer_leccion",
        "description": "Devuelve el texto completo de una lección de un curso. Úsala para citar o explicar con detalle.",
        "input_schema": {
            "type": "object",
            "properties": {
                "curso": {"type": "string", "description": "Nombre exacto del curso"},
                "numero": {"type": "integer", "description": "Número de la lección"},
            },
            "required": ["curso", "numero"],
            "additionalProperties": False,
        },
        "strict": True,
    },
]


class ErrorHerramienta(Exception):
    """Error que se devuelve a Claude como tool_result con is_error=True."""


def ejecutar(repo: RepositorioNotas, nombre: str, entrada: dict) -> str:
    try:
        if nombre == "listar_cursos":
            return json.dumps(repo.cursos(), ensure_ascii=False)
        if nombre == "listar_lecciones":
            lecciones = repo.lecciones(_texto(entrada, "curso"))
            return json.dumps([{"numero": l.numero, "titulo": l.titulo} for l in lecciones], ensure_ascii=False)
        if nombre == "buscar_notas":
            curso = entrada.get("curso") or None
            resultados = repo.buscar(_texto(entrada, "consulta"), curso)
            return json.dumps(resultados, ensure_ascii=False) if resultados else "Sin resultados. Prueba otras palabras."
        if nombre == "leer_leccion":
            numero = entrada.get("numero")
            if not isinstance(numero, int):
                raise ErrorHerramienta("'numero' debe ser un entero")
            leccion, texto = repo.leer(_texto(entrada, "curso"), numero)
            return f"[{leccion.curso} — Lección {leccion.numero}: {leccion.titulo}]\n\n{texto}"
    except KeyError as e:
        raise ErrorHerramienta(str(e.args[0])) from e
    raise ErrorHerramienta(f"Herramienta desconocida: {nombre}")


def _texto(entrada: dict, campo: str) -> str:
    valor = entrada.get(campo)
    if not isinstance(valor, str) or not valor.strip():
        raise ErrorHerramienta(f"'{campo}' es obligatorio y debe ser texto")
    return valor
