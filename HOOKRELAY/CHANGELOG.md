# Changelog — HOOKRELAY

## 1.0.0 — versión inicial

- API FastAPI con Pydantic v2, documentación OpenAPI automática y sobre de error uniforme `{"error": {"code", "message"}}`.
- Registro, listado, consulta y borrado de endpoints con URL HTTP(S) validada, descripción opcional y suscripción por tipos de evento.
- Secreto de firma `whsec_<64 hex>` generado con `secrets.token_hex(32)` y mostrado solo en la creación.
- Ingestión de eventos con `Idempotency-Key` opcional: `201` nuevo, `200` replay idempotente, `409` conflicto por clave reutilizada.
- Serialización canónica del payload, hash SHA-256 de idempotencia y fan-out transaccional a endpoints activos suscritos.
- Firma HMAC-SHA256 `t=<unix>,v1=<hex>` sobre `timestamp.body`, verificación con ventana de tolerancia y comparación en tiempo constante.
- Worker de entregas con reclamo mediante lease, cliente HTTP sin redirecciones, tiempo máximo configurable y captura truncada de respuestas.
- Reintentos con backoff exponencial limitado y prioridad de `Retry-After` (segundos o fecha HTTP); errores de red, `408`, `425`, `429` y `5xx` reintentables.
- Carta muerta (`DEAD`) para respuestas no reintentables, redirecciones y agotamiento de intentos; historial completo de intentos por entrega.
- Replay manual de entregas `DEAD` con reinicio del contador de intentos y conservación del historial.
- Persistencia SQLite en modo WAL con claves foráneas, `busy_timeout`, transacciones `BEGIN IMMEDIATE` y versión de esquema.
- CLI Click con `serve`, `worker` (`--once`, `--limit`, `--poll-seconds`) y `demo`; errores fatales con código `12`.
- Demo autónoma con receptor loopback que falla una vez con `503` y después responde `200`, mostrando replay idempotente, reintento y firma válida.
- Configuración por entorno `HOOKRELAY_*` con validación de tipos, rangos y valores finitos.
- `Dockerfile` sobre `python:3.12-slim` con usuario sin privilegios, volumen `/data` y `HEALTHCHECK` (no verificado localmente).
- Eventos ficticios de ejemplo en `data/sample_events.json`.
- Scripts `build.sh`, `check.sh`, `run.sh`, `Makefile` y `.dockerignore`.
- Pruebas de seguridad, configuración, entrega, servicio, repositorio, worker, API, CLI y demo con cobertura mínima exigida del 85 %.
- Documentación en español e inglés, guía funcional, notas de arquitectura y catálogo de casos de prueba.
- Workflow de integración continua para Python 3.11 y 3.12.
