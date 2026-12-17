# Arquitectura de HOOKRELAY

## Visión general

HOOKRELAY separa el transporte HTTP, la lógica de aplicación, el acceso a datos y la entrega saliente. La API y el worker son dos procesos que comparten el mismo servicio de aplicación y el mismo fichero SQLite; cualquiera de los dos puede arrancarse por separado.

```text
                         ┌────────────────────────────┐
  HTTP (Uvicorn) ──────► │ app.py (FastAPI)           │
                         │  schemas.py (Pydantic v2)  │
                         └─────────────┬──────────────┘
                                       ▼
  CLI (Click) ─────────► cli.py ──► service.py ◄──── worker.py ──► delivery.py ──► httpx ──► endpoint
                                       │                │
                                       ▼                └──► security.py (HMAC)
                            repository.py / db.py
                                       │
                                       ▼
                                    SQLite
```

| Módulo | Responsabilidad | No hace |
|---|---|---|
| `app.py` | Rutas FastAPI, inyección de cabecera/query, traducción de excepciones a respuestas y sobre de error. | No contiene reglas de negocio ni SQL. |
| `schemas.py` | Validación de forma y serialización JSON con Pydantic v2; `extra="forbid"` en cuerpos de entrada. | No accede a base de datos. |
| `service.py` | Validaciones de dominio, canonicalización, ingesta idempotente, fan-out, consultas, replay, reclamo y registro de intentos. | No conoce HTTP saliente ni detalles de presentación. |
| `repository.py` | Todo el SQL (endpoints, eventos, entregas, intentos, reclamaciones) y mapeo de filas a dataclasses. | No valida reglas de negocio ni abre conexiones. |
| `db.py` | Conexión SQLite, PRAGMAs, esquema versionado y contexto de transacción. | No conoce modelos de dominio. |
| `delivery.py` | Construcción de la petición firmada, envío HTTP, interpretación de `Retry-After` y cálculo del retardo. | No persiste estado ni decide el siguiente estado de la entrega. |
| `worker.py` | Orquestación del intento: lee entidades, envía, clasifica el resultado, calcula el siguiente estado y lo registra; bucles `run_once`/`run_forever`. | No contiene SQL ni lógica HTTP de bajo nivel. |
| `security.py` | Generación de secretos, firma y verificación HMAC-SHA256. | No conoce la base de datos. |
| `config.py` | `Settings` inmutable y carga validada de variables de entorno. | — |
| `models.py` | Dataclasses inmutables de dominio (`EndpointRecord`, `EventRecord`, `DeliveryRecord`, `AttemptRecord`, `IngestResult`), enums y `iso_utc`. | — |
| `errors.py` | `HookRelayError` y subclases con `code`, `message` y `status_code`. | — |
| `cli.py` | Órdenes `serve`, `worker`, `demo`, opciones y códigos de salida. | No implementa reglas de entrega. |
| `demo.py`, `demo_receiver.py` | Escenario de demostración y receptor loopback para la demo y las pruebas de CLI. | No se usan en el servicio real. |

## Decisiones de diseño

### Conexiones por operación

`HookRelayService` no mantiene una conexión compartida: cada método público abre una conexión nueva con `contextlib.closing` y la cierra al salir. La API síncrona de FastAPI ejecuta las rutas en un pool de hilos y el worker corre en otro proceso; las conexiones independientes evitan compartir un objeto `sqlite3.Connection` entre hilos. El coste de abrir SQLite local es bajo para el volumen de un proyecto de portfolio.

`db.connect` configura `isolation_level=None` para controlar las transacciones explícitamente, activa `foreign_keys`, fija `busy_timeout=5000` y `journal_mode=WAL` en ficheros. Las escrituras compuestas usan `BEGIN IMMEDIATE`, que adquiere el bloqueo de escritura antes de leer y reduce los conflictos de ascenso de bloqueo entre API y worker. Los errores `sqlite3.Error` se traducen a `StorageError` en el servicio para no filtrar detalles de SQLite a la API (que los convierte en `500` con código estable).

### Persistencia de la idempotencia

La garantía última de idempotencia es la restricción `UNIQUE` sobre `events.idempotency_key` (SQLite permite múltiples `NULL`, de modo que los eventos sin clave no colisionan). El servicio busca antes de insertar para responder con rapidez, pero también captura `IntegrityError` y repite la comprobación para cubrir la carrera entre dos peticiones concurrentes con la misma clave. El hash guardado es SHA-256 del tipo y del JSON canónico, así que el mismo objeto `data` con distinto orden de claves se considera el mismo contenido.

### Ingestión y fan-out atómicos

Insertar el evento y crear todas sus entregas ocurre en la misma transacción: o se persisten ambos o ninguno. Un evento sin suscriptores se guarda igualmente (puede ser útil como registro) y las entregas se crean con `max_attempts` copiado de la configuración actual, de modo que un cambio posterior de configuración no altera el plan de entregas ya aceptado.

### Firma y cuerpo canónico

El cuerpo enviado es exactamente `data_json`, la cadena canónica ya almacenada; no se vuelve a serializar en cada intento. Esto garantiza que la firma sea reproducible y que el receptor pueda verificar los bytes recibidos sin ambigüedad. La firma incluye el timestamp como prefijo (`timestamp + "." + body`) para impedir el reenvío de una firma válida con otro cuerpo o con otro instante. La verificación admite múltiples `v1` para facilitar la rotación de secretos en el receptor y usa `hmac.compare_digest` para evitar comparaciones sensibles al tiempo. El timestamp del cuerpo firmado es el del intento; la ventana de tolerancia queda a cargo de `verify_signature`.

### Clasificación de fallos

La política está aislada en `delivery.py` (`is_retryable_status`, `parse_retry_after`, `compute_retry_delay`) y en `worker.py` (`process_delivery`). Las funciones puras de `delivery.py` se prueban sin red; `worker.py` se prueba con `httpx.MockTransport` y un reloj falso, de modo que los retardos y estados se verifican de forma determinista sin esperas reales. `Retry-After` tiene prioridad sobre el backoff y todo retardo se recorta por arriba a `max_backoff_seconds`, lo que acota tanto respuestas maliciosas como errores de configuración.

### Lease de entregas

`claim_due_deliveries` selecciona las entregas vencidas y, en la misma transacción, mueve su `next_attempt_at` a `now + lease_seconds`. Mientras el worker procesa el lote, otra instancia no ve esas entregas como vencidas. Si el worker falla antes de llamar a `record_attempt`, la entrega vuelve a ser elegible cuando expira el lease, con el contador de intentos previo intacto. `record_attempt` sustituye `next_attempt_at` por el valor definitivo (próximo reintento o `NULL`) al persistir el intento. Es un mecanismo de exclusión cooperativo, no un bloqueo distribuido, y presupone relojes razonablemente sincronizados en el mismo host.

### API y errores

Las rutas son funciones síncronas que llaman al servicio; Pydantic valida el cuerpo y los parámetros de consulta/cabecera antes de entrar en la ruta. Las reglas que Pydantic no puede expresar (URL http/https sin fragmento, lista de tipos no vacía, JSON finito, etc.) viven en el servicio y se traducen en `InvalidRequestError` (`422`) con un código de dominio concreto. El manejador de `RequestValidationError` simplifica el error a un solo mensaje legible con la localización del primer fallo. El manejador de `StarletteHTTPException` cubre rutas inexistentes y métodos no permitidos con el mismo sobre.

### Worker desacoplado

El worker es un objeto independiente que recibe el servicio, un transporte HTTP opcional y un reloj opcional. En producción usa `httpx.Client` con un cliente nuevo por intento; en pruebas se inyecta `MockTransport`. No hay hilo interno de reintentos en la API: escalar o programar el worker es responsabilidad del operador (por ejemplo, ejecutando `hookrelay worker --once` desde un cron o un proceso en bucle).

### CLI

Click gestiona el análisis de opciones y los errores de uso (`2`). La CLI captura `HookRelayError`, `ValueError`, `OSError` y `sqlite3.Error` (y `RuntimeError` en `demo`) y los convierte en `error: mensaje` con salida `12`. `serve` delega en Uvicorn; `worker --once` imprime un resumen de contadores; `demo` delega en `run_demo`, que usa la misma API de servicio y worker que el resto del sistema.

## Esquema de datos

```sql
endpoints (
  id TEXT PRIMARY KEY,
  url TEXT NOT NULL,
  description TEXT NOT NULL,
  event_types TEXT,              -- JSON array o NULL (todos)
  secret TEXT NOT NULL,
  active INTEGER NOT NULL DEFAULT 1,
  created_at REAL NOT NULL
)

events (
  id TEXT PRIMARY KEY,
  event_type TEXT NOT NULL,
  data_json TEXT NOT NULL,       -- JSON canónico = cuerpo firmado
  payload_hash TEXT NOT NULL,    -- SHA-256 de "<type>\n<data_json>"
  idempotency_key TEXT UNIQUE,
  created_at REAL NOT NULL
)

deliveries (
  id TEXT PRIMARY KEY,
  event_id TEXT NOT NULL REFERENCES events(id) ON DELETE CASCADE,
  endpoint_id TEXT NOT NULL REFERENCES endpoints(id) ON DELETE CASCADE,
  status TEXT NOT NULL CHECK (status IN ('PENDING','DELIVERED','DEAD')),
  attempt_count INTEGER NOT NULL DEFAULT 0,
  max_attempts INTEGER NOT NULL,
  next_attempt_at REAL,
  last_status_code INTEGER,
  last_error TEXT,
  last_duration_ms INTEGER,
  replays INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL,
  delivered_at REAL,
  UNIQUE (event_id, endpoint_id)
)

delivery_attempts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  delivery_id TEXT NOT NULL REFERENCES deliveries(id) ON DELETE CASCADE,
  attempt_number INTEGER NOT NULL,
  attempted_at REAL NOT NULL,
  duration_ms INTEGER NOT NULL,
  outcome TEXT NOT NULL CHECK (outcome IN ('DELIVERED','RETRY','DEAD')),
  status_code INTEGER,
  response_body TEXT,
  error TEXT,
  next_attempt_at REAL
)
```

Índices: `idx_deliveries_due(status, next_attempt_at)` para el reclamo del worker, `idx_deliveries_event(event_id)` para el detalle de eventos e `idx_attempts_delivery(delivery_id, id)` para el historial. `PRAGMA user_version` vale `1`; una base con otra versión se rechaza con `SCHEMA_VERSION_UNSUPPORTED`.

Los intentos no tienen restricción única sobre `(delivery_id, attempt_number)` porque un replay reinicia la numeración desde 1 y el historial conserva los intentos de ciclos anteriores; el orden cronológico se obtiene por `delivery_attempts.id`.

## Flujos

### Ingestión

```text
POST /events ──► Pydantic EventCreate + cabecera Idempotency-Key
                    │
                    ▼
          service.ingest_event
            ├─ validar tipo/clave/data → canonical_json → payload_hash
            ├─ si clave existe: mismo hash → replay (sin entregas) | distinto → 409
            └─ transacción: INSERT event + INSERT deliveries (fan-out)
                    │
                    ▼
           201 nuevo / 200 replay
```

### Entrega

```text
worker.run_once
  ├─ claim_due_deliveries (BEGIN IMMEDIATE, lease)
  └─ por entrega: process_delivery
        ├─ get_event + get_endpoint (si falta → None)
        ├─ build_request (body canónico + firma HMAC + timestamp)
        ├─ send_request (httpx, timeout, sin redirecciones)
        ├─ clasificar: DELIVERED | RETRY + delay | DEAD
        └─ record_attempt (INSERT attempt + UPDATE delivery, una transacción)
```

### Replay

```text
POST /deliveries/{id}/replay ──► service.replay_delivery
  ├─ debe existir (404) y estar DEAD (409)
  ├─ UPDATE: PENDING, attempt_count=0, next_attempt_at=ahora,
  │          limpia last_*/delivered_at, replays += 1
  └─ devuelve DeliveryOut
```

## Pruebas y calidad

| Fichero | Qué cubre |
|---|---|
| `tests/test_security.py` | Prefijo y entropía del secreto, firma ligada a timestamp y cuerpo, verificación válida, manipulación, secreto incorrecto, tolerancia, múltiples firmas `v1`, cabeceras malformadas. |
| `tests/test_config_delivery.py` | Valores por defecto y variables de entorno de `Settings`; valores inválidos, no finitos y no textuales; estados reintentables; `Retry-After` en segundos y fecha HTTP; backoff y tope; construcción de la petición firmada; envío con `MockTransport`, truncado de cuerpo y error, redirecciones no seguidas, truncado de errores. |
| `tests/test_service.py` | Validadores de tipos, claves, URLs y suscripciones; JSON canónico; alta/listado/consulta/borrado de endpoints; fan-out; idempotencia y conflicto; eventos sin suscriptores; listados y errores; reclamación con lease; registro de intentos; filtros de entregas; replay solo `DEAD`; borrado en cascada; rollback; versión de esquema; errores de almacenamiento; mapeo de filas. |
| `tests/test_worker.py` | Entrega firmada al primer intento; reintentos con backoff exponencial; `Retry-After` y tope; `DEAD` por `4xx` y redirecciones; agotamiento de intentos; errores de red reintentables; `max_attempts=1`; eventos/endpoints/entregas desaparecidos; límite del lote; bucles con `stop` y con `sleep`; entrega reclamada y reenviada tras replay. |
| `tests/test_api.py` | Salud y OpenAPI; configuración desde entorno; ciclo de vida de endpoints y validaciones; ingestión idempotente, fan-out, conflictos; validaciones de eventos; listados y errores; filtros y detalle de entregas; replay; borrado en cascada; rutas y métodos desconocidos con sobre de error. |
| `tests/test_cli_demo.py` | Versión y ayuda; demo completa con base concreta y con temporal; `worker --once` vacío, con entorno y con entrega; bucle interrumpido; intervalo no positivo; base que es un directorio; errores de uso; `serve` delega en Uvicorn y falla con entorno inválido o puerto inválido; fallo de la demo; contrato del receptor local. |

Cobertura: `pytest-cov` en modo rama con umbral del 85 %; resultado local de referencia 140 pruebas y 97,78 %. `ruff` con reglas `E`, `F`, `I`, `UP`, `B`, `SIM`, `C4`, `PIE` y longitud 100; `mypy --strict` sobre `src/hookrelay` (con `uvicorn` sin stubs). `check.sh` ejecuta las cuatro comprobaciones y `build.sh` valida Python, importa las dependencias y compila.

## Posibles extensiones

- Autenticación de la API (API keys o JWT) y separación de permisos para administrar endpoints y hacer replay.
- Cifrado del secreto en reposo y rotación de secretos con periodo de convivencia de firmas.
- Edición y desactivación de endpoints (`PATCH /endpoints/{id}` con `active`).
- Worker con concurrencia controlada, circuit breaker y límite de tasa por endpoint.
- Reintentos manuales programados y purga/archivo del historial de intentos.
- Soporte de PostgreSQL para despliegue multi-instancia y uso de `FOR UPDATE SKIP LOCKED` como alternativa al lease.
- Firma de cabeceras adicionales o cuerpo completo con envoltorio de evento, negociado por versión de contrato.
