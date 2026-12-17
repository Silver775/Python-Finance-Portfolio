# SPECGUARD

**[Read this documentation in English](README.en.md)**

**Detector de cambios incompatibles entre especificaciones OpenAPI 3.x, pensado para CI**

SPECGUARD compara dos contratos OpenAPI 3.x (YAML o JSON), resuelve referencias locales `$ref` y composiciones `allOf`, y clasifica cada diferencia como **breaking** o **non-breaking** desde el punto de vista de un cliente que ya consume la API. El resultado puede imprimirse en texto, Markdown o JSON y el código de salida permite usarlo como puerta de calidad en un pipeline.

> Proyecto educativo de portfolio. No es un validador completo de OpenAPI, no es una puerta de enlace en tiempo de ejecución ni sustituye la revisión de compatibilidad de una API de producción.

## Funcionalidad

- Carga documentos OpenAPI 3.x en YAML o JSON (UTF-8, con o sin BOM) y valida la estructura mínima que utiliza el motor.
- Resuelve referencias locales `#/...` con punteros JSON (incluye escapes `~0` y `~1` e índices de lista) y sigue cadenas de `$ref`; las referencias externas se rechazan con error.
- Expande `allOf` combinando propiedades, unión ordenada de `required` y sustitución de claves escalares por las de miembros posteriores.
- Realiza un diff direccional: una restricción en el **request** es breaking y una ampliación en la **respuesta** es breaking; el mismo cambio puede ser no breaking en la dirección opuesta.
- Detecta cambios en tipos, `nullable`, `format`, `enum`/`const`, propiedades de objeto, `required`, `items` de arrays, opciones de `oneOf`/`anyOf`, parámetros (incluidos los definidos a nivel de path), `requestBody`, tipos de medio y respuestas.
- Genera informes en texto, Markdown (con escapado de `|`) y JSON; `--output` escribe el informe en un fichero UTF-8 con saltos `\n`.
- Política de salida configurable con `--fail-on breaking|any|never`.
- Códigos de retorno diferenciados: `0`, `4` y `12` (más `2` para errores de uso de Click).
- Sin estado ni red: solo lee los dos ficheros indicados.

## Requisitos y ejecución

Requiere Python 3.11 o superior, [Click](https://click.palletsprojects.com/) y [PyYAML](https://pyyaml.org/). Desde este directorio:

```bash
python -m pip install -e ".[dev]"
./build.sh
./run.sh
./check.sh
```

`./build.sh` comprueba la versión de Python y compila `src` y `tests`. `./check.sh` ejecuta `ruff check`, `ruff format --check`, `mypy --strict` y `pytest` con cobertura mínima del 85 %. `./run.sh` añade `src/` a `PYTHONPATH` (no requiere instalación), genera `output/compatibility-report.md` y muestra el informe de texto de los datos de ejemplo.

También están disponibles los objetivos de `Makefile`:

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

Con los datos de ejemplo (`data/payments-v1.yaml` frente a `data/payments-v2.yaml`) el diff detecta **13 cambios breaking, 11 non-breaking y 24 en total**, y `./run.sh` termina con código `4` porque `--fail-on` es `breaking` por defecto. `./run.sh` escribe antes el informe Markdown con `--fail-on never` y después ejecuta el diff de texto para capturar el código `4`.

## Uso de la CLI

```text
specguard diff BASE REVISION [--format text|markdown|json] [--output PATH]
                              [--fail-on breaking|any|never]
specguard --version
```

| Opción | Valores | Por defecto | Descripción |
|---|---|---|---|
| `--format` | `text`, `markdown`, `json` | `text` | Formato del informe. |
| `--output PATH` | ruta de fichero | salida estándar | Escribe el informe en `PATH` y muestra `Report written to PATH`. |
| `--fail-on` | `breaking`, `any`, `never` | `breaking` | Devuelve `4` cuando se detecta un cambio breaking, cualquier cambio, o nunca. |

Ejemplos:

```bash
# Informe de texto por pantalla (código 4 si hay cambios breaking)
python -m specguard diff data/payments-v1.yaml data/payments-v2.yaml

# Informe Markdown para un comentario de pull request
python -m specguard diff data/payments-v1.yaml data/payments-v2.yaml \
  --format markdown --output output/compatibility-report.md --fail-on never

# Informe JSON y puerta de calidad que falla ante cualquier cambio
python -m specguard diff data/payments-v1.yaml data/payments-v2.yaml \
  --format json --fail-on any

# Sin instalar el paquete
PYTHONPATH=src python -m specguard diff v1.yaml v2.yaml
```

Tras una instalación editable también está disponible el ejecutable `specguard`.

### Códigos de retorno

| Código | Significado |
|---:|---|
| `0` | Sin cambios, o cambios que no infringen la política `--fail-on`. |
| `4` | La política seleccionada se ha infringido (por defecto: al menos un cambio breaking). |
| `12` | Fichero ilegible, YAML/JSON inválido, documento no soportado, `$ref` no resoluble o error al escribir `--output`. |
| `2` | Error de uso de la CLI (opciones o argumentos inválidos, comprobado por Click). |

Los errores de carga y resolución se escriben en `stderr` como `error: mensaje`. Un informe válido se escribe siempre antes de aplicar la política de salida.

## Reglas de compatibilidad

SPECGUARD evalúa cada esquema en su dirección:

- **Request** (parámetros, `requestBody` y sus medios): lo que el cliente envía. Cualquier cambio que **restrinja** lo aceptado es breaking; ampliarlo es non-breaking.
- **Respuesta** (`responses` y sus medios): lo que el cliente recibe. Cualquier cambio que **amplíe** lo que puede llegar es breaking; restringirlo es non-breaking.

| Área | Breaking | Non-breaking |
|---|---|---|
| Tipos | `REQUEST_TYPE_RESTRICTED`, `RESPONSE_TYPE_WIDENED` | `REQUEST_TYPE_WIDENED`, `RESPONSE_TYPE_NARROWED` |
| `nullable` | `REQUEST_NULLABLE_REMOVED`, `RESPONSE_NULLABLE_ADDED` | `NULLABLE_ADDED` (request), `NULLABLE_REMOVED` (respuesta) |
| `format` | `REQUEST_FORMAT_CHANGED`, `RESPONSE_FORMAT_CHANGED` | `FORMAT_REMOVED` (request), `FORMAT_ADDED` (respuesta) |
| `enum` / `const` | `REQUEST_ENUM_RESTRICTED`, `REQUEST_ENUM_VALUE_REMOVED`, `RESPONSE_ENUM_RELAXED`, `RESPONSE_ENUM_VALUE_ADDED` | `REQUEST_ENUM_RELAXED`, `REQUEST_ENUM_VALUE_ADDED`, `RESPONSE_ENUM_RESTRICTED`, `RESPONSE_ENUM_VALUE_REMOVED` |
| Propiedades | `REQUEST_PROPERTY_REMOVED`, `REQUEST_REQUIRED_PROPERTY_ADDED`, `REQUEST_PROPERTY_BECAME_REQUIRED`, `RESPONSE_PROPERTY_REMOVED`, `RESPONSE_PROPERTY_ADDED`, `RESPONSE_REQUIRED_PROPERTY_BECAME_OPTIONAL` | `REQUEST_PROPERTY_ADDED`, `REQUEST_PROPERTY_BECAME_OPTIONAL`, `RESPONSE_PROPERTY_BECAME_REQUIRED` |
| Arrays (`items`) | `ARRAY_ITEMS_SCHEMA_ADDED` (request), `ARRAY_ITEMS_SCHEMA_REMOVED` (respuesta) | `ARRAY_ITEMS_SCHEMA_REMOVED` (request), `ARRAY_ITEMS_SCHEMA_ADDED` (respuesta) |
| `oneOf` / `anyOf` | `REQUEST_OPTION_REMOVED`, `RESPONSE_OPTION_ADDED`, `SCHEMA_COMPOSITION_CHANGED` | `REQUEST_OPTION_ADDED`, `RESPONSE_OPTION_REMOVED` |
| Paths y operaciones | `PATH_REMOVED`, `OPERATION_REMOVED` | `PATH_ADDED`, `OPERATION_ADDED` |
| Parámetros | `PARAMETER_REMOVED`, `REQUIRED_PARAMETER_ADDED`, `PARAMETER_BECAME_REQUIRED` | `OPTIONAL_PARAMETER_ADDED`, `PARAMETER_BECAME_OPTIONAL` |
| `requestBody` | `REQUEST_BODY_REMOVED`, `REQUEST_BODY_ADDED` (si es obligatorio), `REQUEST_BODY_BECAME_REQUIRED`, `REQUEST_MEDIA_TYPE_REMOVED` | `REQUEST_BODY_ADDED` (si es opcional), `REQUEST_BODY_BECAME_OPTIONAL`, `REQUEST_MEDIA_TYPE_ADDED` |
| Respuestas | `RESPONSE_REMOVED`, `RESPONSE_MEDIA_TYPE_REMOVED` | `RESPONSE_ADDED`, `RESPONSE_MEDIA_TYPE_ADDED` |

El catálogo completo con el significado de cada código, ejemplos y notas está en [`docs/reglas.md`](docs/reglas.md).

## Formatos de informe

- **Texto**: cabecera con `Base`, `Revision` y `Summary`; bloques `Breaking changes (N)` y `Non-breaking changes (N)` con código, localización y mensaje; `No differences detected.` si no hay cambios.
- **Markdown**: título, resumen y una tabla `Code | Location | Detail` por severidad; los caracteres `|` y los saltos de línea se escapan en las celdas.
- **JSON**: objeto con `base`, `revision`, `summary` (`breaking`, `non_breaking`, `total`) y `changes`, cada uno con `code`, `severity` (`BREAKING` o `NON_BREAKING`), `location` y `message`.

Las localizaciones son rutas con puntos que comienzan por `paths.<ruta>.<método>`, por ejemplo `paths./payments.post.requestBody.content.application/json.schema.properties.idempotencyKey`. Las propiedades se añaden con `.properties.<nombre>`, los elementos de array con `.items`, los parámetros con `.parameters.<in>.<nombre>` y los esquemas de parámetro con `.schema`. En texto y Markdown los cambios se agrupan por severidad (primero breaking); en JSON se conserva el orden estable por `location`.

## Uso como biblioteca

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

La API pública exportada en `specguard` incluye `Change`, `DiffReport`, `Severity`, `SpecError`, `compare_specs`, `load_spec` y `load_spec_text`.

## Datos de ejemplo

- `data/payments-v1.yaml`: contrato base ficticio con `/payments`, `/payments/{paymentId}` y `/payments/{paymentId}/refund`.
- `data/payments-v2.yaml`: revisión propuesta que elimina el endpoint de reembolso, añade `/refunds`, cambia el formato de `limit` (`int32` → `int64`), añade `tenantId` obligatorio, modifica enums, añade propiedades a respuestas, elimina la respuesta `400` de `POST /payments`, añade `429`/`409`, etc.

El informe resultante está verificado por las pruebas: 13 breaking, 11 non-breaking y 24 cambios en total, con código de salida `4`.

## Estructura

- `src/specguard/loader.py`: carga YAML/JSON y validación estructural mínima.
- `src/specguard/resolver.py`: punteros JSON locales, cadenas de `$ref` y composición `allOf`.
- `src/specguard/diff.py`: motor de comparación direccional.
- `src/specguard/models.py`: `Change`, `DiffReport` y `Severity`.
- `src/specguard/reports.py`: renderizadores de texto, Markdown y JSON.
- `src/specguard/cli.py`: interfaz de línea de comandos con Click.
- `src/specguard/errors.py`: `SpecError`.
- `data/`: contratos ficticios `payments-v1.yaml` y `payments-v2.yaml`.
- `output/`: destino del informe Markdown de `./run.sh`.
- `tests/`: pruebas de carga, resolución, diff de esquemas, diff de API, informes y CLI.
- `tests/casos_prueba.md`: catálogo de casos.
- `docs/funcionamiento.md`: flujo de procesamiento y diseño del motor (español).
- `docs/reglas.md`: catálogo completo de reglas de compatibilidad (español).

## Integración continua

El workflow `../.github/workflows/specguard-ci.yml` instala el proyecto en Python 3.11 y 3.12 y ejecuta `bash ./build.sh` y `bash ./check.sh` (ruff, formato, mypy estricto y pytest con cobertura mínima del 85 %).

## Límites conocidos

- Solo admite `$ref` locales dentro del mismo documento; las referencias externas, con `$id` o a otros ficheros producen un error de carga.
- No valida el documento contra el esquema oficial de OpenAPI: solo comprueba la estructura mínima (`openapi`, `paths`, claves de ruta y path items).
- Solo compara componentes alcanzables desde `paths`; los esquemas, parámetros o respuestas de `components` no referenciados se ignoran.
- No analiza `additionalProperties`, restricciones numéricas o de longitud (`minimum`, `maximum`, `pattern`, `minLength`, `maxLength`, etc.), cabeceras, cookies, `security`, `servers`, `callbacks`, `webhooks` ni `discriminator`.
- En `oneOf`/`anyOf` la comparación es estructural (conjunto de opciones por igualdad canónica), no semántica: no razona sobre exclusividad ni subsunción entre esquemas.
- La composición de `allOf` es superficial a nivel de esquema: fusiona propiedades y `required` y sobrescribe claves escalares, sin fusionar objetos anidados línea a línea.
- Los cambios en parámetros se comparan por `(in, name)`; los parámetros de path siempre se consideran obligatorios.
- Los medios de `requestBody` y respuestas se comparan por tipo de medio exacto (`application/json` no equivale a `application/problem+json`).
- La recursión está acotada por pares de `$ref` visitados y una profundidad máxima de 20 niveles.
- El informe refleja lo que declara el contrato; no comprueba el comportamiento real de un servidor.
- Los datos de ejemplo son ficticios.

## Licencia

MIT. Consulta `../LICENSE`.
