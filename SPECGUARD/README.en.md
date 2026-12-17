# SPECGUARD

**[Leer la documentación en español](README.md)**

**Breaking-change detector for OpenAPI 3.x specifications, built for CI**

SPECGUARD compares two OpenAPI 3.x contracts (YAML or JSON), resolves local `$ref` references and `allOf` compositions, and classifies every difference as **breaking** or **non-breaking** from the point of view of a client that already consumes the API. Results can be rendered as text, Markdown, or JSON, and the exit code makes it usable as a quality gate in a pipeline.

> Educational portfolio project. It is not a complete OpenAPI validator, not a runtime gateway, and not a replacement for API compatibility review in production.

## Features

- Loads OpenAPI 3.x documents in YAML or JSON (UTF-8, with or without BOM) and validates the minimal structure used by the engine.
- Resolves local `#/...` JSON-pointer references (including `~0` and `~1` escapes and list indices) and follows `$ref` chains; external references fail with an error.
- Expands `allOf` by merging properties, unioning `required` in order, and letting later scalar keys override earlier ones.
- Performs a directional diff: a restriction in a **request** is breaking and a widening in a **response** is breaking; the same edit can be non-breaking in the opposite direction.
- Detects changes in types, `nullable`, `format`, `enum`/`const`, object properties, `required`, array `items`, `oneOf`/`anyOf` options, parameters (including path-level ones), `requestBody`, media types, and responses.
- Renders text, Markdown (escaping `|`), and JSON reports; `--output` writes the report as UTF-8 with `\n` newlines.
- Configurable exit policy with `--fail-on breaking|any|never`.
- Differentiated exit codes: `0`, `4`, and `12` (plus `2` for Click usage errors).
- Stateless and offline: it only reads the two given files.

## Requirements and execution

Requires Python 3.11 or newer, [Click](https://click.palletsprojects.com/), and [PyYAML](https://pyyaml.org/). From this directory:

```bash
python -m pip install -e ".[dev]"
./build.sh
./run.sh
./check.sh
```

`./build.sh` checks the Python version and byte-compiles `src` and `tests`. `./check.sh` runs `ruff check`, `ruff format --check`, `mypy --strict`, and `pytest` with a minimum coverage of 85 %. `./run.sh` adds `src/` to `PYTHONPATH` (no installation needed), generates `output/compatibility-report.md`, and prints the text report for the sample data.

The following `Makefile` targets are also available:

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

With the sample data (`data/payments-v1.yaml` against `data/payments-v2.yaml`) the diff detects **13 breaking changes, 11 non-breaking changes, and 24 in total**, and `./run.sh` exits with code `4` because `--fail-on` defaults to `breaking`. `./run.sh` first writes the Markdown report with `--fail-on never` and then runs the text diff to capture exit code `4`.

## CLI usage

```text
specguard diff BASE REVISION [--format text|markdown|json] [--output PATH]
                              [--fail-on breaking|any|never]
specguard --version
```

| Option | Values | Default | Description |
|---|---|---|---|
| `--format` | `text`, `markdown`, `json` | `text` | Report format. |
| `--output PATH` | file path | standard output | Write the report to `PATH` and print `Report written to PATH`. |
| `--fail-on` | `breaking`, `any`, `never` | `breaking` | Exit `4` when a breaking change, any change, or no change is detected. |

Examples:

```bash
# Text report on stdout (exit 4 when breaking changes exist)
python -m specguard diff data/payments-v1.yaml data/payments-v2.yaml

# Markdown report for a pull-request comment
python -m specguard diff data/payments-v1.yaml data/payments-v2.yaml \
  --format markdown --output output/compatibility-report.md --fail-on never

# JSON report and a quality gate that fails on any change
python -m specguard diff data/payments-v1.yaml data/payments-v2.yaml \
  --format json --fail-on any

# Without installing the package
PYTHONPATH=src python -m specguard diff v1.yaml v2.yaml
```

After an editable install the `specguard` executable is also available.

### Exit codes

| Code | Meaning |
|---:|---|
| `0` | No changes, or changes that do not violate the `--fail-on` policy. |
| `4` | The selected policy is violated (by default: at least one breaking change). |
| `12` | Unreadable file, invalid YAML/JSON, unsupported document, unresolvable `$ref`, or failure writing `--output`. |
| `2` | CLI usage error (invalid options or arguments, validated by Click). |

Load and resolution errors are written to `stderr` as `error: message`. A valid report is always written before the exit policy is applied.

## Compatibility rules

SPECGUARD evaluates every schema in its direction:

- **Request** (parameters, `requestBody`, and its media types): what the client sends. Any change that **restricts** what is accepted is breaking; widening it is non-breaking.
- **Response** (`responses` and their media types): what the client receives. Any change that **widens** what may arrive is breaking; restricting it is non-breaking.

| Area | Breaking | Non-breaking |
|---|---|---|
| Types | `REQUEST_TYPE_RESTRICTED`, `RESPONSE_TYPE_WIDENED` | `REQUEST_TYPE_WIDENED`, `RESPONSE_TYPE_NARROWED` |
| `nullable` | `REQUEST_NULLABLE_REMOVED`, `RESPONSE_NULLABLE_ADDED` | `NULLABLE_ADDED` (request), `NULLABLE_REMOVED` (response) |
| `format` | `REQUEST_FORMAT_CHANGED`, `RESPONSE_FORMAT_CHANGED` | `FORMAT_REMOVED` (request), `FORMAT_ADDED` (response) |
| `enum` / `const` | `REQUEST_ENUM_RESTRICTED`, `REQUEST_ENUM_VALUE_REMOVED`, `RESPONSE_ENUM_RELAXED`, `RESPONSE_ENUM_VALUE_ADDED` | `REQUEST_ENUM_RELAXED`, `REQUEST_ENUM_VALUE_ADDED`, `RESPONSE_ENUM_RESTRICTED`, `RESPONSE_ENUM_VALUE_REMOVED` |
| Properties | `REQUEST_PROPERTY_REMOVED`, `REQUEST_REQUIRED_PROPERTY_ADDED`, `REQUEST_PROPERTY_BECAME_REQUIRED`, `RESPONSE_PROPERTY_REMOVED`, `RESPONSE_PROPERTY_ADDED`, `RESPONSE_REQUIRED_PROPERTY_BECAME_OPTIONAL` | `REQUEST_PROPERTY_ADDED`, `REQUEST_PROPERTY_BECAME_OPTIONAL`, `RESPONSE_PROPERTY_BECAME_REQUIRED` |
| Arrays (`items`) | `ARRAY_ITEMS_SCHEMA_ADDED` (request), `ARRAY_ITEMS_SCHEMA_REMOVED` (response) | `ARRAY_ITEMS_SCHEMA_REMOVED` (request), `ARRAY_ITEMS_SCHEMA_ADDED` (response) |
| `oneOf` / `anyOf` | `REQUEST_OPTION_REMOVED`, `RESPONSE_OPTION_ADDED`, `SCHEMA_COMPOSITION_CHANGED` | `REQUEST_OPTION_ADDED`, `RESPONSE_OPTION_REMOVED` |
| Paths and operations | `PATH_REMOVED`, `OPERATION_REMOVED` | `PATH_ADDED`, `OPERATION_ADDED` |
| Parameters | `PARAMETER_REMOVED`, `REQUIRED_PARAMETER_ADDED`, `PARAMETER_BECAME_REQUIRED` | `OPTIONAL_PARAMETER_ADDED`, `PARAMETER_BECAME_OPTIONAL` |
| `requestBody` | `REQUEST_BODY_REMOVED`, `REQUEST_BODY_ADDED` (when required), `REQUEST_BODY_BECAME_REQUIRED`, `REQUEST_MEDIA_TYPE_REMOVED` | `REQUEST_BODY_ADDED` (when optional), `REQUEST_BODY_BECAME_OPTIONAL`, `REQUEST_MEDIA_TYPE_ADDED` |
| Responses | `RESPONSE_REMOVED`, `RESPONSE_MEDIA_TYPE_REMOVED` | `RESPONSE_ADDED`, `RESPONSE_MEDIA_TYPE_ADDED` |

The complete catalogue with the meaning of every code, examples, and notes is in [`docs/reglas.md`](docs/reglas.md) (Spanish).

## Report formats

- **Text**: header with `Base`, `Revision`, and `Summary`; `Breaking changes (N)` and `Non-breaking changes (N)` blocks with code, location, and message; `No differences detected.` when there are no changes.
- **Markdown**: title, summary, and one `Code | Location | Detail` table per severity; `|` characters and line breaks are escaped inside cells.
- **JSON**: object with `base`, `revision`, `summary` (`breaking`, `non_breaking`, `total`), and `changes`, each with `code`, `severity` (`BREAKING` or `NON_BREAKING`), `location`, and `message`.

Locations are dotted paths starting with `paths.<path>.<method>`, for example `paths./payments.post.requestBody.content.application/json.schema.properties.idempotencyKey`. Properties append `.properties.<name>`, array items append `.items`, parameters use `.parameters.<in>.<name>`, and parameter schemas append `.schema`. Text and Markdown reports group changes by severity (breaking first); JSON keeps the stable order by `location`.

## Library usage

```python
from specguard import compare_specs, load_spec
from specguard.reports import render_report

base = load_spec("data/payments-v1.yaml")
revision = load_spec("data/payments-v2.yaml")
report = compare_specs(base, revision)

print(report.summary())          # {'breaking': 13, 'non_breaking': 11, 'total': 24}
print(report.has_breaking)       # True
print(render_report(report, base="v1.yaml", revision="v2.yaml", output_format="markdown"))
```

The public API exported from `specguard` includes `Change`, `DiffReport`, `Severity`, `SpecError`, `compare_specs`, `load_spec`, and `load_spec_text`.

## Sample data

- `data/payments-v1.yaml`: fictional base contract with `/payments`, `/payments/{paymentId}`, and `/payments/{paymentId}/refund`.
- `data/payments-v2.yaml`: proposed revision that removes the refund endpoint, adds `/refunds`, changes the `limit` format (`int32` → `int64`), adds a required `tenantId`, edits enums, adds properties to responses, removes the `400` response from `POST /payments`, adds `429`/`409`, and more.

The resulting report is verified by the test suite: 13 breaking, 11 non-breaking, and 24 changes in total, with exit code `4`.

## Project layout

- `src/specguard/loader.py`: YAML/JSON loading and minimal structural validation.
- `src/specguard/resolver.py`: local JSON pointers, `$ref` chains, and `allOf` composition.
- `src/specguard/diff.py`: directional comparison engine.
- `src/specguard/models.py`: `Change`, `DiffReport`, and `Severity`.
- `src/specguard/reports.py`: text, Markdown, and JSON renderers.
- `src/specguard/cli.py`: Click command-line interface.
- `src/specguard/errors.py`: `SpecError`.
- `data/`: fictional `payments-v1.yaml` and `payments-v2.yaml` contracts.
- `output/`: destination of the Markdown report created by `./run.sh`.
- `tests/`: loader, resolver, schema diff, API diff, report, and CLI tests.
- `tests/casos_prueba.md`: test-case catalogue (Spanish).
- `docs/funcionamiento.md`: processing flow and engine design (Spanish).
- `docs/reglas.md`: complete compatibility rule catalogue (Spanish).

## Continuous integration

The workflow `../.github/workflows/specguard-ci.yml` installs the project on Python 3.11 and 3.12 and runs `bash ./build.sh` and `bash ./check.sh` (ruff, formatting, strict mypy, and pytest with at least 85 % coverage).

## Known limitations

- Only local `$ref` references within the same document are supported; external references, `$id`-based references, or references to other files raise a load error.
- The document is not validated against the official OpenAPI schema: only the minimal structure (`openapi`, `paths`, path keys, and path items) is checked.
- Only components reachable from `paths` are compared; unreferenced `components` schemas, parameters, or responses are ignored.
- `additionalProperties`, numeric or length constraints (`minimum`, `maximum`, `pattern`, `minLength`, `maxLength`, etc.), headers, cookies, `security`, `servers`, `callbacks`, `webhooks`, and `discriminator` are not analysed.
- For `oneOf`/`anyOf` the comparison is structural (option sets compared by canonical equality), not semantic: it does not reason about exclusivity or subsumption between schemas.
- `allOf` composition is shallow at the schema level: it merges properties and `required` and overrides scalar keys, without line-by-line merging of nested objects.
- Parameters are matched by `(in, name)`; path parameters are always treated as required.
- Media types in `requestBody` and responses are matched by exact media type (`application/json` is not equivalent to `application/problem+json`).
- Recursion is bounded by visited `$ref` pairs and a maximum depth of 20 levels.
- The report reflects what the contract declares; it does not verify the actual behaviour of a server.
- Sample data is fictional.

## License

MIT. See `../LICENSE`.
