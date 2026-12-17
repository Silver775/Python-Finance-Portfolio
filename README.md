# Python Finance Portfolio

**[Versión en español](README.es.md)**

Portfolio of small, typed Python applications inspired by operational problems in accounting, payment processing, and API integration. Each project uses a `src/` layout, strict static typing, automated tests with a coverage threshold, fictional sample data, build/run scripts, and technical documentation in Spanish and English.

## Projects

| Project | Purpose | Highlights | Documentation |
|---|---|---|---|
| FINLEDGER | Double-entry ledger core | Standard library only, SQLite persistence, idempotent CSV imports with reject reports, trial balance, statements, integrity verification, CLI | [ES](FINLEDGER/README.md) · [EN](FINLEDGER/README.en.md) |
| HOOKRELAY | Reliable webhook delivery | FastAPI + Pydantic v2, `Idempotency-Key` ingest, HMAC-SHA256 signatures, exponential backoff with `Retry-After`, dead-letter replay, worker and CLI, `Dockerfile` | [ES](HOOKRELAY/README.md) · [EN](HOOKRELAY/README.en.md) |
| SPECGUARD | OpenAPI 3.x breaking-change detector | Click + PyYAML, local `$ref`/`allOf` resolution, directional schema diff, text/Markdown/JSON reports, CI-friendly exit codes | [ES](SPECGUARD/README.md) · [EN](SPECGUARD/README.en.md) |

Each application directory contains its own `README.md` (Spanish), `README.en.md` (English), `CHANGELOG.md`, `docs/` (how it works and design or rule notes), `tests/casos_prueba.md` (test-case catalogue), `data/`, `output/`, `build.sh`, `check.sh`, `run.sh`, and a `Makefile`.

## Requirements

- Python 3.11 or newer (verified locally with Python 3.12.10 on Windows using Git Bash).
- Bash for the shell scripts.
- `make` is optional: the scripts work without it.

Runtime dependencies are installed per project: FINLEDGER uses only the standard library, HOOKRELAY uses FastAPI, Uvicorn, httpx, Pydantic, and Click, and SPECGUARD uses Click and PyYAML. Development dependencies (`pytest`, `pytest-cov`, `ruff`, `mypy`, plus `types-PyYAML` for SPECGUARD) are declared in each `pyproject.toml` under the `dev` extra.

## Build and test

From the repository root:

```bash
./build-all.sh
```

The script reuses or creates a root `.venv`, installs each application in editable mode with its `dev` extra, then runs `build.sh` and `check.sh` in every project directory with that virtual environment's interpreter. Set `PYTHON` to choose the base interpreter used to create `.venv` when it does not exist yet.

To work on a single project:

```bash
cd FINLEDGER
python -m pip install -e ".[dev]"
./build.sh
./run.sh
./check.sh
```

Each `check.sh` runs `ruff check`, `ruff format --check`, `mypy --strict`, and `pytest` with a minimum coverage of 85 %. Each project also exposes `make build`, `make run`, `make test`, `make check`, `make lint`, `make format`, `make typecheck`, and `make clean`. Paths in the scripts are relative to the project directory, so run them from that directory or through the supplied scripts.

Sample runs of `./run.sh` are intentionally domain-specific:

- FINLEDGER exits with code `4` because the sample CSV contains rejected rows (expected).
- HOOKRELAY runs a self-contained loopback demo that fails once with `503`, retries, delivers with `200`, and verifies the HMAC signature; it exits with code `0`.
- SPECGUARD writes a Markdown report and exits with code `4` because the sample API revision introduces breaking changes (expected).

## Local verification

The three projects were built and checked locally with Python 3.12.10 on Windows (Git Bash):

| Project | Tests passed | Coverage | Quality gates |
|---|---:|---:|---|
| FINLEDGER | 52 | 93.00 % | `ruff check`, `ruff format --check`, `mypy --strict`, `pytest` |
| HOOKRELAY | 140 | 97.78 % | `ruff check`, `ruff format --check`, `mypy --strict`, `pytest` |
| SPECGUARD | 80 | 97.23 % | `ruff check`, `ruff format --check`, `mypy --strict`, `pytest` |

No claim is made for other platforms, Python versions, or production environments.

## GitHub Actions

Dedicated workflows run the build and quality gates on Ubuntu for Python 3.11 and 3.12 when an application or its workflow changes:

- `.github/workflows/finledger-ci.yml` — FINLEDGER
- `.github/workflows/hookrelay-ci.yml` — HOOKRELAY
- `.github/workflows/specguard-ci.yml` — SPECGUARD

## Platform notes

- Scripts use `PYTHON` when set and otherwise fall back to `python3` or `python` from `PATH`.
- The repository includes a `Dockerfile` for HOOKRELAY, but Docker was not available in the local verification environment, so the image has not been built or run locally.
- SQLite is used as local file storage; simultaneous access from the API and worker relies on WAL mode, `busy_timeout`, and short `BEGIN IMMEDIATE` transactions, not on a database server.

## Disclaimer

All sample data, URLs, accounts, amounts, and API contracts are fictional. These projects are educational portfolio demonstrations, not production accounting, payment, webhook, or API-governance systems. Review each project's known limitations before use.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT. See [LICENSE](LICENSE).
