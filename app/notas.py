"""Lectura de los apuntes: cada carpeta de curso tiene archivos "Lección N - Título.txt"."""
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

PATRON_LECCION = re.compile(r"^Lección (\d+) - (.+)\.txt$")


@dataclass(frozen=True)
class Leccion:
    curso: str
    numero: int
    titulo: str
    ruta: Path

    @property
    def id(self) -> str:
        return f"{self.curso}#{self.numero}"


def normalizar(texto: str) -> str:
    """Minúsculas y sin tildes, para buscar 'leccion' y encontrar 'Lección'."""
    sin_tildes = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return sin_tildes.lower()


def palabras(texto: str) -> list[str]:
    return [p for p in re.findall(r"[a-z0-9_]+", normalizar(texto)) if len(p) > 2]


class RepositorioNotas:
    """Carga el índice de lecciones desde disco. El contenido se lee al pedirlo."""

    def __init__(self, carpeta: Path):
        self.carpeta = carpeta
        self._lecciones: dict[str, list[Leccion]] = {}
        self.recargar()

    def recargar(self) -> None:
        cursos: dict[str, list[Leccion]] = {}
        if self.carpeta.is_dir():
            for sub in sorted(self.carpeta.iterdir()):
                if not sub.is_dir():
                    continue
                lecciones = []
                for archivo in sub.iterdir():
                    m = PATRON_LECCION.match(archivo.name)
                    if m:
                        lecciones.append(Leccion(sub.name, int(m.group(1)), m.group(2), archivo))
                if lecciones:
                    cursos[sub.name] = sorted(lecciones, key=lambda l: l.numero)
        self._lecciones = cursos

    def cursos(self) -> list[dict]:
        return [{"curso": c, "lecciones": len(ls)} for c, ls in self._lecciones.items()]

    def lecciones(self, curso: str) -> list[Leccion]:
        if curso not in self._lecciones:
            raise KeyError(f"No existe el curso {curso!r}")
        return self._lecciones[curso]

    def leer(self, curso: str, numero: int) -> tuple[Leccion, str]:
        for leccion in self.lecciones(curso):
            if leccion.numero == numero:
                return leccion, leccion.ruta.read_text(encoding="utf-8")
        raise KeyError(f"El curso {curso!r} no tiene la lección {numero}")

    def buscar(self, consulta: str, curso: str | None = None, limite: int = 8) -> list[dict]:
        """Búsqueda por palabras clave (el título pesa el triple). La etapa 3 la reemplaza por RAG."""
        terminos = set(palabras(consulta))
        if not terminos:
            return []
        cursos = [curso] if curso else list(self._lecciones)
        resultados = []
        for c in cursos:
            for leccion in self.lecciones(c):
                texto = leccion.ruta.read_text(encoding="utf-8")
                cuerpo = palabras(texto)
                titulo = set(palabras(leccion.titulo))
                puntaje = sum(cuerpo.count(t) for t in terminos) + 3 * len(terminos & titulo)
                if puntaje:
                    resultados.append((puntaje, leccion, texto))
        resultados.sort(key=lambda r: (-r[0], r[1].curso, r[1].numero))
        return [
            {
                "curso": l.curso,
                "leccion": l.numero,
                "titulo": l.titulo,
                "puntaje": p,
                "extracto": _extracto(texto, terminos),
            }
            for p, l, texto in resultados[:limite]
        ]


def _extracto(texto: str, terminos: set[str], ancho: int = 220) -> str:
    """Devuelve un trozo del texto alrededor de la primera coincidencia."""
    plano = " ".join(texto.split())
    normal = normalizar(plano)
    posiciones = [normal.find(t) for t in terminos if normal.find(t) >= 0]
    inicio = max(min(posiciones) - 60, 0) if posiciones else 0
    return plano[inicio : inicio + ancho]
