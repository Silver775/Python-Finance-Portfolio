# Funcionamiento de HOOKRELAY

Este documento detalla las reglas de negocio, las validaciones, el ciclo de vida de una entrega, el contrato de firma y la política de reintentos de HOOKRELAY. Todo el comportamiento descrito está cubierto por la suite automatizada.

## 1. Conceptos y estados

| Concepto | Descripción |
|---|---|
| **Endpoint** | Destino HTTP(S) registrado con un secreto de firma y una suscripción opcional a tipos de evento. |
| **Evento** | Hecho ingerido con un `type` y un objeto `data`. Se guarda una sola vez aunque tenga varias entregas. |
| **Entrega** (`delivery`) | Estado del envío de un evento a un endpoint: `PENDING`, `DELIVERED` o `DEAD`. Pareja `(event_id, endpoint_id)` única. |
| **Intento** (`attempt`) | Fila de auditoría de cada POST realizado: resultado `DELIVERED`, `RETRY` o `DEAD`, código HTTP, cuerpo, error y próximo intento. |

Ciclo de vida de una entrega:

```text
                 ┌────────────── 2xx ──────────────► DELIVERED
ingest ──► PENDING
                 ├── reintentable con intentos ───► PENDING (nuevo next_attempt_at)
                 ├── reintentable agotado ───────► DEAD
                 └── no reintentable (3xx/4xx) ──► DEAD
                                                       │
                                       replay (solo DEAD)
                                                       ▼
                                                    PENDING (attempts = 0, replays += 1)
```

`active` existe en la tabla de endpoints y siempre vale `true` al crear; no hay API para desactivar. El borrado de un endpoint elimina en cascada sus entregas e intentos, pero conserva los eventos.

## 2. Validaciones

### 2.1. Endpoints

- `url`: se recorta; debe ser una URL absoluta con esquema exacto `http` o `https` (el esquema se compara en minúsculas según `urlsplit`), hostname no vacío, sin fragmento (`#...`), puerto válido si aparece y longitud máxima 2048. Cualquier fallo produce `INVALID_URL`. El campo Pydantic exige además longitud 1–2048 antes de la validación del servicio.
- `description`: se recorta; máximo 200 caracteres; por defecto `""`. Un valor no cadena en el servicio se convierte en `""`; en la API Pydantic rechaza tipos no cadena.
- `event_types`: `null` significa suscribirse a todos los eventos. Si es lista, debe ser no vacía, con un máximo de 50 elementos; cada tipo se valida con la regla de tipo de evento, se recortan espacios y se eliminan duplicados conservando el primer orden de aparición. Lista vacía o exceso de elementos → `INVALID_EVENT_TYPES`.
- Campos desconocidos en el cuerpo → `422 VALIDATION_ERROR` (`extra="forbid"`).

### 2.2. Tipos de evento e idempotencia

Tanto `type` como `Idempotency-Key` deben cumplir `^[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}$` (1–80 caracteres). El tipo de evento se recorta en el servicio y se guarda ya recortado; la cabecera `Idempotency-Key` no se recorta (un espacio inicial invalida el patrón). Los errores de servicio son `INVALID_EVENT_TYPE` e `INVALID_IDEMPOTENCY_KEY`; en la API, el patrón de Pydantic/FastAPI produce `VALIDATION_ERROR`.

### 2.3. Eventos y JSON canónico

- `type` es obligatorio; `data` es un objeto JSON y por defecto `{}`. Campos extra en el cuerpo → `422`.
- El servicio exige que `data` sea un `Mapping` (`INVALID_PAYLOAD`) y lo serializa con `canonical_json`: `json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)`. Claves ordenadas, sin espacios, UTF-8 sin escapar y rechazo de `NaN`/infinitos (`INVALID_PAYLOAD`).
- El resultado canónico se guarda en `events.data_json` y es exactamente el cuerpo que se firma y se envía en cada webhook.
- `payload_hash = sha256(f"{type}\n{canonical_json}")` en hexadecimal. Sirve para distinguir replay legítimo de conflicto.

## 3. Ingestión y fan-out

`POST /events` (o `HookRelayService.ingest_event`) ejecuta:

1. Valida `type`, `Idempotency-Key` (si existe) y `data`; calcula el JSON canónico y el hash.
2. Abre una conexión SQLite. Si hay clave de idempotencia, busca un evento con esa clave:
   - si existe y su `payload_hash` coincide (mismo tipo y mismos datos canónicos) → devuelve ese evento con `replayed = True` y **sin** crear entregas (`200` en la API, `deliveries_created = 0`);
   - si existe y el hash difiere → `409 IDEMPOTENCY_KEY_REUSED`;
   - si no existe, continúa.
3. En una transacción `BEGIN IMMEDIATE` inserta el evento y, por cada endpoint activo (ordenados por `created_at, rowid`), si `event_types is None` o contiene el tipo, inserta una entrega:
   - `status = PENDING`, `attempt_count = 0`, `max_attempts = settings.max_attempts`, `next_attempt_at = ahora`, `replays = 0`, `created_at = updated_at = ahora`.
4. Si la inserción del evento choca con la restricción `UNIQUE(idempotency_key)` por una carrera, se captura `IntegrityError`, se busca el evento existente y se aplica la misma regla de replay o conflicto. Cualquier otro error SQLite se convierte en `StorageError`.
5. La API responde `201` para un evento nuevo (`replayed: false`) y `200` para un replay (`replayed: true`). `deliveries_created` es el número de entregas creadas en esa petición.

No hay entregas para eventos sin endpoints suscritos; el evento sí queda almacenado. Un replay idempotente nunca vuelve a repartir el evento aunque se hayan añadido endpoints nuevos después.

La cabecera `Idempotency-Key` es opcional: sin ella cada petición crea un evento nuevo aunque el contenido coincida.

## 4. Contrato de firma y petición saliente

Cada intento construye un `POST` a la URL del endpoint con:

- Cuerpo: `event.data_json.encode("utf-8")`.
- Cabeceras:
  - `Content-Type: application/json`
  - `User-Agent: HookRelay/1.0.0`
  - `X-HookRelay-Event: <event.id>`
  - `X-HookRelay-Event-Type: <event.event_type>`
  - `X-HookRelay-Delivery: <delivery.id>`
  - `X-HookRelay-Attempt: <número de intento>`
  - `X-HookRelay-Timestamp: <int(now)>`
  - `X-HookRelay-Signature: t=<int(now)>,v1=<hex>`

La firma se calcula como:

```text
firma = HMAC-SHA256(key = secret.encode("utf-8"),
                    message = f"{timestamp}.".encode("ascii") + body)
cabecera = f"t={timestamp},v1={firma.hex()}"
```

El timestamp es el instante del intento (`now`) truncado a entero. La firma se recalcula en cada intento, por lo que dos intentos del mismo cuerpo pueden tener firmas distintas.

### Verificación (`verify_signature`)

1. Si la cabecera está vacía → `False`.
2. Se divide por comas; cada trozo se limpia y se separa por el primer `=`.
3. Se toma el último valor de `t` y se acumulan todos los valores de `v1` (se ignoran otras claves).
4. Sin `t` o sin ningún `v1` → `False`. Si `t` no es entero → `False`.
5. Si `tolerance_seconds` no es `None` y `abs(now - t) > tolerance_seconds` → `False` (por defecto 300 s; `now` por defecto `time.time()`).
6. Se recalcula la firma esperada con el timestamp recibido y se acepta si **alguna** candidata `v1` coincide usando `hmac.compare_digest`.

### Secretos

`generate_secret()` devuelve `whsec_` seguido de 64 caracteres hexadecimales (32 bytes aleatorios de `secrets.token_hex(32)`). El secreto se guarda en la tabla `endpoints` y solo se incluye en la respuesta de `POST /endpoints`; `GET /endpoints`, `GET /endpoints/{id}`, el resto de respuestas y los listados usan `EndpointOut`, que no tiene campo `secret`.

## 5. Worker y política de reintentos

`DeliveryWorker.process_delivery` realiza un intento sobre una entrega ya reclamada con `now` fijado por el ciclo:

1. Lee el evento y el endpoint de la entrega. Si alguno ya no existe (`NotFoundError`), devuelve `None` y no registra intento.
2. `attempt_number = delivery.attempt_count + 1`.
3. Construye cuerpo y cabeceras con `now` y llama a `send_request`: un `httpx.Client` nuevo con `timeout`, `follow_redirects=False` y el transporte opcional (usado en pruebas). Los errores `httpx.HTTPError` no se propagan: se devuelven como resultado con `status_code=None`, `error="Tipo: mensaje"` (recortado a 500 caracteres), `duration_ms` y sin `Retry-After`.
4. En una respuesta HTTP, el cuerpo se guarda como `response.text[:max_response_body_chars]` (`None` si el máximo es 0) y se lee `Retry-After`.
5. Clasificación:
   - **Entregado**: `200 <= status < 300` → intento `DELIVERED`, estado `DELIVERED`, `next_attempt_at = None`, `delivered_at = attempted_at`, `last_error = None`.
   - **Reintentable**: error de red (`status_code is None`) o código en `{408, 425, 429}` o `>= 500`.
     - Si `attempt_number < delivery.max_attempts` → intento `RETRY`, estado `PENDING`, `next_attempt_at = now + delay`.
     - En caso contrario → intento `DEAD`, estado `DEAD`, `next_attempt_at = None`.
   - **No reintentable** (cualquier otro código, incluidos `3xx` y `4xx` como `400`, `401`, `403`, `404`, `422`) → intento `DEAD`, estado `DEAD`, `next_attempt_at = None`, sin más intentos.
6. El error textual de una respuesta no entregada es `result.error` si existe o `HTTP <código>`; en entregas correctas es `None`.
7. `record_attempt` persiste el intento y actualiza la entrega en una única transacción: `attempt_count`, `status`, `next_attempt_at`, `last_status_code`, `last_error`, `last_duration_ms`, `delivered_at`, `updated_at`. El histórico de intentos no se borra nunca (salvo borrado en cascada del endpoint).

### Cálculo del retardo

```text
si Retry-After se puede interpretar:
    delay = max(0, retry_after_seconds)
si no:
    exponente = min(max(0, attempt_number - 1), 30)
    delay = base_backoff_seconds * (2 ** exponente)
delay = min(delay, max_backoff_seconds)
```

`parse_retry_after` acepta un número flotante finito de segundos (valor negativo → 0) o una fecha HTTP con `email.utils.parsedate_to_datetime` (sin zona → UTC; diferencia negativa → 0). Valores vacíos, no numéricos no fechables, `NaN` o infinitos → `None` y se usa backoff. Solo se consulta `Retry-After` cuando la respuesta es reintentable y no entregada.

Ejemplo con `base_backoff_seconds = 2`, `max_backoff_seconds = 10`, `max_attempts = 3` y respuestas `503`, `500`, `500`:

| Intento | Respuesta | Resultado | next_attempt_at |
|---:|---|---|---|
| 1 | `503` | `RETRY` | ahora + 2 (2 × 2^0) |
| 2 | `500` | `RETRY` | ahora + 4 (2 × 2^1) |
| 3 | `500` | `DEAD` | — (agotado) |

Con `max_attempts = 1`, un primer fallo reintentable ya deja la entrega en `DEAD`.

## 6. Reclamo, lease y ejecución del worker

- `claim_due_deliveries(now, limit, lease_seconds=60)` selecciona entregas `PENDING` con `next_attempt_at` no nulo y `<= now`, ordenadas por `next_attempt_at`, `created_at` y `rowid`, y como máximo `limit`. En la misma transacción actualiza su `next_attempt_at` a `now + lease_seconds`, de modo que otro worker no las vuelve a reclamar hasta que expire el lease. Si un worker muere antes de registrar el intento, la entrega queda reclamable de nuevo al vencer el lease (y el contador de intentos sigue siendo el anterior).
- `run_once(limit, now)` toma `now` del reloj (inyectable), reclama el lote y procesa cada entrega secuencialmente con ese mismo `now`. Devuelve `WorkerSummary(processed, delivered, retrying, dead)`; las entregas cuyo evento/endpoint desapareció no cuentan como procesadas.
- `run_forever(poll_seconds, limit, stop)` repite `run_once`; si no se procesó nada, espera `poll_seconds` con `stop.wait(...)` cuando hay evento de parada o `time.sleep(...)` en caso contrario. La CLI captura `KeyboardInterrupt` e imprime `Worker stopped.`.

## 7. API HTTP y errores

La fábrica `create_app(settings)` crea el servicio (que inicializa el esquema al construirse) y registra los manejadores de error:

| Excepción | Estado | Código | Cuerpo |
|---|---:|---|---|
| `InvalidRequestError` | `422` | El del error | `{"error": {"code", "message"}}` |
| `NotFoundError` | `404` | El del error | Igual |
| `ConflictError` | `409` | El del error | Igual |
| `StorageError` | `500` | El del error | Igual |
| `RequestValidationError` | `422` | `VALIDATION_ERROR` | `message = "<loc unido por puntos>: <msg del primer error>"` |
| `StarletteHTTPException` 404 | `404` | `NOT_FOUND` | `message = str(detail)` |
| `StarletteHTTPException` otro | El del error (p. ej. `405`) | `HTTP_ERROR` | `message = str(detail)` |

Listados y detalles:

- `GET /endpoints`: orden `created_at, rowid`.
- `GET /events?limit=N` (1–100, por defecto 20): orden `created_at DESC, rowid DESC` (más recientes primero).
- `GET /deliveries?status=&event_id=&limit=N` (1–200, por defecto 50): orden `created_at, rowid`; `status` se valida contra el enum `DeliveryStatus` (un valor desconocido produce `422`).
- `GET /events/{id}`: `EventDetailOut` con `deliveries` ordenadas por `created_at, rowid`.
- `GET /deliveries/{id}`: `DeliveryDetailOut` con `attempt_history` ordenado por `id` de intento (orden de inserción).
- `POST /deliveries/{id}/replay`: solo `DEAD`; si no, `409 DELIVERY_NOT_DEAD`. Pone `status=PENDING`, `attempt_count=0`, `next_attempt_at=ahora`, limpia `last_status_code`, `last_error`, `last_duration_ms`, `delivered_at`, incrementa `replays` y fija `updated_at`. Devuelve la entrega actualizada.
- `GET /health`: `{"status": "ok", "version": "1.0.0", "deliveries": {"PENDING": n, "DELIVERED": n, "DEAD": n}}`.

### Fechas

La base de datos guarda marcas UNIX como `REAL`. La API las expone con `iso_utc`: `datetime.fromtimestamp(ts, tz=UTC).isoformat(timespec="seconds")` con `+00:00` sustituido por `Z`; los valores nulos se mantienen `null`.

## 8. Persistencia y concurrencia

- Cada método público del servicio abre una conexión SQLite nueva y la cierra al terminar (`closing`). Esto lo hace seguro desde los hilos de FastAPI y desde procesos CLI separados.
- Conexión: `timeout=5.0`, `isolation_level=None` (autocommit), `row_factory=Row`, `PRAGMA foreign_keys=ON`, `PRAGMA busy_timeout=5000` y `PRAGMA journal_mode=WAL` cuando la ruta no es `:memory:`.
- Todas las escrituras compuestas usan `transaction()`: `BEGIN IMMEDIATE`, `COMMIT` al salir y `ROLLBACK` si hay cualquier excepción. `BEGIN IMMEDIATE` toma el bloqueo de escritura al inicio y evita interbloqueos por ascenso de bloqueo.
- `init_schema` lee `PRAGMA user_version`: `0` crea las tablas e índices y fija la versión `1`; una versión distinta lanza `StorageError("SCHEMA_VERSION_UNSUPPORTED")`, que la API traduce a `500` y la CLI a salida `12`.

## 9. Configuración

`Settings.from_env(env=None)` usa `os.environ` si no se pasa un mapeo. Cada valor se recorta; si el valor no es cadena en el mapeo se usa el defecto. Los enteros y flotantes se validan: los errores de formato, los valores no finitos (`NaN`, `±inf`) y los inferiores al mínimo lanzan `ValueError` con el nombre de la variable. `HOOKRELAY_DB` vacío o solo con espacios vuelve a `hookrelay.db`. La CLI `serve`/`worker` convierte cualquier `ValueError` en error fatal (`error: ...`, salida `12`); un error de uso de Click (por ejemplo `--port` fuera de rango) sale con `2`.

`HOOKRELAY_MAX_ATTEMPTS` se copia a cada entrega al crearla; no se relee para entregas existentes. El resto de ajustes se leen en cada intento o ciclo desde la configuración del worker.

## 10. Demo y receptor local

`hookrelay demo [--db PATH]`:

- Sin `--db` crea un directorio temporal y usa `demo.db` dentro; con `--db` borra el fichero si existe, crea el directorio padre y usa esa ruta.
- Configura `max_attempts=3`, `base_backoff_seconds=0.05`, `max_backoff_seconds=0.5`, `request_timeout_seconds=2.0`.
- `DemoReceiver` escucha en `127.0.0.1` con puerto efímero, ruta `/hooks`, hilo demonio y `ThreadingHTTPServer`. El primer POST recibe `503 {"status":"temporary failure"}`; los siguientes `200 {"status":"accepted"}`. Cada petición se guarda con ruta, cabeceras y cuerpo.
- Secuencia: registrar endpoint suscrito a `invoice.paid`; ingerir `invoice.paid` con `Idempotency-Key: demo-invoice-1001`; repetir la ingestión (replay); ingerir `customer.created` sin suscriptor; ejecutar `worker.run_once()` (primer intento `503` → `PENDING`); esperar 0,08 s (mayor que el backoff de 0,05 s); ejecutar `worker.run_once()` (segundo intento `200` → `DELIVERED`); verificar el rastro `503/RETRY, 200/DELIVERED`, la firma HMAC del último POST y que el estado final sea `DELIVERED`.
- Cualquier desviación lanza `RuntimeError`, que la CLI convierte en `error: ...` con salida `12`.

## 11. Datos de ejemplo

`data/sample_events.json` contiene tres objetos ficticios con las claves `type`, `idempotency_key` y `data`:

| `idempotency_key` | `type` | `data` |
|---|---|---|
| `demo-invoice-1001` | `invoice.paid` | `invoice_id: INV-1001`, `customer_id: CUS-0042`, `amount_minor: 450000`, `currency: EUR`, `paid_at: 2026-01-10T09:30:00Z` |
| `demo-invoice-1002` | `invoice.paid` | `invoice_id: INV-1002`, `customer_id: CUS-0107`, `amount_minor: 89000`, `currency: EUR`, `paid_at: 2026-01-12T14:05:00Z` |
| `demo-customer-0042` | `customer.created` | `customer_id: CUS-0042`, `country: ES`, `plan: sample` |

La CLI no importa este fichero; para usarlo manualmente, extraer `idempotency_key` a la cabecera `Idempotency-Key` y enviar `{type, data}` a `POST /events`.
