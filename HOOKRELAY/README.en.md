# HOOKRELAY

**[Leer la documentación en español](README.md)**

**Webhook delivery service with FastAPI, HMAC signatures, idempotent ingest, retries with backoff, and dead-letter replay**

HOOKRELAY receives events over HTTP, fans them out to subscribed endpoints, and delivers them as signed webhooks. Every delivery is persisted in SQLite together with its attempt history; a separate worker applies exponential retries (honouring `Retry-After`), marks exhausted or rejected deliveries as `DEAD`, and supports manual replay.

> Educational portfolio project. It uses fictional data, includes no authentication, high availability, or exactly-once delivery guarantee, and is not a production managed webhook service.

## Features

- HTTP API built with FastAPI, Pydantic v2, and an automatic OpenAPI schema (`/docs`, `/openapi.json`).
- Endpoint registration with a validated HTTP(S) URL, optional description, and a subscription list of event types or `null` for all events.
- Signing secret `whsec_<64 hex>` generated with `secrets.token_hex(32)` and returned **only once** when the endpoint is created; later reads never include it.
- Event ingest with optional `Idempotency-Key`: `201` on first insert, `200` with `replayed: true` when the same key and canonical type/data are repeated, `409 IDEMPOTENCY_KEY_REUSED` when the key is reused with another type or payload.
- Transactional fan-out during ingest: one `PENDING` delivery per active endpoint matching the event type.
- HMAC-SHA256 signature over `timestamp.body` in `X-HookRelay-Signature: t=<unix>,v1=<hex>`, plus a `verify_signature` helper with a tolerance window (300 s by default) and constant-time comparison.
- Worker that claims due deliveries through a lease, retries with exponential backoff `base * 2^(n-1)` capped by `max_backoff_seconds`, gives `Retry-After` precedence (seconds or HTTP-date), and records every attempt.
- Dead-letter handling: network errors, `408`, `425`, `429`, and `5xx` are retried while attempts remain; other status codes (including `3xx` and other `4xx`) and exhausted retries move the delivery to `DEAD`.
- Manual replay of `DEAD` deliveries via `POST /deliveries/{id}/replay`, resetting the attempt counter while preserving history.
- CLI with `serve`, `worker`, and `demo`; `demo` starts a loopback receiver that fails with `503` on the first attempt and returns `200` on the second, then verifies the received signature.
- SQLite persistence in WAL mode with foreign keys, `BEGIN IMMEDIATE` transactions, and schema versioning.
- `Dockerfile` based on `python:3.12-slim` with an unprivileged user and a `HEALTHCHECK` (not verified locally; see [Known limitations](#known-limitations)).

## Requirements and execution

Requires Python 3.11 or newer and Bash for the scripts. Runtime dependencies: `fastapi`, `uvicorn`, `httpx`, `pydantic`, and `click`. From this directory:

```bash
python -m pip install -e ".[dev]"
./build.sh
./run.sh
./check.sh
```

- `./build.sh` checks the Python version, imports FastAPI/httpx/Pydantic/Uvicorn, and byte-compiles `src` and `tests`.
- `./check.sh` runs `ruff check`, `ruff format --check`, `mypy --strict`, and `pytest` with a minimum coverage of 85 %.
- `./run.sh` needs no installation: it adds `src/` to `PYTHONPATH`, recreates `output/demo.db`, and runs `python -m hookrelay demo --db output/demo.db`. It honours `PYTHON` when set (for example, a virtual environment interpreter).

`Makefile` targets:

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

## Quick start

### Self-contained demo

```bash
python -m hookrelay demo
# or with a specific database (removed if it exists):
python -m hookrelay demo --db output/demo.db
```

The demo uses a loopback receiver on `127.0.0.1` with an ephemeral port and fictional invoice data (`invoice.paid`, `INV-1001`, `450000` cents, `EUR`). Expected output:

1. Endpoint registered for `invoice.paid`; the secret is shown once.
2. Event ingested with `Idempotency-Key: demo-invoice-1001`; 1 delivery created.
3. Repeat with the same key: `replayed=True`, same event, and 0 new deliveries.
4. `customer.created` ingested with no subscribers: 0 deliveries.
5. First worker pass: the receiver replies `503`, the delivery stays `PENDING` with 1 attempt and a future `next_attempt_at`.
6. Second pass after the wait: `200`, delivery `DELIVERED` with 2 attempts.
7. The receiver captured 2 POSTs; the attempt trail is `503/RETRY, 200/DELIVERED` and the verified HMAC signature is valid.

### Server and worker

```bash
# API on http://127.0.0.1:8000 (default db: hookrelay.db)
python -m hookrelay serve --db output/hookrelay.db --host 127.0.0.1 --port 8000

# Worker in another process: process due deliveries once and exit
python -m hookrelay worker --db output/hookrelay.db --once --limit 20

# Worker loop (Ctrl+C to stop)
python -m hookrelay worker --db output/hookrelay.db --poll-seconds 1.0
```

After an editable install the `hookrelay` executable is also available. The API and worker share the same SQLite database and may run in separate processes. `serve` starts Uvicorn with `log_level="info"`.

### Walkthrough with `curl`

```bash
BASE=http://127.0.0.1:8000

# 1. Register an endpoint (store the returned secret)
curl -s -X POST "$BASE/endpoints" \
  -H 'Content-Type: application/json' \
  -d '{"url":"https://hooks.example.test/invoices","description":"Invoice receiver","event_types":["invoice.paid"]}'

# 2. Ingest an event with an idempotency key
curl -s -X POST "$BASE/events" \
  -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: demo-invoice-1001' \
  -d '{"type":"invoice.paid","data":{"invoice_id":"INV-1001","amount_minor":450000,"currency":"EUR"}}'

# 3. Repeat the same request: 200 with replayed=true
curl -s -X POST "$BASE/events" \
  -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: demo-invoice-1001' \
  -d '{"type":"invoice.paid","data":{"currency":"EUR","amount_minor":450000,"invoice_id":"INV-1001"}}'

# 4. Process and inspect
curl -s -X POST "$BASE/deliveries/<delivery_id>/replay"   # only when DEAD
curl -s "$BASE/deliveries?status=DEAD"
curl -s "$BASE/deliveries/<delivery_id>"
curl -s "$BASE/health"
```

## HTTP API

All responses are JSON except `204`. Errors use the envelope `{"error": {"code": "...", "message": "..."}}`.

| Method and path | Description | Responses |
|---|---|---|
| `GET /health` | Status, version, and delivery counters. | `200` |
| `POST /endpoints` | Register an endpoint. Body `{url, description?, event_types?}`. Returns the secret **only here**. | `201`, `422` |
| `GET /endpoints` | List endpoints ordered by creation (no secret). | `200` |
| `GET /endpoints/{id}` | Fetch one endpoint (no secret). | `200`, `404` |
| `DELETE /endpoints/{id}` | Delete the endpoint and cascade its deliveries and attempts; events are kept. | `204`, `404` |
| `POST /events` | Ingest `{type, data?}`; optional `Idempotency-Key`. Creates deliveries for active subscribed endpoints. | `201` new, `200` replay, `409` reused key, `422` |
| `GET /events?limit=20` | List events newest first (`limit` 1–100). | `200`, `422` |
| `GET /events/{id}` | Event with its deliveries. | `200`, `404` |
| `GET /deliveries?status=&event_id=&limit=50` | List deliveries in creation order (`limit` 1–200); optional filters. | `200`, `422` |
| `GET /deliveries/{id}` | Delivery with ordered `attempt_history`. | `200`, `404` |
| `POST /deliveries/{id}/replay` | Requeue a `DEAD` delivery from attempt 1. | `200`, `404`, `409` |

### Validation and state details

- **Endpoint**: absolute `http://` or `https://` `url` with host, no fragment, valid port, up to 2048 characters. `description` is trimmed and accepts up to 200 characters (default `""`). `event_types` accepts `null` (all events) or a non-empty list of up to 50 types; items are trimmed, validated, and deduplicated preserving order. Unknown fields are rejected (`extra="forbid"`).
- **Event type and `Idempotency-Key`**: 1–80 characters matching `[A-Za-z0-9][A-Za-z0-9_.:-]*`. The event type is trimmed in the service.
- **Event**: required `type`; `data` is a JSON object (default `{}`) with finite values. The body is serialised canonically (sorted keys, no spaces, unescaped UTF-8) and stored as `data_json`; the idempotency hash is SHA-256 of `"<type>\n<canonical json>"`.
- **Identifiers**: prefixes `ep_`, `evt_`, and `dlv_` followed by 24 hex characters. API timestamps are ISO-8601 UTC with a `Z` suffix and second precision.
- **Delivery states**: `PENDING`, `DELIVERED`, `DEAD`. Attempt outcomes: `DELIVERED`, `RETRY`, `DEAD`.
- **Replay**: allowed only for `DEAD`; any other state returns `409 DELIVERY_NOT_DEAD`. It resets `attempts` to 0, clears `last_*`/`delivered_at`, schedules `next_attempt_at = now`, and increments `replays`. Previous attempt history is preserved and new attempts start numbering at 1 again.
- **Domain error codes**: `INVALID_URL`, `INVALID_DESCRIPTION`, `INVALID_EVENT_TYPE`, `INVALID_EVENT_TYPES`, `INVALID_IDEMPOTENCY_KEY`, `INVALID_PAYLOAD` (`422`); `ENDPOINT_NOT_FOUND`, `EVENT_NOT_FOUND`, `DELIVERY_NOT_FOUND` (`404`); `IDEMPOTENCY_KEY_REUSED`, `DELIVERY_NOT_DEAD` (`409`); storage errors (`500`). FastAPI/Pydantic validation errors use `VALIDATION_ERROR` (`422`) with the first error's location in the message. Unknown routes return `NOT_FOUND` (`404`) and disallowed methods return `HTTP_ERROR` (`405`).
- **Endpoint deletion**: deliveries and their attempts are removed by `ON DELETE CASCADE`; events remain queryable with no deliveries.

## Webhook contract

Every attempt sends a `POST` to the endpoint URL (without following redirects) with the canonical event `data_json` as the body and these headers:

| Header | Value |
|---|---|
| `Content-Type` | `application/json` |
| `User-Agent` | `HookRelay/1.0.0` |
| `X-HookRelay-Event` | `evt_...` |
| `X-HookRelay-Event-Type` | Event type, for example `invoice.paid` |
| `X-HookRelay-Delivery` | `dlv_...` |
| `X-HookRelay-Attempt` | Attempt number since the last enqueue or replay (starts at `1`) |
| `X-HookRelay-Timestamp` | UNIX timestamp in seconds used for signing |
| `X-HookRelay-Signature` | `t=<timestamp>,v1=<hex>` |

The signature is HMAC-SHA256 keyed with the endpoint secret over the bytes `f"{timestamp}.".encode("ascii") + body`. The signed body is **only** the canonically serialised `data` object, not an envelope containing the event. It is recomputed on every attempt using that attempt's timestamp.

Receiver-side verification:

```python
from hookrelay import verify_signature

# In a real handler, read the raw body (bytes) and the X-HookRelay-Signature header.
is_valid = verify_signature(secret, raw_body, signature_header)  # 300 s tolerance
```

`verify_signature` accepts one or more comma-separated `v1=` entries, requires an integer `t` and at least one `v1`, compares with `hmac.compare_digest`, and rejects timestamps outside the `tolerance_seconds` window (use `None` only for debugging). `sign_payload(secret, body, timestamp)` and `generate_secret()` are exported from the `hookrelay` package.

## Retries, backoff, and dead-letter

The worker claims `PENDING` deliveries with `next_attempt_at <= now` (ordered by `next_attempt_at`, `created_at`, and `rowid`) and leases them for `lease_seconds` (60 s by default) so another worker does not take them concurrently. For each delivery:

| Attempt result | Next state |
|---|---|
| `2xx` | `DELIVERED`; `delivered_at = attempted_at`; no next attempt. |
| Network error or `408`, `425`, `429`, `5xx` with attempts remaining | `PENDING` with `RETRY`; `next_attempt_at = now + delay`. |
| Network error or retryable status with no attempts remaining | `DEAD` with `DEAD`. |
| `3xx` or other `4xx` (including `400`, `401`, `403`, `404`, `422`) | Immediate `DEAD` with `DEAD`. |

- **Backoff**: `delay = base_backoff_seconds * 2^(attempt - 1)` (exponent capped at 30), clamped to `[0, max_backoff_seconds]`.
- **`Retry-After`**: when present on a retryable response, it takes precedence over backoff. A finite number of seconds or an HTTP-date (`parsedate_to_datetime`, treated as UTC when no zone is present) is accepted and also clamped to `max_backoff_seconds`; unparseable values fall back to backoff.
- **Attempts**: `max_attempts` is stored per delivery at ingest time. Attempt number `max_attempts` is terminal if it fails retryably.
- **History**: each attempt stores number, timestamp, duration in milliseconds, outcome, HTTP status (or `null`), response body truncated to `max_response_body_chars` characters, error (network message truncated to 500 characters or `HTTP <code>`), and `next_attempt_at`. Inserting the attempt and updating the delivery are atomic.
- **Resilience**: if a delivery's event or endpoint disappears before processing, the worker skips it; if the delivery disappears before recording the attempt, the attempt is not persisted. Transport errors are captured and recorded as failed attempts.

## CLI

```text
hookrelay [--version] [--help]
hookrelay serve [--db PATH] [--host HOST] [--port PORT]
hookrelay worker [--db PATH] [--once] [--limit N] [--poll-seconds S]
hookrelay demo [--db PATH]
```

| Command | Options | Behaviour |
|---|---|---|
| `serve` | `--db` (overrides `HOOKRELAY_DB`), `--host` (default `127.0.0.1`), `--port` (0–65535, default 8000) | Initialises the database, creates the FastAPI app, and runs Uvicorn. |
| `worker` | `--db`, `--once`, `--limit` (1–500, default 20), `--poll-seconds` (default `HOOKRELAY_POLL_SECONDS`) | With `--once`, processes due deliveries and prints `Processed N deliveries: delivered=X, retrying=Y, dead=Z`. Without `--once`, loops and sleeps `poll_seconds` when nothing was processed; `Ctrl+C` prints `Worker stopped.` and exits `0`. A non-positive `poll_seconds` is a fatal error. |
| `demo` | `--db` | Runs the demo with a loopback receiver. Without `--db` it uses a temporary directory; with `--db` it removes an existing file and creates parent directories if needed. |

Exit codes: `0` success, `12` fatal error (`HookRelayError`, `ValueError`, `OSError`, `sqlite3.Error`; `RuntimeError` also in `demo`), `2` Click usage error. Fatal errors are written to `stderr` as `error: message`.

## Configuration

`Settings.from_env()` reads `HOOKRELAY_*` variables; values are trimmed and validated at startup. An invalid value raises `ValueError`, which means exit code `12` in `serve`/`worker`. Non-string values in an environment mapping are ignored and fall back to the default.

| Variable | Type / minimum | Default | Purpose |
|---|---|---|---|
| `HOOKRELAY_DB` | non-empty path | `hookrelay.db` | SQLite file (empty or whitespace-only values fall back to the default). |
| `HOOKRELAY_MAX_ATTEMPTS` | integer ≥ 1 | `5` | Maximum attempts per delivery at ingest time. |
| `HOOKRELAY_BASE_BACKOFF_SECONDS` | finite number ≥ 0 | `2.0` | Exponential backoff base. |
| `HOOKRELAY_MAX_BACKOFF_SECONDS` | finite number ≥ 0 | `300.0` | Upper bound for any delay. |
| `HOOKRELAY_TIMEOUT_SECONDS` | finite number ≥ 0.05 | `5.0` | Maximum time per POST. |
| `HOOKRELAY_MAX_RESPONSE_BODY_CHARS` | integer ≥ 0 | `512` | Response body characters stored (`0` disables capture). |
| `HOOKRELAY_POLL_SECONDS` | finite number ≥ 0.01 | `1.0` | Idle wait interval for the looping worker. |

## Docker

`Dockerfile` builds on `python:3.12-slim`, installs the package, creates the `hookrelay` user (uid 10001), defaults to `/data/hookrelay.db` (`HOOKRELAY_DB`), exposes port `8000`, declares the `/data` volume, and checks `/health` every 30 s. The default command is `hookrelay serve --host 0.0.0.0 --port 8000`; the worker can run from the same image with the shared volume:

```bash
docker build -t hookrelay .
docker run --rm -p 8000:8000 -v hookrelay-data:/data hookrelay
docker run --rm -v hookrelay-data:/data hookrelay hookrelay worker --once
```

`Dockerfile` and `.dockerignore` are included as project material, but **have not been built or run in this environment** because Docker is not available locally.

## Sample data

- `data/sample_events.json`: three fictional events (`invoice.paid` × 2 and `customer.created`) with `type`, `idempotency_key`, and `data`, intended for manual calls to `POST /events`. The CLI has no import command: send `idempotency_key` as the `Idempotency-Key` header and the rest as the `{type, data}` body. The built-in demo uses its own data (`INV-1001`).
- `output/`: destination for the database created by `./run.sh`.

## Project layout

- `src/hookrelay/app.py`: FastAPI factory, routes, error handling, and error envelope.
- `src/hookrelay/service.py`: validations, endpoints, idempotent ingest, fan-out, deliveries, replay, and job claiming.
- `src/hookrelay/repository.py`: all SQL and row mappings.
- `src/hookrelay/db.py`: SQLite connection (WAL, foreign keys, `busy_timeout`), versioned schema, and transactions.
- `src/hookrelay/security.py`: secret generation, HMAC-SHA256 signing, and verification.
- `src/hookrelay/delivery.py`: signed request construction, HTTP send, `Retry-After`, and backoff calculation.
- `src/hookrelay/worker.py`: delivery worker (`run_once`, `run_forever`).
- `src/hookrelay/config.py`: `Settings` and environment parsing.
- `src/hookrelay/models.py`: immutable records, enums, and date formatting.
- `src/hookrelay/schemas.py`: Pydantic input and output models.
- `src/hookrelay/errors.py`: error hierarchy with code and HTTP status.
- `src/hookrelay/cli.py`: Click CLI (`serve`, `worker`, `demo`).
- `src/hookrelay/demo.py` and `demo_receiver.py`: loopback demo and local receiver.
- `data/sample_events.json`: fictional events for manual testing.
- `tests/`: security, configuration and delivery, service/repository, worker, API, and CLI/demo.
- `tests/casos_prueba.md`: test-case catalogue (Spanish).
- `docs/funcionamiento.md`: rules, states, signature, and retries (Spanish).
- `docs/arquitectura.md`: layers, persistence, concurrency, and testing (Spanish).

## Tests and quality

`./check.sh` runs `ruff check`, `ruff format --check`, `mypy --strict` on `src/hookrelay`, and `pytest` with a minimum branch coverage of 85 %. The suite uses a fake clock, temporary SQLite databases, `httpx.MockTransport` for the worker, and FastAPI `TestClient` for the API; the demo uses a real loopback receiver on `127.0.0.1`. Local reference result: 140 tests passed and 97.78 % coverage.

## Continuous integration

The workflow `../.github/workflows/hookrelay-ci.yml` installs the project on Python 3.11 and 3.12 and runs `bash ./build.sh` and `bash ./check.sh`.

## Known limitations

- Local SQLite and a single file: no distributed database or cross-host coordination. Concurrent workers on the same file coordinate through the `next_attempt_at` lease, but processing is not exactly-once: a failure after sending the POST and before recording the attempt can cause a resend.
- The worker claims a batch and processes each delivery sequentially with a fresh HTTP client per attempt; there is no internal parallelism or per-endpoint rate limiting.
- No authentication, authorisation, built-in TLS, quotas, body-size limits, or destination allow-list: any HTTP(S) URL can be registered, including `http://` and local addresses. It must not be exposed to the Internet without a security layer in front.
- Endpoints cannot be edited or deactivated through the API; only create, list, fetch, and delete are supported. `active` is always `true` on creation.
- Idempotent ingest with `Idempotency-Key` does not create new deliveries when an endpoint is registered later: a replay returns the existing event without new fan-out.
- `max_attempts` is stored per delivery at ingest time; changing configuration does not affect existing deliveries.
- `Retry-After` cannot exceed `max_backoff_seconds`; there is no manual rescheduling of `next_attempt_at`.
- The signed and delivered body is only `data`; receivers must read `id`, `type`, and metadata from the `X-HookRelay-*` headers.
- The `Dockerfile` has not been verified locally (Docker unavailable) and does not bundle a worker process in the same container.
- The demo uses a loopback receiver and fictional data; it does not validate real integrations or production requirements.
- Not a production service and not a replacement for a managed webhook provider.

## License

MIT. See `../LICENSE`.
