# Casos de prueba — SPECGUARD

Ejecuta `./check.sh` o `make test` desde el directorio `SPECGUARD`. Las pruebas usan ficheros temporales (`tmp_path`) y objetos en memoria; no modifican `data/` ni `output/` salvo el script de demostración `./run.sh`.

## Resultado esperado con los datos incluidos

Diff de `data/payments-v1.yaml` contra `data/payments-v2.yaml`:

- **13 cambios breaking, 11 non-breaking y 24 en total**.
- Código de salida con la política por defecto (`breaking`): `4`.
- Código de salida con `--fail-on never`: `0`. Con `--fail-on any`: `4`.
- Diff de `payments-v1.yaml` contra sí mismo: sin cambios y código `0` con cualquier política.

Cambios exactos en el orden estable por `location` (código, severidad, localización):

| # | Código | Severidad | Localización |
|---:|---|---|---|
| 1 | `OPTIONAL_PARAMETER_ADDED` | non-breaking | `paths./payments.get.parameters.query.cursor` |
| 2 | `REQUEST_FORMAT_CHANGED` | breaking | `paths./payments.get.parameters.query.limit.schema` |
| 3 | `REQUEST_ENUM_VALUE_REMOVED` | breaking | `paths./payments.get.parameters.query.status.schema` |
| 4 | `REQUEST_ENUM_VALUE_ADDED` | non-breaking | `paths./payments.get.parameters.query.status.schema` |
| 5 | `REQUIRED_PARAMETER_ADDED` | breaking | `paths./payments.get.parameters.query.tenantId` |
| 6 | `NULLABLE_REMOVED` | non-breaking | `paths./payments.get.responses.200.content.application/json.schema.properties.items.items.properties.description` |
| 7 | `RESPONSE_PROPERTY_ADDED` | breaking | `paths./payments.get.responses.200.content.application/json.schema.properties.items.items.properties.idempotencyKey` |
| 8 | `RESPONSE_ENUM_VALUE_REMOVED` | non-breaking | `paths./payments.get.responses.200.content.application/json.schema.properties.items.items.properties.status` |
| 9 | `RESPONSE_ENUM_VALUE_ADDED` | breaking | `paths./payments.get.responses.200.content.application/json.schema.properties.items.items.properties.status` |
| 10 | `RESPONSE_ADDED` | non-breaking | `paths./payments.get.responses.429` |
| 11 | `REQUEST_NULLABLE_REMOVED` | breaking | `paths./payments.post.requestBody.content.application/json.schema.properties.description` |
| 12 | `REQUEST_REQUIRED_PROPERTY_ADDED` | breaking | `paths./payments.post.requestBody.content.application/json.schema.properties.idempotencyKey` |
| 13 | `NULLABLE_REMOVED` | non-breaking | `paths./payments.post.responses.201.content.application/json.schema.properties.description` |
| 14 | `RESPONSE_PROPERTY_ADDED` | breaking | `paths./payments.post.responses.201.content.application/json.schema.properties.idempotencyKey` |
| 15 | `RESPONSE_ENUM_VALUE_REMOVED` | non-breaking | `paths./payments.post.responses.201.content.application/json.schema.properties.status` |
| 16 | `RESPONSE_ENUM_VALUE_ADDED` | breaking | `paths./payments.post.responses.201.content.application/json.schema.properties.status` |
| 17 | `RESPONSE_REMOVED` | breaking | `paths./payments.post.responses.400` |
| 18 | `RESPONSE_ADDED` | non-breaking | `paths./payments.post.responses.409` |
| 19 | `NULLABLE_REMOVED` | non-breaking | `paths./payments/{paymentId}.get.responses.200.content.application/json.schema.properties.description` |
| 20 | `RESPONSE_PROPERTY_ADDED` | breaking | `paths./payments/{paymentId}.get.responses.200.content.application/json.schema.properties.idempotencyKey` |
| 21 | `RESPONSE_ENUM_VALUE_REMOVED` | non-breaking | `paths./payments/{paymentId}.get.responses.200.content.application/json.schema.properties.status` |
| 22 | `RESPONSE_ENUM_VALUE_ADDED` | breaking | `paths./payments/{paymentId}.get.responses.200.content.application/json.schema.properties.status` |
| 23 | `PATH_REMOVED` | breaking | `paths./payments/{paymentId}/refund` |
| 24 | `PATH_ADDED` | non-breaking | `paths./refunds` |

`./run.sh` escribe `output/compatibility-report.md` con `--fail-on never` y después ejecuta el diff de texto con la política por defecto para capturar el código `4`.

## Cobertura automatizada

### Carga (`tests/test_loader.py`)

| Caso | Entrada / condición | Resultado esperado |
|---|---|---|
| YAML y JSON | Documentos equivalentes en ambos formatos | Se cargan y validan |
| Documentos inválidos (parametrizado) | Texto no mapeo, `openapi` ausente o `2.0`, `paths` no mapeo, clave de ruta sin `/` o no cadena, path item no mapeo, YAML roto | `SpecError` con fragmento de mensaje esperado |
| BOM UTF-8 | Fichero con BOM | Se lee correctamente |
| Fichero inexistente | Ruta que no existe | `SpecError` con `cannot read` |

### Resolución (`tests/test_resolver.py`)

| Caso | Entrada / condición | Resultado esperado |
|---|---|---|
| Punteros y escapes | `#/components/schemas/A~1B~0C/schemas/0` | Devuelve el nodo correcto |
| Errores de puntero (parametrizado) | Referencia externa, segmento inexistente, índice fuera de rango | `SpecError` |
| Cadena de `$ref` y hermanos | `A → B` con `description` hermana | Se resuelve y la hermana sobrescribe |
| Errores de `deref` | `$ref` a valor no mapeo, `$ref` externo | `SpecError` |
| `allOf` | Miembros con propiedades, `required` y claves escalares | Fusiona propiedades, une `required` en orden y gana el posterior |
| `allOf` anidado y nodos no mapeo | Miembro con `allOf`, nodo no mapeo | Fusión correcta y `{}` para no mapeo |
| Ciclo de esquema | `$ref` autorreferente y `allOf` autorreferente | Devuelve marcador `{"$ref": ...}` y conserva las claves ya expandidas |

### Diff de esquemas (`tests/test_diff_schema.py`)

| Caso | Entrada / condición | Resultado esperado |
|---|---|---|
| Esquemas idénticos | El mismo esquema en request y en response | Sin cambios |
| Tipos en request (parametrizado) | Conjunto base → revisión: restricción, ampliación, cualquier tipo, tipos mixtos | `REQUEST_TYPE_RESTRICTED` / `REQUEST_TYPE_WIDENED` con severidad y mensaje esperados |
| Tipos en response (parametrizado) | Igual que el anterior en respuesta | `RESPONSE_TYPE_WIDENED` (breaking) / `RESPONSE_TYPE_NARROWED` (non-breaking) |
| `nullable` | Añadir/quitar `nullable: true` en request y response | `NULLABLE_ADDED`, `REQUEST_NULLABLE_REMOVED`, `RESPONSE_NULLABLE_ADDED`, `NULLABLE_REMOVED` |
| `type: [string, "null"]` | OpenAPI 3.1 | Se trata como nulabilidad, no como cambio de tipo |
| `format` en request (parametrizado) | Añadir, quitar, cambiar `format` | `REQUEST_FORMAT_CHANGED` (breaking), `FORMAT_REMOVED` (non-breaking) |
| `format` en response (parametrizado) | Añadir, quitar, cambiar `format` | `FORMAT_ADDED` (non-breaking), `RESPONSE_FORMAT_CHANGED` (breaking) |
| Enums en request (parametrizado) | Sin enum → enum, enum → sin enum, valor añadido/eliminado, `const` | `REQUEST_ENUM_RESTRICTED`, `REQUEST_ENUM_RELAXED`, `REQUEST_ENUM_VALUE_ADDED/REMOVED` |
| Enums en response (parametrizado) | Igual en respuesta | Severidades invertidas para restricción/ampliación |
| Mensaje de enum | Valor eliminado/añadido | El mensaje muestra el valor en JSON |
| Propiedades en request | Eliminar, añadir opcional, añadir obligatoria, cambiar `required` | Códigos `REQUEST_*` con severidad correcta |
| Propiedades en response | Eliminar, añadir opcional/obligatoria, cambiar `required` | `RESPONSE_PROPERTY_ADDED` siempre breaking; transiciones de `required` con su severidad |
| Propiedad anidada | Cambio en propiedad de propiedad | Dirección heredada y localización `.properties.<nombre>.properties.<nombre>` |
| Arrays | `items` añadido, eliminado o modificado en request y response | `ARRAY_ITEMS_SCHEMA_ADDED/REMOVED` con severidad según dirección y cambios internos en `.items` |
| `oneOf` / `anyOf` | Opciones añadidas, eliminadas, reordenadas y modificadas | Códigos `REQUEST_OPTION_*` / `RESPONSE_OPTION_*`; el orden de opciones no genera cambios |
| Composición en un solo lado | `oneOf` solo en base o solo en revisión | `SCHEMA_COMPOSITION_CHANGED` (breaking) |
| `$ref` por documento | Mismo nombre de componente con destino distinto en cada spec | Cada referencia se resuelve contra su propio documento |
| `allOf` en ambos documentos | Composición con cambios en miembros | Se expande antes de comparar y se detectan los cambios |
| Esquema recursivo | `$ref` cíclico con cambio en una hoja | Termina y detecta el cambio una sola vez |
| Ciclo idéntico | Marcadores `$ref` iguales | Sin cambios |

### Diff de API (`tests/test_diff_api.py`)

| Caso | Entrada / condición | Resultado esperado |
|---|---|---|
| Rutas y operaciones | Ruta eliminada/añadida, método eliminado/añadido, claves no HTTP | `PATH_*`, `OPERATION_*` en orden de localización |
| Parámetros | Eliminar, añadir obligatorio/opcional, cambiar `required`, cambiar esquema, cambiar `in`/nombre | Códigos de parámetro y de esquema con dirección request |
| Parámetros de path y `$ref` | `parameters` en path item sobrescritos por los de operación; parámetros con `$ref` | Se combinan y dereferencian correctamente; `in: path` siempre obligatorio |
| Entradas malformadas | Elementos de `parameters` no mapeo o sin `name`/`in` | Se ignoran sin error |
| `requestBody` | Añadir opcional/obligatorio, eliminar, cambiar `required` | `REQUEST_BODY_ADDED` (severidad según `required`), `REQUEST_BODY_REMOVED`, `REQUEST_BODY_BECAME_REQUIRED/OPTIONAL` |
| Medios y esquema del cuerpo | Tipos de medio añadidos/eliminados y esquema común | `REQUEST_MEDIA_TYPE_ADDED/REMOVED` y cambios de esquema en dirección request |
| `requestBody` con `$ref` | `$ref` a componente distinto en cada documento | Se resuelve por documento |
| Respuestas | Añadir/eliminar códigos, añadir/eliminar medios, cambiar esquema | `RESPONSE_ADDED/REMOVED`, `RESPONSE_MEDIA_TYPE_ADDED/REMOVED` y cambios de esquema en dirección response |
| Respuesta con `$ref` | `$ref` a componente distinto en cada documento | Se resuelve por documento |
| Componentes no referenciados | Cambios en `components` que no alcanza ninguna operación | Se ignoran |

### Informes y CLI (`tests/test_reports_cli.py`)

| Caso | Entrada / condición | Resultado esperado |
|---|---|---|
| Datos de ejemplo | `compare_specs(load_spec(v1), load_spec(v2))` | 13/11/24, lista exacta de 24 cambios, localizaciones ordenadas, mensajes no vacíos; diff consigo mismo vacío |
| Informe vacío | `DiffReport(changes=())` | Texto y Markdown con `No differences detected.`; JSON con resumen a cero |
| Escape Markdown | Localización y mensaje con `|` | Se escapan como `\|` |
| Despacho de formatos | `render_report` con `text`, `markdown`, `json` | Cada formato empieza o parsea como se espera |
| CLI texto con ejemplo | `diff v1 v2` | Código `4`, resumen, bloques de severidad y `PATH_REMOVED` presentes |
| CLI JSON y Markdown | `--format json` y `--format markdown` | JSON parseable con base, revisión, resumen y primer cambio; Markdown con tabla |
| Políticas `--fail-on` | `never`, `any`, `breaking` sobre ejemplo y sobre specs idénticas | Códigos `0`/`4` según política y cambios |
| Solo cambios non-breaking | Spec con `PATH_ADDED` | `breaking` → `0`, `any` → `4`, `never` → `0` |
| `--output` | Informe Markdown a fichero | Código `0` con `never`, mensaje `Report written to`, fichero UTF-8 sin CRLF |
| Errores fatales | Fichero inexistente, YAML roto, Swagger 2.0, `$ref` externo, directorio de salida inexistente | Código `12` y mensaje `error: ...` en stderr/salida combinada |
| Versión, ayuda y uso | `--version`, `diff --help`, `diff` sin argumentos | Código `0` con versión/ayuda; código `2` por uso incorrecto |

## Comprobaciones manuales recomendadas

- Ejecutar `./run.sh` y confirmar `13 breaking, 11 non-breaking, 24 total`, el código `4` y la existencia de `output/compatibility-report.md`.
- Ejecutar `python -m specguard diff data/payments-v1.yaml data/payments-v1.yaml --fail-on any` y confirmar `No differences detected.` con código `0`.
- Ejecutar el diff con `--format json` y validar el JSON con un analizador.
- Comparar el informe Markdown generado con la tabla de cambios de este documento.

Los contratos y resultados de ejemplo son ficticios y no constituyen una validación de compatibilidad de una API real.
