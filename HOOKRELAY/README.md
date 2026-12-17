# HOOKRELAY

**[Read this documentation in English](README.en.md)**

**Servicio de entrega de webhooks con FastAPI, firmas HMAC, ingestión idempotente, reintentos con backoff y replay de carta muerta**

HOOKRELAY recibe eventos por HTTP, los reparte entre los endpoints suscritos y los entrega como webhooks firmados. Cada entrega se persiste en SQLite con su historial de intentos; un worker independiente aplica reintentos exponenciales (respetando `Retry-After`), marca como `DEAD` las entregas agotadas o rechazadas y permite reenviarlas manualmente.

> Proyecto educativo de portfolio. Usa datos ficticios, no incluye autenticación, alta disponibilidad ni garantías de entrega exactamente una vez, y no es un servicio gestionado de webhooks de producción.

## Funcionalidad

- API HTTP con FastAPI, Pydantic v2 y esquema OpenAPI automático (`/docs`, `/openapi.json`).
- Registro de endpoints con URL HTTP(S) validada, descripción opcional y suscripción por lista de tipos de evento o `null` para todos.
- Secreto de firma `whsec_<64 hex>` generado con `secrets.token_hex(32)` y devuelto **una sola vez** en la creación del endpoint; las consultas posteriores nunca lo incluyen.
- Ingestión de eventos con `Idempotency-Key` opcional: `201` en la primera inserción, `200` con `replayed: true` si se repite la misma clave y el mismo tipo y datos canónicos, `409 IDEMPOTENCY_KEY_REUSED` si la clave se reutiliza con otro tipo o carga útil.
- Fan-out transaccional en el mismo instante de la ingestión: una entrega `PENDING` por cada endpoint activo que coincida con el tipo de evento.
- Firma HMAC-SHA256 sobre `timestamp.body` con cabecera `X-HookRelay-Signature: t=<unix>,v1=<hex>` y ayuda `verify_signature` con ventana de tolerancia (300 s por defecto) y comparación en tiempo constante.
- Worker con reclamo de entregas vencidas mediante lease, reintentos con backoff exponencial `base * 2^(n-1)` limitado por `max_backoff_seconds`, prioridad de `Retry-After` (segundos o fecha HTTP) y historial de intentos por entrega.
- Dead-letter: los errores de red, `408`, `425`, `429` y `5xx` se reintentan mientras queden intentos; los demás códigos (incluidos `3xx` y otros `4xx`) y el agotamiento de intentos dejan la entrega en `DEAD`.
- Replay manual de entregas `DEAD` mediante `POST /deliveries/{id}/replay`, reiniciando el contador de intentos y conservando el historial.
- CLI con `serve`, `worker` y `demo`; `demo` levanta un receptor local que falla con `503` en el primer intento y devuelve `200` en el segundo, y verifica la firma recibida.
- Persistencia SQLite en modo WAL con claves foráneas, transacciones `BEGIN IMMEDIATE` y versión de esquema.
- `Dockerfile` sobre `python:3.12-slim` con usuario sin privilegios y `HEALTHCHECK` (no verificado localmente; ver [Límites conocidos](#límites-conocidos)).

## Requisitos y ejecución

Requiere Python 3.11 o superior y Bash para los scripts. Dependencias de ejecución: `fastapi`, `uvicorn`, `httpx`, `pydantic` y `click`. Desde este directorio:

```bash
python -m pip install -e ".[dev]"
./build.sh
./run.sh
./check.sh
```

- `./build.sh` comprueba la versión de Python, importa FastAPI/httpx/Pydantic/Uvicorn y compila `src` y `tests`.
- `./check.sh` ejecuta `ruff check`, `ruff format --check`, `mypy --strict` y `pytest` con cobertura mínima del 85 %.
- `./run.sh` no necesita instalación: añade `src/` a `PYTHONPATH`, recrea `output/demo.db` y ejecuta `python -m hookrelay demo --db output/demo.db`. Usa `PYTHON` si está definida (por ejemplo, el intérprete de un entorno virtual).

Objetivos de `Makefile`:

```bash
make build
make run
make test
make check
make lint
make format
make typecheck
make clean
```

## Inicio rápido

### Demo autónoma

```bash
python -m hookrelay demo
# o con una base concreta (se elimina si existe):
python -m hookrelay demo --db output/demo.db
```

La demo usa un receptor loopback en `127.0.0.1` con puerto efímero y datos ficticios de una factura (`invoice.paid`, `INV-1001`, `450000` céntimos, `EUR`). Salida esperada:

1. Registro del endpoint suscrito a `invoice.paid`; se muestra el secreto una vez.
2. Ingestión del evento con `Idempotency-Key: demo-invoice-1001`; se crea 1 entrega.
3. Repetición con la misma clave: `replayed=True`, mismo evento y 0 entregas nuevas.
4. Ingestión de `customer.created` sin suscriptores: 0 entregas.
5. Primera pasada del worker: el receptor responde `503`, la entrega queda `PENDING` con 1 intento y un `next_attempt_at` futuro.
6. Segunda pasada tras la espera: `200`, entrega `DELIVERED` con 2 intentos.
7. El receptor capturó 2 POST; el rastro de intentos es `503/RETRY, 200/DELIVERED` y la firma HMAC verificada es válida.

### Servidor y worker

```bash
# API en http://127.0.0.1:8000 (db: hookrelay.db por defecto)
python -m hookrelay serve --db output/hookrelay.db --host 127.0.0.1 --port 8000

# Worker en otro proceso: procesa entregas vencidas una vez y sale
python -m hookrelay worker --db output/hookrelay.db --once --limit 20

# Worker en bucle (Ctrl+C para terminar)
python -m hookrelay worker --db output/hookrelay.db --poll-seconds 1.0
```

Tras una instalación editable también está disponible el ejecutable `hookrelay`. La API y el worker comparten la misma base SQLite; pueden ejecutarse en procesos separados. `serve` inicia Uvicorn con `log_level="info"`.

### Recorrido con `curl`

```bash
BASE=http://127.0.0.1:8000

# 1. Registrar un endpoint (guardar el secreto devuelto)
curl -s -X POST "$BASE/endpoints" \
  -H 'Content-Type: application/json' \
  -d '{"url":"https://hooks.example.test/invoices","description":"Invoice receiver","event_types":["invoice.paid"]}'

# 2. Ingerir un evento con clave de idempotencia
curl -s -X POST "$BASE/events" \
  -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: demo-invoice-1001' \
  -d '{"type":"invoice.paid","data":{"invoice_id":"INV-1001","amount_minor":450000,"currency":"EUR"}}'

# 3. Repetir la misma petición: 200 con replayed=true
curl -s -X POST "$BASE/events" \
  -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: demo-invoice-1001' \
  -d '{"type":"invoice.paid","data":{"currency":"EUR","amount_minor":450000,"invoice_id":"INV-1001"}}'

# 4. Procesar y consultar
curl -s -X POST "$BASE/deliveries/<delivery_id>/replay"   # solo si está DEAD
curl -s "$BASE/deliveries?status=DEAD"
curl -s "$BASE/deliveries/<delivery_id>"
curl -s "$BASE/health"
```

## API HTTP

Todas las respuestas son JSON salvo `204`. Los errores usan el sobre `{"error": {"code": "...", "message": "..."}}`.

| Método y ruta | Descripción | Respuestas |
|---|---|---|
| `GET /health` | Estado, versión y contadores de entregas. | `200` |
| `POST /endpoints` | Registra un endpoint. Cuerpo `{url, description?, event_types?}`. Devuelve el secreto **solo aquí**. | `201`, `422` |
| `GET /endpoints` | Lista endpoints ordenados por creación (sin secreto). | `200` |
| `GET /endpoints/{id}` | Obtiene un endpoint (sin secreto). | `200`, `404` |
| `DELETE /endpoints/{id}` | Elimina el endpoint y sus entregas e intentos en cascada; conserva los eventos. | `204`, `404` |
| `POST /events` | Ingesta `{type, data?}`; `Idempotency-Key` opcional. Crea entregas para los endpoints activos suscritos. | `201` nuevo, `200` replay, `409` clave reutilizada, `422` |
| `GET /events?limit=20` | Lista eventos del más reciente al más antiguo (`limit` 1–100). | `200`, `422` |
| `GET /events/{id}` | Evento con sus entregas. | `200`, `404` |
| `GET /deliveries?status=&event_id=&limit=50` | Lista entregas por orden de creación (`limit` 1–200); filtros opcionales. | `200`, `422` |
| `GET /deliveries/{id}` | Entrega con `attempt_history` ordenado. | `200`, `404` |
| `POST /deliveries/{id}/replay` | Reencola una entrega `DEAD` desde el intento 1. | `200`, `404`, `409` |

### Detalles de validación y estado

- **Endpoint**: `url` absoluta `http://` o `https://` con host, sin fragmento, puerto válido y hasta 2048 caracteres. `description` se recorta y admite hasta 200 caracteres (por defecto `""`). `event_types` admite `null` (todos los eventos) o una lista no vacía de hasta 50 tipos; se recortan, se validan y se deduplican conservando el orden. Los campos desconocidos se rechazan (`extra="forbid"`).
- **Tipo de evento e `Idempotency-Key`**: 1–80 caracteres `[A-Za-z0-9][A-Za-z0-9_.:-]*`. El tipo de evento se recorta en el servicio.
- **Evento**: `type` obligatorio; `data` es un objeto JSON (por defecto `{}`) con valores finitos. El cuerpo se serializa de forma canónica (claves ordenadas, sin espacios, UTF-8 sin escapar) y se guarda como `data_json`; el hash de idempotencia es SHA-256 de `"<tipo>\n<json canónico>"`.
- **Identificadores**: prefijos `ep_`, `evt_` y `dlv_` seguidos de 24 caracteres hexadecimales. Las marcas de tiempo de la API son ISO-8601 UTC con sufijo `Z` y precisión de segundos.
- **Estados de entrega**: `PENDING`, `DELIVERED`, `DEAD`. Estados de intento: `DELIVERED`, `RETRY`, `DEAD`.
- **Replay**: solo permitido en `DEAD`; cualquier otro estado devuelve `409 DELIVERY_NOT_DEAD`. Reinicia `attempts` a 0, limpia `last_*`/`delivered_at`, programa `next_attempt_at = ahora` e incrementa `replays`. El historial de intentos anterior se conserva y los nuevos intentos vuelven a numerarse desde 1.
- **Códigos de error de dominio**: `INVALID_URL`, `INVALID_DESCRIPTION`, `INVALID_EVENT_TYPE`, `INVALID_EVENT_TYPES`, `INVALID_IDEMPOTENCY_KEY`, `INVALID_PAYLOAD` (`422`); `ENDPOINT_NOT_FOUND`, `EVENT_NOT_FOUND`, `DELIVERY_NOT_FOUND` (`404`); `IDEMPOTENCY_KEY_REUSED`, `DELIVERY_NOT_DEAD` (`409`); errores de almacenamiento (`500`). Los errores de validación de FastAPI/Pydantic usan `VALIDATION_ERROR` (`422`) con la localización del primer error en el mensaje. Las rutas inexistentes devuelven `NOT_FOUND` (`404`) y los métodos no permitidos `HTTP_ERROR` (`405`).
- **Borrado de endpoint**: las entregas y sus intentos se eliminan por `ON DELETE CASCADE`; los eventos permanecen consultables sin entregas.

## Contrato del webhook

Cada intento envía un `POST` a la URL del endpoint (sin seguir redirecciones) con el cuerpo igual al `data_json` canónico del evento y estas cabeceras:

| Cabecera | Valor |
|---|---|
| `Content-Type` | `application/json` |
| `User-Agent` | `HookRelay/1.0.0` |
| `X-HookRelay-Event` | `evt_...` |
| `X-HookRelay-Event-Type` | Tipo del evento, por ejemplo `invoice.paid` |
| `X-HookRelay-Delivery` | `dlv_...` |
| `X-HookRelay-Attempt` | Número de intento desde el último encolado o replay (empieza en `1`) |
| `X-HookRelay-Timestamp` | Marca UNIX en segundos usada para firmar |
| `X-HookRelay-Signature` | `t=<timestamp>,v1=<hex>` |

La firma es HMAC-SHA256 con el secreto del endpoint como clave sobre los bytes `f"{timestamp}.".encode("ascii") + body`. El cuerpo firmado es **solo** el objeto `data` serializado de forma canónica, no un envoltorio con el evento. Se recalcula en cada intento con la marca de tiempo de ese intento.

Verificación en el receptor:

```python
from hookrelay import verify_signature

# En un manejador real, leer el cuerpo crudo (bytes) y la cabecera X-HookRelay-Signature.
is_valid = verify_signature(secret, raw_body, signature_header)  # tolerancia 300 s
```

`verify_signature` acepta una o varias entradas `v1=` separadas por comas, exige `t` entero y alguna `v1`, compara con `hmac.compare_digest` y rechaza marcas fuera de la ventana `tolerance_seconds` (usar `None` solo para depuración). `sign_payload(secret, body, timestamp)` y `generate_secret()` están exportados en el paquete `hookrelay`.

## Reintentos, backoff y carta muerta

El worker reclama entregas `PENDING` con `next_attempt_at <= ahora` (ordenadas por `next_attempt_at`, `created_at` y `rowid`) y las arrienda durante `lease_seconds` (60 s por defecto) para que otro worker no las tome a la vez. Para cada entrega:

| Resultado del intento | Siguiente estado |
|---|---|
| `2xx` | `DELIVERED`; `delivered_at = attempted_at`; sin próximo intento. |
| Error de red o `408`, `425`, `429`, `5xx` con intentos restantes | `PENDING` con `RETRY`; `next_attempt_at = ahora + retardo`. |
| Error de red o reintentable sin intentos restantes | `DEAD` con `DEAD`. |
| `3xx` u otro `4xx` (incluidos `400`, `401`, `403`, `404`, `422`) | `DEAD` inmediato con `DEAD`. |

- **Backoff**: `retardo = base_backoff_seconds * 2^(intento - 1)` (el exponente se limita a 30) y se recorta a `[0, max_backoff_seconds]`.
- **`Retry-After`**: si existe en una respuesta reintentable, tiene prioridad sobre el backoff. Se acepta un número finito de segundos o una fecha HTTP (`parsedate_to_datetime`, tratada como UTC si no trae zona) y también se recorta a `max_backoff_seconds`; si no se puede interpretar, se usa el backoff.
- **Intentos**: `max_attempts` se fija por entrega en el momento de la ingestión. El intento número `max_attempts` es terminal si falla de forma reintentable.
- **Historial**: cada intento guarda número, instante, duración en milisegundos, resultado, código HTTP (o `null`), cuerpo de respuesta truncado a `max_response_body_chars` caracteres, error (mensaje de red truncado a 500 caracteres o `HTTP <código>`) y `next_attempt_at`. La inserción del intento y la actualización de la entrega son atómicas.
- **Resiliencia**: si el evento o el endpoint de una entrega desaparecen antes de procesarla, el worker omite la entrega; si la entrega desaparece antes de registrar el intento, el intento no se persiste. Los errores de transporte se capturan y se convierten en intentos fallidos.

## CLI

```text
hookrelay [--version] [--help]
hookrelay serve [--db PATH] [--host HOST] [--port PORT]
hookrelay worker [--db PATH] [--once] [--limit N] [--poll-seconds S]
hookrelay demo [--db PATH]
```

| Orden | Opciones | Comportamiento |
|---|---|---|
| `serve` | `--db` (anula `HOOKRELAY_DB`), `--host` (por defecto `127.0.0.1`), `--port` (0–65535, por defecto 8000) | Inicializa la base, crea la app FastAPI y ejecuta Uvicorn. |
| `worker` | `--db`, `--once`, `--limit` (1–500, por defecto 20), `--poll-seconds` (por defecto `HOOKRELAY_POLL_SECONDS`) | Con `--once` procesa las entregas vencidas y muestra `Processed N deliveries: delivered=X, retrying=Y, dead=Z`. Sin `--once` repite el ciclo y duerme `poll_seconds` cuando no procesa nada; `Ctrl+C` imprime `Worker stopped.` y termina con `0`. Un `poll_seconds` no positivo es error fatal. |
| `demo` | `--db` | Ejecuta la demo con receptor loopback. Sin `--db` usa un directorio temporal; con `--db` elimina el fichero existente y crea el directorio padre si falta. |

Códigos de salida: `0` éxito, `12` error fatal (`HookRelayError`, `ValueError`, `OSError`, `sqlite3.Error`; en `demo` también `RuntimeError`), `2` error de uso de Click. Los errores fatales se escriben en `stderr` como `error: mensaje`.

## Configuración

`Settings.from_env()` lee variables `HOOKRELAY_*`; los valores se recortan y se validan al arrancar. Un valor inválido lanza `ValueError`, que en `serve`/`worker` supone código `12`. Los valores no textuales en un mapeo de entorno se ignoran y usan el valor por defecto.

| Variable | Tipo / mínimo | Por defecto | Uso |
|---|---|---|---|
| `HOOKRELAY_DB` | ruta no vacía | `hookrelay.db` | Fichero SQLite (un valor vacío o solo espacios vuelve al valor por defecto). |
| `HOOKRELAY_MAX_ATTEMPTS` | entero ≥ 1 | `5` | Intentos máximos por entrega en el momento de la ingestión. |
| `HOOKRELAY_BASE_BACKOFF_SECONDS` | número finito ≥ 0 | `2.0` | Base del backoff exponencial. |
| `HOOKRELAY_MAX_BACKOFF_SECONDS` | número finito ≥ 0 | `300.0` | Tope superior de cualquier retardo. |
| `HOOKRELAY_TIMEOUT_SECONDS` | número finito ≥ 0.05 | `5.0` | Tiempo máximo de cada POST. |
| `HOOKRELAY_MAX_RESPONSE_BODY_CHARS` | entero ≥ 0 | `512` | Caracteres del cuerpo de respuesta guardados (`0` desactiva la captura). |
| `HOOKRELAY_POLL_SECONDS` | número finito ≥ 0.01 | `1.0` | Intervalo de espera del worker en bucle. |

## Docker

`Dockerfile` construye una imagen `python:3.12-slim` que instala el paquete, crea el usuario `hookrelay` (uid 10001), usa `/data/hookrelay.db` por defecto (`HOOKRELAY_DB`), expone el puerto `8000`, declara el volumen `/data` y comprueba `/health` cada 30 s. El comando por defecto es `hookrelay serve --host 0.0.0.0 --port 8000`; el worker puede ejecutarse con la misma imagen y el volumen compartido:

```bash
docker build -t hookrelay .
docker run --rm -p 8000:8000 -v hookrelay-data:/data hookrelay
docker run --rm -v hookrelay-data:/data hookrelay hookrelay worker --once
```

`Dockerfile` y `.dockerignore` se incluyen como material del proyecto, pero **no se han construido ni ejecutado en este entorno** porque Docker no está disponible localmente.

## Datos de ejemplo

- `data/sample_events.json`: tres eventos ficticios (`invoice.paid` × 2 y `customer.created`) con `type`, `idempotency_key` y `data`, pensados para pruebas manuales contra `POST /events`. La CLI no tiene orden de importación: el campo `idempotency_key` debe enviarse como cabecera `Idempotency-Key` y el resto como cuerpo `{type, data}`. La demo integrada usa sus propios datos (`INV-1001`).
- `output/`: destino de la base de datos de `./run.sh`.

## Estructura

- `src/hookrelay/app.py`: fábrica de FastAPI, rutas, manejo de errores y sobre de error.
- `src/hookrelay/service.py`: validaciones, endpoints, ingestión idempotente, fan-out, entregas, replay y reclamo de trabajos.
- `src/hookrelay/repository.py`: todo el SQL y los mapeos de filas.
- `src/hookrelay/db.py`: conexión SQLite (WAL, claves foráneas, `busy_timeout`), esquema versionado y transacciones.
- `src/hookrelay/security.py`: generación de secretos, firma y verificación HMAC-SHA256.
- `src/hookrelay/delivery.py`: construcción de la petición firmada, envío HTTP, `Retry-After` y cálculo del backoff.
- `src/hookrelay/worker.py`: worker de entregas (`run_once`, `run_forever`).
- `src/hookrelay/config.py`: `Settings` y lectura de entorno.
- `src/hookrelay/models.py`: registros inmutables, enums y formato de fechas.
- `src/hookrelay/schemas.py`: modelos Pydantic de entrada y salida.
- `src/hookrelay/errors.py`: jerarquía de errores con código y estado HTTP.
- `src/hookrelay/cli.py`: CLI Click (`serve`, `worker`, `demo`).
- `src/hookrelay/demo.py` y `demo_receiver.py`: demo loopback y receptor local.
- `data/sample_events.json`: eventos ficticios para pruebas manuales.
- `tests/`: seguridad, configuración y entrega, servicio/repositorio, worker, API y CLI/demo.
- `tests/casos_prueba.md`: catálogo de casos (español).
- `docs/funcionamiento.md`: reglas, estados, firma y reintentos (español).
- `docs/arquitectura.md`: capas, persistencia, concurrencia y pruebas (español).

## Pruebas y calidad

`./check.sh` ejecuta `ruff check`, `ruff format --check`, `mypy --strict` sobre `src/hookrelay` y `pytest` con cobertura de rama mínima del 85 %. La suite usa reloj falso, bases SQLite temporales, `httpx.MockTransport` para el worker y `TestClient` de FastAPI para la API; la demo usa un receptor loopback real en `127.0.0.1`. Resultado local de referencia: 140 pruebas superadas y 97,78 % de cobertura.

## Integración continua

El workflow `../.github/workflows/hookrelay-ci.yml` instala el proyecto en Python 3.11 y 3.12 y ejecuta `bash ./build.sh` y `bash ./check.sh`.

## Límites conocidos

- SQLite local y un único fichero: no hay base de datos distribuida ni coordinación entre varios hosts. Los workers concurrentes en el mismo fichero se coordinan mediante el lease de `next_attempt_at`, pero el procesamiento no es exactamente una vez: un fallo después de enviar el POST y antes de registrar el intento puede provocar un reenvío.
- El worker reclama un lote y procesa cada entrega secuencialmente con un cliente HTTP nuevo por intento; no hay paralelismo interno ni control de tasa por endpoint.
- No hay autenticación, autorización, TLS propio, cuotas, límites de tamaño de cuerpo propios ni lista de destinos permitidos: cualquier URL HTTP(S) puede registrarse, incluida `http://` y direcciones locales. No debe exponerse a Internet sin una capa de seguridad delante.
- Los endpoints no se pueden editar ni desactivar desde la API; solo crear, listar, consultar y eliminar. `active` siempre vale `true` al crear.
- La ingestión con `Idempotency-Key` no vuelve a crear entregas si un endpoint se registra después: el replay devuelve el evento existente sin fan-out nuevo.
- `max_attempts` se fija por entrega en la ingestión; cambiar la configuración no afecta a entregas ya creadas.
- `Retry-After` no supera `max_backoff_seconds`; no se admite reprogramación manual de `next_attempt_at`.
- El cuerpo firmado y entregado es solo `data`; el receptor debe obtener `id`, `type` y metadatos de las cabeceras `X-HookRelay-*`.
- El `Dockerfile` no se ha verificado localmente (Docker no disponible) y no incluye un proceso worker en el mismo contenedor.
- La demo usa un receptor loopback y datos ficticios; no valida integraciones reales ni requisitos de producción.
- No es un servicio de producción ni sustituye a un proveedor de webhooks gestionado.

## Licencia

MIT. Consulta `../LICENSE`.
