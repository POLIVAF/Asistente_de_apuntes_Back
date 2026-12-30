"""Lectura de los apuntes: cada carpeta de curso tiene archivos "Lección N - Título.txt"."""
import logging
import re
import unicodedata
from collections import Counter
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


def leer_texto(ruta: Path) -> str:
    """Lee una nota en UTF-8 o, si no lo es, en la codificación antigua de Windows (Bloc de notas, ANSI)."""
    datos = ruta.read_bytes()
    try:
        texto = datos.decode("utf-8")
    except UnicodeDecodeError:
        texto = datos.decode("cp1252", errors="replace")
    return texto.replace("\r\n", "\n").replace("\r", "\n")


class RepositorioNotas:
    """Carga el índice de lecciones desde disco. El contenido se lee al pedirlo y la búsqueda lo recuerda."""

    def __init__(self, carpeta: Path):
        self.carpeta = carpeta
        self._lecciones: dict[str, list[Leccion]] = {}
        self._leidas: dict[Path, tuple[tuple[int, int], str, Counter[str]]] = {}
        self.recargar()

    def recargar(self) -> None:
        cursos: dict[str, list[Leccion]] = {}
        if self.carpeta.is_dir():
            for sub in sorted(self.carpeta.iterdir()):
                if not sub.is_dir():
                    continue
                # Mac guarda las tildes separadas de la letra (NFD): los nombres se unifican antes de comparar.
                curso = unicodedata.normalize("NFC", sub.name)
                lecciones = []
                for archivo in sub.iterdir():
                    m = PATRON_LECCION.match(unicodedata.normalize("NFC", archivo.name))
                    if m:
                        lecciones.append(Leccion(curso, int(m.group(1)), m.group(2), archivo))
                if lecciones:
                    cursos[curso] = sorted(lecciones, key=lambda l: l.numero)
        self._lecciones = cursos
        self._leidas = {}

    def cursos(self) -> list[dict]:
        return [{"curso": c, "lecciones": len(ls)} for c, ls in self._lecciones.items()]

    def lecciones(self, curso: str) -> list[Leccion]:
        if curso not in self._lecciones:
            raise KeyError(f"No existe el curso {curso!r}")
        return self._lecciones[curso]

    def leer(self, curso: str, numero: int) -> tuple[Leccion, str]:
        for leccion in self.lecciones(curso):
            if leccion.numero == numero:
                try:
                    return leccion, leer_texto(leccion.ruta)
                except FileNotFoundError as e:
                    raise KeyError(f"El archivo de la lección {numero} de {curso!r} ya no existe; "
                                   "usa /recargar para actualizar la lista") from e
        raise KeyError(f"El curso {curso!r} no tiene la lección {numero}")

    def _texto_y_palabras(self, ruta: Path) -> tuple[str, Counter[str]]:
        """Texto de la nota y cuántas veces sale cada palabra. Solo vuelve a leerla si el archivo cambió."""
        datos = ruta.stat()
        version = (datos.st_mtime_ns, datos.st_size)
        leida = self._leidas.get(ruta)
        if leida is None or leida[0] != version:
            texto = leer_texto(ruta)
            leida = self._leidas[ruta] = (version, texto, Counter(palabras(texto)))
        return leida[1], leida[2]

    def buscar(self, consulta: str, curso: str | None = None, limite: int = 8) -> list[dict]:
        """Búsqueda por palabras clave (el título pesa el triple). La etapa 3 la reemplaza por RAG."""
        terminos = set(palabras(consulta))
        if not terminos:
            return []
        cursos = [curso] if curso else list(self._lecciones)
        resultados = []
        for c in cursos:
            for leccion in self.lecciones(c):
                try:
                    texto, cuerpo = self._texto_y_palabras(leccion.ruta)
                except OSError as e:  # borrado o bloqueado: se busca en el resto
                    logging.warning("No se pudo leer %s: %s", leccion.ruta, e)
                    continue
                titulo = set(palabras(leccion.titulo))
                puntaje = sum(cuerpo[t] for t in terminos) + 3 * len(terminos & titulo)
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
