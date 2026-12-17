# Portfolio Python Financiero

**[English version](README.md)**

Portfolio de pequeñas aplicaciones Python tipadas inspiradas en problemas operativos de contabilidad, procesamiento de pagos e integración de APIs. Cada proyecto usa una disposición `src/`, tipado estático estricto, pruebas automatizadas con umbral de cobertura, datos ficticios de ejemplo, scripts de compilación y ejecución, y documentación técnica en español e inglés.

## Proyectos

| Proyecto | Objetivo | Aspectos destacados | Documentación |
|---|---|---|---|
| FINLEDGER | Núcleo de contabilidad por partida doble | Solo biblioteca estándar, persistencia SQLite, importación CSV idempotente con informe de rechazos, balance de sumas y saldos, extractos, verificación de integridad, CLI | [ES](FINLEDGER/README.md) · [EN](FINLEDGER/README.en.md) |
| HOOKRELAY | Entrega fiable de webhooks | FastAPI + Pydantic v2, ingestión con `Idempotency-Key`, firmas HMAC-SHA256, backoff exponencial con `Retry-After`, replay de carta muerta, worker y CLI, `Dockerfile` | [ES](HOOKRELAY/README.md) · [EN](HOOKRELAY/README.en.md) |
| SPECGUARD | Detector de cambios incompatibles en OpenAPI 3.x | Click + PyYAML, resolución de `$ref`/`allOf` locales, diff direccional de esquemas, informes texto/Markdown/JSON, códigos de salida para CI | [ES](SPECGUARD/README.md) · [EN](SPECGUARD/README.en.md) |

Cada directorio de aplicación incluye su propio `README.md` (español), `README.en.md` (inglés), `CHANGELOG.md`, `docs/` (funcionamiento y arquitectura o reglas), `tests/casos_prueba.md` (catálogo de casos de prueba), `data/`, `output/`, `build.sh`, `check.sh`, `run.sh` y un `Makefile`.

## Requisitos

- Python 3.11 o superior (verificado localmente con Python 3.12.10 en Windows usando Git Bash).
- Bash para los scripts de shell.
- `make` es opcional: los scripts funcionan sin él.

Las dependencias de ejecución se instalan por proyecto: FINLEDGER usa solo la biblioteca estándar; HOOKRELAY usa FastAPI, Uvicorn, httpx, Pydantic y Click; y SPECGUARD usa Click y PyYAML. Las dependencias de desarrollo (`pytest`, `pytest-cov`, `ruff`, `mypy` y `types-PyYAML` para SPECGUARD) están declaradas en cada `pyproject.toml` bajo el extra `dev`.

## Compilación y pruebas

Desde la raíz del repositorio:

```bash
./build-all.sh
```

El script reutiliza o crea un `.venv` en la raíz, instala cada aplicación en modo editable con su extra `dev` y después ejecuta `build.sh` y `check.sh` en cada directorio de proyecto con el intérprete de ese entorno virtual. Define `PYTHON` para elegir el intérprete base con el que se crea `.venv` cuando aún no existe.

Para trabajar con un solo proyecto:

```bash
cd FINLEDGER
python -m pip install -e ".[dev]"
./build.sh
./run.sh
./check.sh
```

Cada `check.sh` ejecuta `ruff check`, `ruff format --check`, `mypy --strict` y `pytest` con una cobertura mínima del 85 %. Cada proyecto expone además `make build`, `make run`, `make test`, `make check`, `make lint`, `make format`, `make typecheck` y `make clean`. Las rutas de los scripts son relativas al directorio del proyecto, por lo que deben ejecutarse desde ese directorio o mediante los scripts incluidos.

Las ejecuciones de ejemplo de `./run.sh` son intencionadamente propias de cada dominio:

- FINLEDGER termina con código `4` porque el CSV de ejemplo contiene filas rechazadas (es el resultado esperado).
- HOOKRELAY ejecuta una demo autónoma con receptor loopback que falla una vez con `503`, reintenta, entrega con `200` y verifica la firma HMAC; termina con código `0`.
- SPECGUARD escribe un informe Markdown y termina con código `4` porque la revisión de ejemplo de la API introduce cambios breaking (es el resultado esperado).

## Verificación local

Los tres proyectos se compilaron y comprobaron localmente con Python 3.12.10 en Windows (Git Bash):

| Proyecto | Pruebas superadas | Cobertura | Puertas de calidad |
|---|---:|---:|---|
| FINLEDGER | 52 | 93,00 % | `ruff check`, `ruff format --check`, `mypy --strict`, `pytest` |
| HOOKRELAY | 140 | 97,78 % | `ruff check`, `ruff format --check`, `mypy --strict`, `pytest` |
| SPECGUARD | 80 | 97,23 % | `ruff check`, `ruff format --check`, `mypy --strict`, `pytest` |

No se declara nada sobre otras plataformas, versiones de Python ni entornos de producción.

## GitHub Actions

Hay workflows dedicados que ejecutan la compilación y las puertas de calidad en Ubuntu con Python 3.11 y 3.12 cuando cambia una aplicación o su workflow:

- `.github/workflows/finledger-ci.yml` — FINLEDGER
- `.github/workflows/hookrelay-ci.yml` — HOOKRELAY
- `.github/workflows/specguard-ci.yml` — SPECGUARD

## Notas de plataforma

- Los scripts usan `PYTHON` si está definida y, si no, recurren a `python3` o `python` del `PATH`.
- El repositorio incluye un `Dockerfile` para HOOKRELAY, pero Docker no estaba disponible en el entorno de verificación local, por lo que la imagen no se ha construido ni ejecutado localmente.
- SQLite se usa como almacenamiento local en fichero; el acceso simultáneo de la API y el worker se apoya en el modo WAL, `busy_timeout` y transacciones breves `BEGIN IMMEDIATE`, no en un servidor de base de datos.

## Aviso

Todos los datos, URLs, cuentas, importes y contratos de API de ejemplo son ficticios. Estos proyectos son demostraciones educativas para portfolio, no sistemas contables, de pagos, de webhooks o de gobierno de APIs listos para producción. Consulta las limitaciones conocidas de cada proyecto antes de utilizarlo.

## Contribuir

Consulta [CONTRIBUTING.md](CONTRIBUTING.md).

## Licencia

MIT. Consulta [LICENSE](LICENSE).
