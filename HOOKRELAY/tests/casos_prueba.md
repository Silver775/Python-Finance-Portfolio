# Casos de prueba — HOOKRELAY

Ejecuta `./check.sh` o `make test` desde el directorio `HOOKRELAY`. Las pruebas usan reloj falso (`FakeClock`), bases SQLite temporales, `httpx.MockTransport` y `TestClient` de FastAPI. Solo `./run.sh` (la demo) escribe `output/demo.db`.

## Resultado esperado con la demo incluida

`python -m hookrelay demo --db output/demo.db` (y `./run.sh`) sale con código `0` y muestra, entre otras, estas líneas:

- `Endpoint registered: ep_... (subscribed to: invoice.paid)`
- `Secret (returned only at creation): whsec_...`
- `Event ingested: evt_...; deliveries created: 1; replayed: False`
- `Replay with same Idempotency-Key: replayed=True; same event=True; new deliveries=0`
- `Unsubscribed event customer.created: deliveries created: 0`
- `Worker pass 1: processed=1, delivered=0, retrying=1, dead=0` y `status=PENDING, attempts=1, last_status=503`
- `Worker pass 2: processed=1, delivered=1, retrying=0, dead=0` y `status=DELIVERED, attempts=2, replays=0`
- `Receiver captured 2 POST(s); attempt trail: 503/RETRY, 200/DELIVERED`
- `Signature valid: yes; event header: evt_...`
- `Demo completed: delivered after one retry with a valid HMAC signature.`

## Configuración de la suite

- `tests/conftest.py`: `FakeClock` (reloj controlable), `Settings` con base en `tmp_path`, `max_attempts=3`, backoff base `2.0`, máximo `10.0`, timeout `1.0`, cuerpo máximo `200` caracteres y `poll_seconds=0.01`; fixtures `service` y `client` (`TestClient`).

## Cobertura automatizada

### Seguridad (`tests/test_security.py`)

| Caso | Entrada / condición | Resultado esperado |
|---|---|---|
| Secreto | `generate_secret()` | Prefijo `whsec_`, 64 hex, valores distintos entre llamadas |
| Firma | `sign_payload` con timestamp y cuerpo | Cabecera `t=<unix>,v1=<hex>`; cambia si cambia el cuerpo o el timestamp |
| Verificación válida | Firma correcta con reloj controlado | `True` |
| Manipulación | Cuerpo alterado, secreto incorrecto, cabecera manipulada | `False` |
| Tolerancia | Timestamp dentro y fuera de la ventana; `tolerance_seconds=None` | Acepta dentro, rechaza fuera, `None` omite la ventana |
| Múltiples `v1` | Cabecera con varias firmas, una correcta | `True` |
| Cabeceras malformadas (parametrizado) | Vacía, sin `t`, sin `v1`, `t` no entero, sin separador | `False` |

### Configuración y mecánica de entrega (`tests/test_config_delivery.py`)

| Caso | Entrada / condición | Resultado esperado |
|---|---|---|
| Valores por defecto | `Settings()` | `hookrelay.db`, 5 intentos, backoff 2.0/300.0, timeout 5.0, cuerpo 512, poll 1.0 |
| Variables de entorno | `HOOKRELAY_*` válidas | Sobrescriben los valores |
| Base vacía | `HOOKRELAY_DB` en blanco | Vuelve a `hookrelay.db` |
| Valores inválidos (parametrizado) | Enteros/flotantes mal formados, no finitos, por debajo del mínimo | `ValueError` con el nombre de la variable |
| Entorno no textual | Valores no `str` en el mapeo | Usa el valor por defecto |
| Estados reintentables (parametrizado) | `200`, `204`, `301`, `400`, `404`, `408`, `425`, `429`, `500`, `503`, `599` | Solo `408`, `425`, `429` y `>= 500` son reintentables |
| `Retry-After` en segundos | `"5"`, `"0"`, negativo, `"abc"`, `NaN`, vacío | Segundos válidos o `None`; negativo → `0` |
| `Retry-After` como fecha HTTP | Fecha futura, pasada, sin zona | Diferencia en segundos, mínimo `0` |
| Backoff exponencial | Intentos 1, 2, 3... con tope | `base * 2^(n-1)` recortado a `max_backoff`; exponente acotado |
| Prioridad de `Retry-After` | Cabecera presente frente a backoff | Prevalece `Retry-After`, también recortado al máximo |
| Petición firmada | `build_request` | Cuerpo canónico, `Content-Type`, `User-Agent`, cabeceras `X-HookRelay-*`, timestamp y firma válida |
| Envío correcto | `send_request` con `MockTransport` | Código, cuerpo truncado a `max_response_body_chars`, duración no negativa |
| Captura desactivada | `max_response_body_chars=0` | `response_body=None` |
| Sin redirecciones | Respuesta `302` con `Location` | Devuelve `302` sin seguirla |
| Error de transporte | Excepción `httpx` | `status_code=None`, `error` con tipo y mensaje |
| Error largo | Mensaje de excepción de más de 500 caracteres | Se trunca a 500 terminando en `~` |

### Servicio y repositorio (`tests/test_service.py`)

| Caso | Entrada / condición | Resultado esperado |
|---|---|---|
| Tipos de evento válidos (parametrizado) | `invoice.paid`, `payment_succeeded`, `a`, `a1`, 80 caracteres, `evt:v1-final` | Se aceptan y recortan |
| Tipos inválidos (parametrizado) | Vacío, espacios, espacio interior, inicio `.`/`-`, 81 caracteres, acentos, `/`, salto de línea | `INVALID_EVENT_TYPE` (`422`) |
| Tipo no cadena | `None` | `InvalidRequestError` |
| `Idempotency-Key` | Válida con `. _ : -`; inválidas vacía, guion inicial, espacio, 81 caracteres, acento, `None` | Aceptada o `INVALID_IDEMPOTENCY_KEY` |
| URLs válidas (parametrizado) | `https`, `http` con puerto y query, mayúsculas en esquema, espacios exteriores | Se recortan y aceptan |
| URLs inválidas (parametrizado) | Vacía, sin esquema, `ftp`, sin host, fragmento, puerto no numérico, más de 2048 caracteres | `INVALID_URL` |
| URL no cadena | `None` | `InvalidRequestError` |
| Suscripciones | `None`, lista con duplicados, vacía, 51 elementos, tipo inválido | `None`, tupla deduplicada, `INVALID_EVENT_TYPES` o tipo inválido |
| JSON canónico | Distinto orden de claves; `NaN` | Misma cadena con claves ordenadas y UTF-8; `INVALID_PAYLOAD` con `NaN` |
| CRUD de endpoints | Crear con descripción y duplicados; crear sin suscripción; listar; consultar; eliminar; consultar/eliminar de nuevo | ID `ep_`, descripción recortada, suscripción deduplicada, `secret` `whsec_`, `event_types=None`; orden de creación; `ENDPOINT_NOT_FOUND` tras borrar |
| Validaciones de endpoint | URL inválida, descripción de 201, tipo inválido | `INVALID_URL`, `INVALID_DESCRIPTION`, error de tipo |
| Fan-out | Endpoints de facturas, pedidos, comodín y uno eliminado; evento `invoice.paid` | Entregas solo para facturas y comodín; `PENDING`, 0 intentos, `max_attempts=3`, `next_attempt_at=created_at`, `replays=0`, sin `last_*` ni `delivered_at`; orden de entregas coincide con el listado del evento |
| Idempotencia | Misma clave y datos; otra clave; mismo payload con distinto orden; otro payload; otro tipo | Primer alta crea entrega; replay `replayed=True` sin entregas nuevas; otra clave crea evento nuevo; conflicto `IDEMPOTENCY_KEY_REUSED` (`409`) con otro payload o tipo |
| Sin suscriptores | Evento sin endpoints coincidentes | Evento guardado, 0 entregas y contadores a cero |
| Validaciones de ingestión | Tipo inválido, clave inválida, `data` no mapeo | `InvalidRequestError` / `INVALID_PAYLOAD` |
| Eventos | Listado con reloj avanzado y `limit`; consulta individual y con entregas; inexistente | Orden más reciente primero, respeta `limit`, `EVENT_NOT_FOUND` |
| Reclamo con lease | Reclamar antes de vencer, en el vencimiento y tras expirar el lease | Lista vacía antes; reclamada en el vencimiento; no reclamable durante el lease; reclamable al expirar |
| Registro de intentos | `RETRY` y después `DELIVERED` | Estado, contadores, último código/error/duración, `delivered_at`, `attempt_count`, histórico e inserción de intento; entrega inexistente → `NotFoundError` |
| Filtros de entregas | Por estado, por evento, con `limit`; entrega inexistente | Listas filtradas y `DELIVERY_NOT_FOUND` |
| Replay | Sobre entrega `PENDING`, `DELIVERED` y `DEAD` | Solo `DEAD` permite replay; reinicia contador, limpia campos, programa `next_attempt_at`, incrementa `replays` y conserva intentos |
| Borrado en cascada | Eliminar endpoint con entregas | Desaparecen entregas e intentos; el evento sigue existiendo sin entregas |
| Transacción | Error dentro de `transaction()` | Rollback completo |
| Versión de esquema | `PRAGMA user_version` distinta de 1 | `StorageError` `SCHEMA_VERSION_UNSUPPORTED` |
| Conexión inválida | Ruta que es un directorio | `StorageError` `DATABASE_OPEN_FAILED` |
| Errores de almacenamiento | Tablas/consultas forzadas a fallar | El servicio envuelve `sqlite3.Error` en `StorageError` con código estable |
| Mapeo de filas | Inserción y lectura de todas las entidades | Round-trip de todos los campos, incluidos `None`, tuplas JSON y booleanos |

### Worker (`tests/test_worker.py`)

| Caso | Entrada / condición | Resultado esperado |
|---|---|---|
| Primer intento correcto | Respuesta `200` | `DELIVERED`, 1 intento, `delivered_at=created_at`, intento `DELIVERED`; cabeceras y firma verificadas; segunda pasada vacía |
| Reintentos con backoff | `503`, `500`, `204` con reloj falso | `RETRY` con `next_attempt_at` +2 s y +4 s; no se reclama antes de tiempo; tercer intento `DELIVERED`; historial `RETRY, RETRY, DELIVERED` y cabecera `Attempt=3` |
| `Retry-After` | `429` con `Retry-After: 5` | Próximo intento a +5 s, intento `RETRY`, cuerpo capturado |
| Tope de `Retry-After` | `503` con `Retry-After: 3600` | Recortado a `max_backoff_seconds` (10 s) |
| No reintentable | `422` | `DEAD` inmediato, intento `DEAD`, sin reintentos tras avanzar el reloj |
| Redirecciones | `302` con `Location` | `DEAD` |
| Agotamiento | Tres `5xx` con `max_attempts=3` | Tercer intento `DEAD`, estado `DEAD`, `next_attempt_at=None`, historial `RETRY, RETRY, DEAD` |
| Error de red | `httpx.ConnectError` | `RETRY`, `status_code=None`, error con `ConnectError`, backoff base |
| `max_attempts=1` | Primer `503` | `DEAD` en el primer intento |
| Entidades desaparecidas | Evento/endpoint inexistentes | `process_delivery` devuelve `None` |
| Entrega desaparecida | `record_attempt` lanza `DELIVERY_NOT_FOUND` | `run_once` no cuenta la entrega; queda `PENDING` con lease |
| Límite del lote | 3 entregas con `limit=2` | Procesa 2 y deja 1 pendiente; segunda pasada procesa 1 |
| Bucle con `stop` | `stop` falso una vez y luego verdadero | Espera `poll_seconds` con `wait` |
| Bucle sin `stop` | `sleep` simulado lanza `KeyboardInterrupt` | Llama a `sleep` con el intervalo y propaga la interrupción |
| Replay procesado | `410` → `DEAD`, replay, luego `200` | `DELIVERED`, `replays=1`, `attempt_count=1`, historial `DEAD, DELIVERED` |

### API (`tests/test_api.py`)

| Caso | Entrada / condición | Resultado esperado |
|---|---|---|
| Salud y OpenAPI | `GET /health`, `GET /openapi.json` | Contadores a cero, versión `1.0.0`; esquema con título `HookRelay` y rutas esperadas |
| Configuración por entorno | `HOOKRELAY_DB` definido antes de `create_app()` | La app usa esa base y el fichero se crea |
| Ciclo de endpoint | Crear con suscripción duplicada, consultar, listar, borrar | `201` con `secret`; consulta/listado sin `secret`; `204` vacío; `404 ENDPOINT_NOT_FOUND` después |
| Validación de endpoint | URL `ftp`, campo desconocido, `event_types` vacío, descripción de 201 | `422 VALIDATION_ERROR` con mensaje adecuado |
| Ingestión y fan-out | Tres endpoints, evento `invoice.paid` con clave | `201`, `replayed=false`, `deliveries_created=2`; replay `200`, mismo ID, `replayed=true`, 0 entregas; conflicto `409 IDEMPOTENCY_KEY_REUSED` para otro payload u otro tipo; evento sin clave con `201` y `idempotency_key=null`; detalle del evento con entregas `PENDING`, `attempts=0`, `max_attempts=3` |
| Validación de ingestión | Tipo inválido, `data` lista/cadena, campo extra, `type` ausente, clave con espacio o 81 caracteres | `422 VALIDATION_ERROR` |
| Eventos | Tres eventos, `limit=2`, `limit=0`, `limit=101`, inexistente | Orden inverso, límite aplicado, `422` para límites inválidos, `404 EVENT_NOT_FOUND` |
| Entregas | Filtros por estado, evento y límite; detalle con intento registrado; estado desconocido | Filtros correctos, historial con todos los campos y fechas `Z`, `422` para estado inválido, `404 DELIVERY_NOT_FOUND` |
| Replay | Entrega `PENDING`, entrega `DEAD`, ID inexistente | `409 DELIVERY_NOT_DEAD`; `200` con `PENDING`, `attempts=0`, `replays=1`, campos limpios; `404` |
| Borrado de endpoint | Endpoint con entrega | `204`; `/deliveries` vacío; evento sigue existiendo sin entregas; contadores a cero |
| Rutas y métodos | `GET /does-not-exist`, `POST /health` | `404 NOT_FOUND`; `405 HTTP_ERROR`, ambos con sobre de error |

### CLI, demo y receptor (`tests/test_cli_demo.py`)

| Caso | Orden / condición | Resultado esperado |
|---|---|---|
| Versión y ayuda | `--version`, `--help` | `hookrelay, version 1.0.0`; aparecen `serve`, `worker` y `demo` |
| Demo con base | `demo --db` sobre fichero obsoleto en directorio anidado | Recrea la base, salida completa de la demo, código `0` |
| Demo temporal | `run_demo()` sin ruta | Usa base temporal y termina con `Demo completed` y `status=DELIVERED` |
| Worker vacío | `worker --db --once` | `Processed 0 deliveries: delivered=0, retrying=0, dead=0`; crea la base |
| Worker con entorno | `worker --once` con `HOOKRELAY_DB` | Usa la base del entorno |
| Worker con entrega | `send_request` sustituido por uno falso y `--limit 5` | Procesa 1, entrega `DELIVERED` y resumen correcto |
| Bucle interrumpido | `run_forever` con `KeyboardInterrupt` | Imprime `Worker stopped.` y sale con `0` |
| Intervalo no positivo | `--poll-seconds 0` o negativo | Error fatal `--poll-seconds must be positive`, código `12` |
| Base que es directorio | `worker --db <directorio> --once` | Error fatal, código `12` |
| Errores de uso | `worker --limit 0`, `serve --port 70000` | Código `2` de Click |
| `serve` | Uvicorn sustituido por doble | Recibe la app, host y puerto esperados |
| `serve` con entorno inválido | `HOOKRELAY_MAX_ATTEMPTS=abc` | Error fatal, código `12` |
| Demo fallida | `run_demo` lanza `RuntimeError` | `error: ...`, código `12` |
| Contrato del receptor | Primer POST, segundo POST, `fail_first=False`, `handle_request` directo | `503` y luego `200` con cuerpos JSON; captura de cabeceras y cuerpo; `fail_first=False` siempre `200` |

## Comprobaciones manuales recomendadas

- Ejecutar `./run.sh` y confirmar la salida de la demo descrita arriba.
- Arrancar `python -m hookrelay serve --db output/manual.db` en una terminal y `python -m hookrelay worker --db output/manual.db --poll-seconds 0.5` en otra; registrar un endpoint apuntando a un receptor local, ingerir un evento y observar la entrega con `curl`.
- Repetir `POST /events` con la misma clave y el mismo cuerpo (orden de claves distinto) y comprobar `200` con `replayed: true`; repetir con otro `data` y comprobar `409`.
- Forzar un endpoint que responda `404` o `500` y confirmar `DEAD` inmediato o reintentos según corresponda; tras `DEAD`, llamar a `replay` y ver `replays` incrementado y el historial conservado.
- Cambiar `HOOKRELAY_MAX_ATTEMPTS` a un valor no entero y comprobar que `serve`/`worker` salen con `12`.

Los datos, URLs y resultados de ejemplo son ficticios y no constituyen una validación de un servicio de webhooks en producción.
