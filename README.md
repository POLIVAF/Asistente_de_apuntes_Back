# Asistente de apuntes — Back

Backend que responde preguntas sobre los apuntes de los cursos (las carpetas de `curso claude`) usando Claude. Es el programa de práctica de los cursos de API, Platform y MCP (ver `../wiki/practicas.md` y `../wiki/adr/ADR-002-stack-asistente-de-apuntes.md`).

**Etapa 1 (actual):** bucle de agente propio con 4 herramientas sobre las notas. Sin base de datos.

## Estructura

| Archivo | Qué hace | Curso / lección |
|---|---|---|
| `app/config.py` | Lee la configuración de `.env.local` | Tu primera llamada a la API |
| `app/notas.py` | Índice de cursos y lecciones, lectura y búsqueda por palabras clave | — |
| `app/herramientas.py` | Definición (JSON Schema, `strict`) y ejecución de las herramientas | ¿Qué es el uso de herramientas? |
| `app/agente.py` | Bucle del agente: `tool_use` → ejecutar → `tool_result` → repetir | El bucle del agente explicado |
| `app/main.py` | API web con FastAPI | — |
| `tests/` | Pruebas con un cliente falso de Claude (no gastan créditos) | — |

Herramientas que Claude puede pedir: `listar_cursos`, `listar_lecciones`, `buscar_notas`, `leer_leccion`.

## Puesta en marcha

1. Requisitos: Python 3.12+ y [uv](https://docs.astral.sh/uv/).
2. Credenciales (una de las dos):
   - `ant auth login` (recomendado: inicias sesión en el navegador con tu cuenta de Claude Console, sin clave).
   - O copia `.env.example` como `.env.local` y pon `ANTHROPIC_API_KEY=...`.
3. Instalar y levantar:

```powershell
uv sync
```

```powershell
uv run uvicorn app.main:app --reload --reload-dir app --port 8000
```

> `--reload-dir app` es necesario: sin él, el recargador vigila también `.venv` y en Windows el servidor no termina de arrancar.
> En Claude Code (app de escritorio) también se puede levantar con la configuración `asistente-back` de `.claude/launch.json`.

4. Abre http://localhost:8000/docs para probar los endpoints.

**Desde Visual Studio (Abrir carpeta):** la configuración de inicio está en `.vs/launch.vs.json` y usa `run.py` con el Python de `.venv`. Elige **"Back (puerto 8000)"** en la lista de elementos de inicio y pulsa ▶. Si no aparece, haz clic derecho en `run.py` → **Establecer como elemento de inicio**. Antes debe existir `.venv` (`uv sync`).

**Sin procesos colgados:** `run.py` usa `arranque.py` (con `psutil`, dependencia de desarrollo). Al arrancar, si el puerto 8000 lo ocupa un back anterior de esta carpeta que quedó abierto, lo cierra; si lo ocupa otro programa, no lo toca y avisa. Mientras corre, si se cierra el programa que lo inició (Visual Studio, la terminal), el back se cierra solo. `/salud` informa `version_api` para que el front avise si quedó corriendo una versión anterior.

> Si Claude Code te avisa que su `/login` está por vencer o venció, ejecuta `/login` antes de seguir: si no, Claude Code puede pasar a usar la sesión de `ant auth login`, que factura en tu organización de Console.

## Endpoints

| Método | Ruta | Descripción | Costo |
|---|---|---|---|
| GET | `/salud` | Estado, cantidad de cursos, modelo y esfuerzo | Gratis |
| GET | `/cursos` | Cursos y número de lecciones | Gratis |
| GET | `/cursos/{curso}/lecciones` | Lecciones de un curso | Gratis |
| GET | `/cursos/{curso}/lecciones/{n}` | Texto de una lección | Gratis |
| GET | `/buscar?q=...&curso=...` | Búsqueda por palabras clave | Gratis |
| POST | `/recargar` | Relee las carpetas tras agregar notas | Gratis |
| POST | `/preguntar` | `{"pregunta": "...", "conversacion_id": null}` → respuesta con citas | **Usa créditos de la API** |
| POST | `/preguntar/en-vivo` | Igual, pero responde en vivo (Server-Sent Events): `inicio`, `paso`, `texto`, `herramienta`, `fin` o `error` | **Usa créditos de la API**; lo usa el chat del front |

Para seguir una conversación, envía el `conversacion_id` que devolvió la respuesta anterior. Las conversaciones viven en memoria y se pierden al reiniciar.

## Configuración (`.env.local`)

| Variable | Por defecto | Para qué |
|---|---|---|
| `ASISTENTE_MODELO` | `claude-opus-5-5` | Modelo. Para gastar menos: `claude-sonnet-5-5` o `claude-haiku-5-5` |
| `ASISTENTE_ESFUERZO` | `medium` | `low` a `max`: cuánto piensa el modelo |
| `ASISTENTE_MAX_TOKENS` | `16000` | Tope de largo de cada respuesta |
| `ASISTENTE_MAX_PASOS` | `10` | Máximo de vueltas del bucle por pregunta |
| `ASISTENTE_CARPETA_NOTAS` | carpeta `curso claude` | Dónde están los apuntes |

Detalles de la llamada a Claude: caché de prompts automática (`cache_control`) para reutilizar system + herramientas entre pasos, y fallback del lado del servidor (`fallbacks: "default"`, beta `server-side-fallback-2026-07-01`): si el modelo rechaza una solicitud por sus filtros de seguridad, la API la reintenta en otro modelo.

## Seguridad
- Solo escucha en `127.0.0.1`: nadie de la red puede conectarse.
- `TrustedHostMiddleware` acepta solo `Host: localhost` o `127.0.0.1` (protege de *DNS rebinding*: una web maliciosa no puede usar tu back para gastar créditos).
- Preguntas de hasta 4.000 caracteres, máximo 10 pasos por pregunta y como mucho 100 conversaciones en memoria (`MAX_CONVERSACIONES`).
- Herramientas solo de lectura y rutas tomadas del índice de cursos (sin *path traversal*). La clave va en `.env.local`, fuera de git.
- No tiene usuarios ni límite de peticiones: **no publicarlo en internet** tal como está.

## Pruebas

```powershell
uv run pytest -q
```

En GitHub corren solas en cada push a `main` y en cada pull request (`.github/workflows/pruebas.yml`).

## Próximas etapas
2. Evaluación de prompts (20-30 preguntas con respuesta esperada).
3. RAG con embeddings + BM25 y caché → **necesita BD** (SQLite o PostgreSQL con pgvector, a decidir).
4. Servidor MCP con los apuntes como recursos.
5. Comparar con Claude Managed Agents.
