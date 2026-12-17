# Funcionamiento de SPECGUARD

Este documento describe el flujo de procesamiento, las decisiones de clasificación y los criterios de salida de SPECGUARD. El catálogo completo de códigos y severidades está en [`reglas.md`](reglas.md).

## 1. Flujo general

```text
BASE (YAML/JSON) ──► load_spec ──► validación mínima ─┐
                                                       ├─► compare_specs ──► DiffReport
REVISION (YAML/JSON) ► load_spec ► validación mínima ─┘         │
                                                                ▼
                                          render_report (text | markdown | json)
                                                                │
                                                   stdout o --output PATH
                                                                │
                                                   política --fail-on
                                                                │
                                                   salida 0 / 4 (o 12/2 por error)
```

1. La CLI carga `BASE` y `REVISION` con `load_spec`.
2. `compare_specs` construye un `Resolver` por documento y compara rutas, operaciones y esquemas.
3. Los cambios se ordenan de forma estable por `location`.
4. El informe se renderiza y se escribe en `stdout` o en `--output`.
5. Solo después de escribir el informe se aplica la política de salida.

El motor es sin estado: no guarda caché, no accede a la red y no escribe nada salvo el fichero opcional de `--output`.

## 2. Carga y validación

`load_spec(path)` lee el fichero como `utf-8-sig` (acepta BOM) y llama a `load_spec_text`. El texto se analiza con `yaml.safe_load`, que acepta tanto YAML como JSON. Después, `validate_spec` comprueba únicamente lo que el motor necesita:

| Condición | Error (`SpecError`) |
|---|---|
| El fichero no se puede leer | `cannot read <ruta>: ...` |
| YAML/JSON mal formado | `<fuente>: invalid YAML/JSON: ...` |
| El documento no es un mapeo | `<fuente>: OpenAPI document must be a mapping` |
| `openapi` ausente, no es cadena o no empieza por `3.` | `<fuente>: only OpenAPI 3.x documents are supported ...` |
| `paths` presente y no es un mapeo | `<fuente>: 'paths' must be a mapping` |
| Clave de ruta que no es cadena o no empieza por `/` | `<fuente>: path keys must start with '/' ...` |
| Path item que no es un mapeo | `<fuente>: path item '<ruta>' must be a mapping` |

No se valida el documento contra el esquema oficial de OpenAPI: `components`, `info`, `servers`, `security`, etc. no se comprueban. Los duplicados de clave YAML no se detectan (el último valor prevalece, como en `yaml.safe_load`).

## 3. Resolución de referencias y `allOf`

Cada documento tiene su propio `Resolver`, de modo que un `$ref` de `BASE` nunca se resuelve contra `REVISION` ni al contrario.

### 3.1. `lookup(ref)`

- Solo se admiten referencias que empiezan por `#/`; cualquier otra (`common.yaml#/X`, `#foo`, URL) lanza `SpecError`.
- El puntero se parte por `/`; en cada segmento se sustituye `~1` por `/` y `~0` por `~`.
- Se recorren mapeos por clave y listas por índice numérico (`part.isdigit()` y dentro de rango).
- Un segmento inexistente lanza `SpecError: cannot resolve $ref ...`.

### 3.2. `deref(node)`

Para parámetros, path items, `requestBody` y respuestas:

- Devuelve una copia del mapeo si no hay `$ref` o no es cadena.
- Si hay `$ref`, sigue la cadena; un `$ref` repetido en la cadena devuelve `{"$ref": ref}` como marcador de ciclo.
- El destino debe ser un mapeo (`$ref ... does not point to an object`).
- Las claves hermanas de `$ref` (por ejemplo `description`) se superponen al destino resuelto.

### 3.3. `resolve_schema(node)`

Para esquemas:

- Si `$ref` es cadena, resuelve el destino y, si hay claves hermanas, las fusiona con el esquema resuelto mediante `_merge_schemas([base, siblings])`. Un `$ref` en la pila de resolución devuelve `{"$ref": ref}`.
- Si el nodo tiene `allOf` como lista, resuelve cada miembro y los fusiona en orden; después fusiona las claves propias del nodo (excluido `allOf`) como último miembro.
- `_merge_schemas` combina los mapeos de la siguiente forma:
  - `properties`: se fusionan por nombre; si dos miembros definen la misma propiedad, prevalece el posterior.
  - `required`: unión en orden de aparición, sin duplicados.
  - `allOf` anidado: se ignora en el nivel ya expandido.
  - cualquier otra clave (incluidos `enum`, `type`, `items`, `nullable`, `format`, `oneOf`...): la del miembro posterior sobrescribe a la anterior sin fusionar.
- La fusión es superficial: los objetos anidados dentro de una propiedad no se combinan entre sí.

Un esquema que no es mapeo se trata como `{}` (sin restricciones) en `resolve_schema`. La profundidad de expansión de `$ref`/`allOf` está acotada por el marcador de ciclo.

## 4. Diff direccional de esquemas

`_diff_schema` recibe dos nodos de esquema, la `location` actual, la dirección (`request` o `response`) y los resolvers de cada documento.

- El primer paso es resolver ambos esquemas con su resolver.
- Si ambos resultados son únicamente un marcador `{"$ref": R}` con la misma referencia `R`, no hay cambios.
- La dirección decide la severidad de cada regla. En **request** el cliente envía datos: restringir es breaking y ampliar es non-breaking. En **response** el cliente recibe datos: ampliar es breaking y restringir es non-breaking.
- Las subclaves de un esquema se comparan en este orden: tipo, `nullable`, `format`, `enum`/`const`, propiedades de objeto, `items` de array y `oneOf`/`anyOf`.

### 4.1. Tipos y `nullable`

`_type_info` obtiene el conjunto de tipos y la nulabilidad:

- `type: string` → `{"string"}`, no nullable.
- `type: [string, integer]` → `{"string", "integer"}`, no nullable.
- `type: [string, "null"]` → `{"string"}` y nullable (estilo OpenAPI 3.1).
- `nullable: true` → nullable aunque `type` no incluya `"null"`.
- `type` ausente (o no es cadena ni lista) → conjunto `None`, que significa "cualquier tipo".
- Valores de tipo no textuales dentro de una lista se convierten con `str`.

En request, perder tipos (o pasar de "cualquier tipo" a un tipo concreto) es `REQUEST_TYPE_RESTRICTED` (breaking); ganar tipos o eliminar la restricción es `REQUEST_TYPE_WIDENED` (non-breaking). Si en un mismo cambio hay tipos perdidos y ganados a la vez (por ejemplo `string` → `integer`), se emite solo la regla de restricción.

En respuesta, ganar tipos (o pasar de tipo concreto a "cualquier tipo") es `RESPONSE_TYPE_WIDENED` (breaking); perder tipos es `RESPONSE_TYPE_NARROWED` (non-breaking). Si hay tipos ganados y perdidos a la vez, se emite solo la regla de ampliación.

La nulabilidad se compara por separado:

| Cambio | Request | Response |
|---|---|---|
| No nullable → nullable | `NULLABLE_ADDED` (non-breaking) | `RESPONSE_NULLABLE_ADDED` (breaking) |
| Nullable → no nullable | `REQUEST_NULLABLE_REMOVED` (breaking) | `NULLABLE_REMOVED` (non-breaking) |

### 4.2. `format`

`format` solo se considera si es una cadena; cualquier otro valor equivale a ausente.

| Cambio | Request | Response |
|---|---|---|
| Ausente → presente | `REQUEST_FORMAT_CHANGED` (breaking) | `FORMAT_ADDED` (non-breaking) |
| Presente → ausente | `FORMAT_REMOVED` (non-breaking) | `RESPONSE_FORMAT_CHANGED` (breaking) |
| Presente → otro presente | `REQUEST_FORMAT_CHANGED` (breaking) | `RESPONSE_FORMAT_CHANGED` (breaking) |

### 4.3. `enum` y `const`

`_enum_values` obtiene un diccionario `representación canónica → valor original`:

- Si existe `const`, se usa como enum de un solo valor (aunque también haya `enum`).
- Si no, se usa `enum` cuando es lista.
- La clave canónica es JSON con claves ordenadas y sin espacios (`json.dumps(..., sort_keys=True, separators=(",", ":"))`), de modo que `1` y `1.0` o `"a"` y `"b"` se comparan por su representación JSON.
- Los mensajes muestran el valor original con `json.dumps(..., ensure_ascii=False, sort_keys=True)`.

| Cambio | Request | Response |
|---|---|---|
| Sin enum → con enum | `REQUEST_ENUM_RESTRICTED` (breaking) | `RESPONSE_ENUM_RESTRICTED` (non-breaking) |
| Con enum → sin enum | `REQUEST_ENUM_RELAXED` (non-breaking) | `RESPONSE_ENUM_RELAXED` (breaking) |
| Valor eliminado | `REQUEST_ENUM_VALUE_REMOVED` (breaking) | `RESPONSE_ENUM_VALUE_REMOVED` (non-breaking) |
| Valor añadido | `REQUEST_ENUM_VALUE_ADDED` (non-breaking) | `RESPONSE_ENUM_VALUE_ADDED` (breaking) |

Si ambos lados tienen enum, se emite un cambio por cada valor eliminado (recorriendo `BASE`) y otro por cada valor añadido (recorriendo `REVISION`). Cambiar `const: "a"` por `const: "b"` produce por tanto un valor eliminado y otro añadido en la misma `location`.

### 4.4. Propiedades de objeto

Solo se entra en este bloque si `BASE` o `REVISION` tienen un mapeo `properties` no vacío. `required` se convierte en conjunto de cadenas (si no es lista, conjunto vacío).

- **Propiedad eliminada** (en `BASE` pero no en `REVISION`):
  - request → `REQUEST_PROPERTY_REMOVED` (breaking);
  - response → `RESPONSE_PROPERTY_REMOVED` (breaking).
- **Propiedad nueva** (en `REVISION` pero no en `BASE`):
  - request, si está en `required` de la revisión → `REQUEST_REQUIRED_PROPERTY_ADDED` (breaking);
  - request, si no → `REQUEST_PROPERTY_ADDED` (non-breaking);
  - response, esté o no en `required` → `RESPONSE_PROPERTY_ADDED` (breaking), con el mensaje indicando si es `required` u `optional`.
- **Propiedad común**:
  - opcional → obligatoria: request `REQUEST_PROPERTY_BECAME_REQUIRED` (breaking); response `RESPONSE_PROPERTY_BECAME_REQUIRED` (non-breaking);
  - obligatoria → opcional: request `REQUEST_PROPERTY_BECAME_OPTIONAL` (non-breaking); response `RESPONSE_REQUIRED_PROPERTY_BECAME_OPTIONAL` (breaking);
  - después se compara el esquema de la propiedad con la misma dirección, `location` ampliada con `.properties.<nombre>` y profundidad incrementada.

Los nombres se recorren ordenados. Como `required` solo se cruza con propiedades presentes en ambos mapeos, un cambio de `required` sobre una propiedad que no está declarada en `properties` no genera cambios.

### 4.5. Arrays

Se considera que hay esquema de elementos cuando `items` es un mapeo.

- Solo en `BASE` → `ARRAY_ITEMS_SCHEMA_REMOVED` (request non-breaking, response breaking).
- Solo en `REVISION` → `ARRAY_ITEMS_SCHEMA_ADDED` (request breaking, response non-breaking).
- En ambos → se compara recursivamente el esquema en `<location>.items` con profundidad incrementada.

`items` con forma de lista, booleano u otro valor no mapeo se trata como ausente.

### 4.6. `oneOf` y `anyOf`

Cada palabra clave se evalúa por separado y de forma estructural:

- Si ninguno de los dos lados tiene una lista, se ignora.
- Si solo uno tiene lista → `SCHEMA_COMPOSITION_CHANGED` (breaking) en `<location>.<keyword>`, indicando si la composición se añadió o se eliminó.
- Si ambos tienen lista, las opciones se identifican por su JSON canónico:
  - opción en `BASE` y no en `REVISION`: request `REQUEST_OPTION_REMOVED` (breaking), response `RESPONSE_OPTION_REMOVED` (non-breaking);
  - opción en `REVISION` y no en `BASE`: request `REQUEST_OPTION_ADDED` (non-breaking), response `RESPONSE_OPTION_ADDED` (breaking).

No se razona sobre subsunción ni exclusividad: dos opciones equivalentes escritas de forma distinta se consideran distintas. El orden de las opciones no importa.

### 4.7. Límites de recursión

- La profundidad empieza en 0 y aumenta al entrar en propiedades e `items`; si supera 20, la comparación de ese nodo termina sin generar cambios.
- Cuando ambos nodos tienen `$ref` (cadena), el par de referencias se añade a `visited`; si el par ya estaba visitado, el nodo se omite. Esto corta esquemas recursivos.
- Los esquemas de parámetro, `requestBody` y respuestas inician su propia comparación con profundidad 0 y `visited` vacío.

## 5. Diff de la API

`compare_specs` recorre los dos documentos en tres niveles.

### 5.1. Rutas

- Claves de `paths` ausentes en la revisión (ordenadas) → `PATH_REMOVED` (breaking) en `paths.<ruta>`.
- Claves nuevas → `PATH_ADDED` (non-breaking).
- Claves comunes: se aplica `deref` a los path items; si alguno no es mapeo, se omite la ruta.

### 5.2. Operaciones

Los métodos reconocidos son `delete`, `get`, `head`, `options`, `patch`, `post`, `put` y `trace`. Un método cuenta como operación si su valor en el path item es un mapeo.

- Presente en `BASE` y no en `REVISION` → `OPERATION_REMOVED` (breaking) en `paths.<ruta>.<método>`.
- Ausente en `BASE` y presente en `REVISION` → `OPERATION_ADDED` (non-breaking).
- Presente en ambos → `_diff_operation`.

Claves del path item como `summary`, `description`, `servers` o `parameters` no generan cambios propios; los parámetros a nivel de path se incorporan al diff de cada operación.

### 5.3. Parámetros

Los parámetros de path item y de operación se combinan en un mapa `(in, name) → parámetro`; si coinciden, prevalece el de la operación. Cada entrada se dereferencia y se ignoran las que no son mapeo o no tienen `name` e `in` como cadenas.

Un parámetro es obligatorio si `required` es exactamente `true` o si `in` es `path`.

- Eliminado → `PARAMETER_REMOVED` (breaking).
- Nuevo obligatorio → `REQUIRED_PARAMETER_ADDED` (breaking).
- Nuevo opcional → `OPTIONAL_PARAMETER_ADDED` (non-breaking).
- Común:
  - opcional → obligatorio: `PARAMETER_BECAME_REQUIRED` (breaking);
  - obligatorio → opcional (salvo `in: path`): `PARAMETER_BECAME_OPTIONAL` (non-breaking).
- Si cualquiera de los dos tiene `schema`, se comparan ambos esquemas (el que falte se trata como `{}`) con dirección **request** en `<location>.schema`.

Cambiar el nombre o el lugar de un parámetro se ve como un parámetro eliminado y otro añadido. Las cabeceras y cookies se tratan igual que query/path si aparecen en `parameters`; no se comparan cabeceras declaradas en respuestas.

### 5.4. `requestBody`

Se dereferencia `requestBody`; ausente, `null` o no mapeo se considera ausente.

- Ausente → presente: `REQUEST_BODY_ADDED`, breaking si `required is True`, non-breaking en caso contrario.
- Presente → ausente: `REQUEST_BODY_REMOVED` (breaking).
- Presente en ambos:
  - `required` de falso a verdadero → `REQUEST_BODY_BECAME_REQUIRED` (breaking);
  - de verdadero a falso → `REQUEST_BODY_BECAME_OPTIONAL` (non-breaking);
  - tipos de medio (`content`) comparados por clave exacta y ordenados:
    - solo en `BASE` → `REQUEST_MEDIA_TYPE_REMOVED` (breaking);
    - solo en `REVISION` → `REQUEST_MEDIA_TYPE_ADDED` (non-breaking);
    - en ambos: si alguna de las dos entradas de medio tiene `schema`, se comparan los esquemas (el ausente como `{}`) con dirección **request** en `<location>.content.<media>.schema`.

`encoding`, `example`, `examples` y `schema` de medios distintos no generan cambios por sí solos; los tipos de medio se comparan literalmente (`application/json` no equivale a `application/problem+json`).

### 5.5. Respuestas

Las claves de `responses` se convierten a cadena (un `200` YAML equivale a `"200"`) y se ordenan lexicográficamente.

- Solo en `BASE` → `RESPONSE_REMOVED` (breaking).
- Solo en `REVISION` → `RESPONSE_ADDED` (non-breaking).
- En ambos: se dereferencia cada respuesta; si alguna no es mapeo, se omite. Los tipos de medio siguen el mismo patrón que el cuerpo de la petición, pero con las severidades de respuesta:
  - tipo de medio eliminado → `RESPONSE_MEDIA_TYPE_REMOVED` (breaking);
  - tipo de medio añadido → `RESPONSE_MEDIA_TYPE_ADDED` (non-breaking);
  - esquemas comunes → diff con dirección **response** en `<location>.content.<media>.schema`.

`description`, `headers` y `links` de las respuestas no se comparan.

## 6. Orden y formato del informe

Al final de `compare_specs`, `changes.sort(key=lambda item: item.location)` ordena de forma estable por `location`. Dentro de una misma localización se conserva el orden de emisión: tipo, `nullable`, `format`, enum, propiedades (eliminadas, añadidas, comunes), arrays y composición.

- **Texto**: cabecera `SpecGuard compatibility report`, `Base`, `Revision`, `Summary`; si no hay cambios, `No differences detected.`; si los hay, bloques `Breaking changes (N)` y `Non-breaking changes (N)` en ese orden (se omite el bloque vacío), con `  CODIGO  location` y el mensaje indentado. Termina con un salto de línea.
- **Markdown**: `## SpecGuard compatibility report`, lista de viñetas con base, revisión y resumen, y por severidad `### Breaking changes (N)` / `### Non-breaking changes (N)` con una tabla `| Code | Location | Detail |`. En las celdas, `|` se escapa como `\|` y los saltos de línea se sustituyen por un espacio. Termina con un salto de línea.
- **JSON**: objeto con `base`, `revision`, `summary` (`breaking`, `non_breaking`, `total`) y `changes` (lista de `{code, severity, location, message}` con `severity` igual a `BREAKING` o `NON_BREAKING`). Los cambios aparecen en el orden estable del informe, sin agrupar por severidad. Usa `ensure_ascii=False` y termina con un salto de línea.

La CLI muestra en `Base` y `Revision` la ruta tal como se pasó al comando (`str(Path)`), de modo que en Windows aparecen con `\`.

## 7. Política de salida y errores

| Código | Cuándo |
|---:|---|
| `0` | Sin cambios, o política `--fail-on` no infringida (`never`; `breaking` sin cambios breaking; `any` sin cambios). |
| `4` | `--fail-on breaking` con al menos un cambio breaking, o `--fail-on any` con al menos un cambio. |
| `12` | `SpecError` al cargar o resolver cualquiera de los dos documentos, o `OSError` al escribir `--output`. |
| `2` | Error de uso detectado por Click: opciones inválidas, argumentos ausentes, `--format`/`--fail-on` fuera de sus valores, ruta de salida que es un directorio. |

Los errores de carga se escriben en `stderr` como `error: <mensaje>`; los de escritura como `error: cannot write report <ruta>: <detalle>`. El informe se escribe antes de aplicar la política: con `--fail-on breaking` y cambios breaking, el informe sale por `stdout` (o se escribe en `--output`) y el proceso termina con `4`. Con `--output`, además se imprime `Report written to <ruta>` en `stdout`.

## 8. Datos de ejemplo

`data/payments-v1.yaml` (base, versión `1.0.0`) y `data/payments-v2.yaml` (revisión, versión `2.0.0`) son contratos ficticios de una API de pagos con `/payments`, `/payments/{paymentId}` y `/payments/{paymentId}/refund`.

Cambios principales de la revisión:

- `GET /payments`:
  - query `status`: `failed` → `refunded` (`REQUEST_ENUM_VALUE_REMOVED` + `REQUEST_ENUM_VALUE_ADDED`);
  - query `limit`: `int32` → `int64` (`REQUEST_FORMAT_CHANGED`);
  - query nueva `cursor` opcional (`OPTIONAL_PARAMETER_ADDED`);
  - query nueva `tenantId` obligatoria (`REQUIRED_PARAMETER_ADDED`);
  - respuesta `429` añadida (`RESPONSE_ADDED`);
  - respuesta `200`: `PaymentList.items[].description` deja de ser nullable (`NULLABLE_REMOVED`), se añade `idempotencyKey` a los elementos (`RESPONSE_PROPERTY_ADDED`) y `status` cambia `pending`/`settled`/`failed` por `pending`/`settled`/`refunded` (valor eliminado non-breaking + valor añadido breaking).
- `POST /payments`:
  - request `description` deja de admitir `null` (`REQUEST_NULLABLE_REMOVED`);
  - request añade `idempotencyKey` obligatoria (`REQUEST_REQUIRED_PROPERTY_ADDED`);
  - respuesta `201`: `description` deja de ser nullable, se añade `idempotencyKey` y cambia el enum de `status`;
  - se elimina la respuesta `400` (`RESPONSE_REMOVED`) y se añade `409` (`RESPONSE_ADDED`).
- `GET /payments/{paymentId}`:
  - respuesta `200`: `description` deja de ser nullable, se añade `idempotencyKey` y cambia el enum de `status`.
- Se elimina `/payments/{paymentId}/refund` (`PATH_REMOVED`) y se añade `/refunds` (`PATH_ADDED`).

Total verificado por las pruebas: **13 breaking, 11 non-breaking y 24 cambios**. Con `--fail-on breaking` (por defecto) la CLI termina con código `4`.
