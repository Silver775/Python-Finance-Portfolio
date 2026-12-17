# Catálogo de reglas de compatibilidad — SPECGUARD

Cada cambio detectado se describe con un **código** estable, una **severidad** (`BREAKING` o `NON_BREAKING`), una **localización** y un **mensaje** legible. La severidad depende de la dirección del esquema: en una **petición** (`request`) el cliente envía datos, por lo que restringir es breaking; en una **respuesta** (`response`) el cliente recibe datos, por lo que ampliar es breaking.

Convenciones de localización:

- `paths.<ruta>.<método>` es la base de una operación.
- Las propiedades añaden `.properties.<nombre>`; los elementos de array, `.items`.
- Los parámetros usan `.parameters.<in>.<nombre>` y su esquema añade `.schema`.
- El cuerpo usa `.requestBody`; los medios añaden `.content.<media>` y su esquema `.content.<media>.schema`.
- Las respuestas usan `.responses.<código>`; los medios añaden `.content.<media>` y su esquema `.content.<media>.schema`.
- Las composiciones añaden `.oneOf` o `.anyOf`.

Todos los códigos siguientes están implementados en `src/specguard/diff.py` y cubiertos por las pruebas de `tests/`.

## 1. Rutas y operaciones

| Código | Severidad | Cuándo se emite | Localización |
|---|---|---|---|
| `PATH_REMOVED` | breaking | Una ruta de `BASE` no existe en `REVISION`. | `paths.<ruta>` |
| `PATH_ADDED` | non-breaking | Una ruta de `REVISION` no existía en `BASE`. | `paths.<ruta>` |
| `OPERATION_REMOVED` | breaking | Un método HTTP existente en la ruta base desaparece. | `paths.<ruta>.<método>` |
| `OPERATION_ADDED` | non-breaking | Aparece un método HTTP nuevo en una ruta existente. | `paths.<ruta>.<método>` |

Métodos reconocidos: `delete`, `get`, `head`, `options`, `patch`, `post`, `put`, `trace`. Un método solo cuenta si su valor es un mapeo. Las claves `summary`, `description`, `servers` o `parameters` del path item no se comparan como operaciones.

Ejemplo: eliminar `GET /payments/{paymentId}/refund` produce `PATH_REMOVED` en `paths./payments/{paymentId}/refund`; añadir `GET /refunds` produce `PATH_ADDED` en `paths./refunds`.

## 2. Parámetros

Los parámetros del path item y de la operación se combinan por `(in, name)`; el de la operación prevalece. Un parámetro es obligatorio si `required: true` o si `in: path`.

| Código | Severidad | Cuándo se emite | Localización |
|---|---|---|---|
| `PARAMETER_REMOVED` | breaking | Un parámetro existente en `BASE` no está en `REVISION`. | `...parameters.<in>.<nombre>` |
| `REQUIRED_PARAMETER_ADDED` | breaking | Parámetro nuevo con `required: true` o `in: path`. | `...parameters.<in>.<nombre>` |
| `OPTIONAL_PARAMETER_ADDED` | non-breaking | Parámetro nuevo no obligatorio. | `...parameters.<in>.<nombre>` |
| `PARAMETER_BECAME_REQUIRED` | breaking | Parámetro común que pasa de opcional a obligatorio. | `...parameters.<in>.<nombre>` |
| `PARAMETER_BECAME_OPTIONAL` | non-breaking | Parámetro común que pasa de obligatorio a opcional (nunca para `in: path`). | `...parameters.<in>.<nombre>` |

Además, si cualquiera de los dos parámetros tiene `schema`, se comparan los esquemas con dirección **request** y localización `...schema`. Los códigos de esquema son los de las secciones 4 a 9.

Ejemplo: añadir `tenantId` con `required: true` en query produce `REQUIRED_PARAMETER_ADDED` en `paths./payments.get.parameters.query.tenantId`; añadir `cursor` opcional produce `OPTIONAL_PARAMETER_ADDED` en `paths./payments.get.parameters.query.cursor`.

Cambiar `in` o `name` se observa como un parámetro eliminado y otro añadido. Un elemento de `parameters` que no es mapeo o no tiene `name`/`in` como cadenas se ignora.

## 3. `requestBody`, tipos de medio y respuestas

### 3.1. Cuerpo de la petición

| Código | Severidad | Cuándo se emite | Localización |
|---|---|---|---|
| `REQUEST_BODY_ADDED` | breaking si `required: true`; non-breaking si no | Se añade `requestBody` a una operación que no lo tenía. | `...requestBody` |
| `REQUEST_BODY_REMOVED` | breaking | Una operación con `requestBody` deja de tenerlo. | `...requestBody` |
| `REQUEST_BODY_BECAME_REQUIRED` | breaking | `requestBody` común que pasa de no obligatorio a `required: true`. | `...requestBody` |
| `REQUEST_BODY_BECAME_OPTIONAL` | non-breaking | `requestBody` común que pasa de `required: true` a no obligatorio. | `...requestBody` |

Solo `required: true` cuenta como obligatorio; ausente o `false` equivalen a opcional.

### 3.2. Tipos de medio de la petición

Las claves de `content` se comparan literalmente.

| Código | Severidad | Cuándo se emite | Localización |
|---|---|---|---|
| `REQUEST_MEDIA_TYPE_REMOVED` | breaking | Un tipo de medio del cuerpo base no está en la revisión. | `...requestBody.content.<media>` |
| `REQUEST_MEDIA_TYPE_ADDED` | non-breaking | Un tipo de medio nuevo aparece en el cuerpo. | `...requestBody.content.<media>` |

Si un tipo de medio común tiene `schema` en cualquiera de los dos lados, los esquemas se comparan con dirección **request** en `...requestBody.content.<media>.schema`.

### 3.3. Respuestas

Las claves de `responses` se convierten a cadena y se ordenan lexicográficamente (`"200"`, `"404"`, `"default"`).

| Código | Severidad | Cuándo se emite | Localización |
|---|---|---|---|
| `RESPONSE_REMOVED` | breaking | Un código de respuesta de `BASE` no está en `REVISION`. | `...responses.<código>` |
| `RESPONSE_ADDED` | non-breaking | Aparece un código de respuesta nuevo. | `...responses.<código>` |
| `RESPONSE_MEDIA_TYPE_REMOVED` | breaking | Un tipo de medio de una respuesta común desaparece. | `...responses.<código>.content.<media>` |
| `RESPONSE_MEDIA_TYPE_ADDED` | non-breaking | Un tipo de medio nuevo aparece en una respuesta común. | `...responses.<código>.content.<media>` |

Si un tipo de medio común tiene `schema` en cualquiera de los dos lados, los esquemas se comparan con dirección **response** en `...responses.<código>.content.<media>.schema`.

Ejemplo: eliminar la respuesta `400` de `POST /payments` produce `RESPONSE_REMOVED` en `paths./payments.post.responses.400`; añadir `409` produce `RESPONSE_ADDED` en `paths./payments.post.responses.409`.

`description`, `headers` y `links` de las respuestas no se comparan.

## 4. Tipos

El conjunto de tipos de un esquema se obtiene de `type` (cadena o lista de cadenas). El tipo `"null"` dentro de una lista se interpreta como `nullable: true` y se retira del conjunto. La ausencia de `type` significa "cualquier tipo".

| Código | Severidad | Cuándo se emite | Dirección |
|---|---|---|---|
| `REQUEST_TYPE_RESTRICTED` | breaking | El request aceptaba cualquier tipo y ahora uno concreto, o pierde algún tipo del conjunto base. | request |
| `REQUEST_TYPE_WIDENED` | non-breaking | El request deja de restringir el tipo o gana tipos. | request |
| `RESPONSE_TYPE_NARROWED` | non-breaking | La respuesta deja de ser "cualquier tipo" o pierde tipos. | response |
| `RESPONSE_TYPE_WIDENED` | breaking | La respuesta deja de estar restringida a un tipo o gana tipos. | response |

Si en un mismo cambio hay tipos ganados y perdidos (por ejemplo `string` → `integer`), request emite solo `REQUEST_TYPE_RESTRICTED` y response solo `RESPONSE_TYPE_WIDENED`.

Ejemplo en request: `type: integer` → sin `type` es `REQUEST_TYPE_WIDENED` (non-breaking); sin `type` → `type: integer` es `REQUEST_TYPE_RESTRICTED` (breaking). Ejemplo en response: `type: string` → `type: [string, integer]` es `RESPONSE_TYPE_WIDENED` (breaking).

## 5. `nullable`

Se considera nullable si `nullable: true` o si `type` es una lista que contiene `"null"`.

| Código | Severidad | Cuándo se emite | Dirección |
|---|---|---|---|
| `NULLABLE_ADDED` | non-breaking | El request pasa de no nullable a nullable. | request |
| `REQUEST_NULLABLE_REMOVED` | breaking | El request pasa de nullable a no nullable. | request |
| `RESPONSE_NULLABLE_ADDED` | breaking | La respuesta pasa de no nullable a nullable. | response |
| `NULLABLE_REMOVED` | non-breaking | La respuesta pasa de nullable a no nullable. | response |

Ejemplo: `type: [string, "null"]` → `type: string` en una respuesta produce `NULLABLE_REMOVED` (non-breaking).

## 6. `format`

Solo se considera un `format` que sea cadena; cualquier otro valor equivale a ausente.

| Código | Severidad | Cuándo se emite | Dirección |
|---|---|---|---|
| `REQUEST_FORMAT_CHANGED` | breaking | El request añade un `format` o lo cambia por otro. | request |
| `FORMAT_REMOVED` | non-breaking | El request deja de exigir un `format`. | request |
| `FORMAT_ADDED` | non-breaking | La respuesta documenta un `format` que antes no tenía. | response |
| `RESPONSE_FORMAT_CHANGED` | breaking | La respuesta cambia o elimina un `format` existente. | response |

Ejemplo: `type: integer, format: int32` → `format: int64` en un parámetro de query produce `REQUEST_FORMAT_CHANGED` (breaking).

## 7. `enum` y `const`

Los valores se comparan por su representación JSON canónica. `const` tiene prioridad sobre `enum` y equivale a un enum de un solo valor.

| Código | Severidad | Cuándo se emite | Dirección |
|---|---|---|---|
| `REQUEST_ENUM_RESTRICTED` | breaking | El request pasa de no tener enum a tenerlo. | request |
| `REQUEST_ENUM_RELAXED` | non-breaking | El request deja de tener enum. | request |
| `REQUEST_ENUM_VALUE_REMOVED` | breaking | Un valor del enum base ya no está en la revisión. | request |
| `REQUEST_ENUM_VALUE_ADDED` | non-breaking | Aparece un valor nuevo en el enum del request. | request |
| `RESPONSE_ENUM_RESTRICTED` | non-breaking | La respuesta pasa de no tener enum a tenerlo. | response |
| `RESPONSE_ENUM_RELAXED` | breaking | La respuesta deja de tener enum; pueden llegar valores arbitrarios. | response |
| `RESPONSE_ENUM_VALUE_REMOVED` | non-breaking | Un valor del enum base ya no se devuelve. | response |
| `RESPONSE_ENUM_VALUE_ADDED` | breaking | La respuesta puede devolver un valor nuevo. | response |

Si ambos lados tienen enum, se emite un cambio por cada valor eliminado y otro por cada valor añadido, en la misma localización. Ejemplo: `failed` → `refunded` en query produce `REQUEST_ENUM_VALUE_REMOVED` y `REQUEST_ENUM_VALUE_ADDED`; en una respuesta produce `RESPONSE_ENUM_VALUE_REMOVED` (non-breaking) y `RESPONSE_ENUM_VALUE_ADDED` (breaking).

## 8. Propiedades de objeto

Solo se comparan propiedades si al menos uno de los dos esquemas tiene un mapeo `properties` no vacío. Los cambios de `required` se detectan para propiedades presentes en ambos mapeos.

| Código | Severidad | Cuándo se emite | Dirección |
|---|---|---|---|
| `REQUEST_PROPERTY_REMOVED` | breaking | Una propiedad del request base ya no se acepta. | request |
| `REQUEST_REQUIRED_PROPERTY_ADDED` | breaking | El request añade una propiedad nueva que además es obligatoria. | request |
| `REQUEST_PROPERTY_ADDED` | non-breaking | El request añade una propiedad nueva opcional. | request |
| `REQUEST_PROPERTY_BECAME_REQUIRED` | breaking | Una propiedad común del request pasa de opcional a obligatoria. | request |
| `REQUEST_PROPERTY_BECAME_OPTIONAL` | non-breaking | Una propiedad común del request pasa de obligatoria a opcional. | request |
| `RESPONSE_PROPERTY_REMOVED` | breaking | Una propiedad que la respuesta devolvía desaparece. | response |
| `RESPONSE_PROPERTY_ADDED` | breaking | La respuesta puede incluir una propiedad nueva (obligatoria u opcional). | response |
| `RESPONSE_PROPERTY_BECAME_REQUIRED` | non-breaking | Una propiedad común de la respuesta pasa a estar siempre presente. | response |
| `RESPONSE_REQUIRED_PROPERTY_BECAME_OPTIONAL` | breaking | Una propiedad común de la respuesta deja de estar garantizada. | response |

La localización de cada uno es `<location>.properties.<nombre>`. Tras evaluar el cambio de presencia de una propiedad común, se comparan sus esquemas con la misma dirección en esa localización.

Ejemplo: añadir `idempotencyKey` a `required` y a `properties` del request produce `REQUEST_REQUIRED_PROPERTY_ADDED`; añadirla a la respuesta produce `RESPONSE_PROPERTY_ADDED` aunque sea opcional, porque el cliente puede recibir un campo inesperado.

## 9. Arrays

Hay esquema de elementos cuando `items` es un mapeo.

| Código | Severidad | Cuándo se emite | Dirección |
|---|---|---|---|
| `ARRAY_ITEMS_SCHEMA_ADDED` | breaking | El request añade esquema de elementos; los elementos pasan a estar restringidos. | request |
| `ARRAY_ITEMS_SCHEMA_ADDED` | non-breaking | La respuesta añade esquema de elementos. | response |
| `ARRAY_ITEMS_SCHEMA_REMOVED` | non-breaking | El request deja de restringir los elementos del array. | request |
| `ARRAY_ITEMS_SCHEMA_REMOVED` | breaking | La respuesta deja de garantizar el esquema de sus elementos. | response |

La localización es `<location>.items`. Si ambos lados tienen `items` como mapeo, el esquema se compara recursivamente en esa localización. `items` en forma de lista o booleano se trata como ausente.

## 10. `oneOf` y `anyOf`

Cada palabra clave se evalúa por separado comparando el conjunto de opciones por su JSON canónico (el orden no importa; opciones escritas de forma distinta se consideran distintas).

| Código | Severidad | Cuándo se emite | Dirección |
|---|---|---|---|
| `SCHEMA_COMPOSITION_CHANGED` | breaking | La composición existe solo en uno de los dos esquemas (se añadió o se eliminó). | request y response |
| `REQUEST_OPTION_REMOVED` | breaking | Una opción de la composición del request ya no está. | request |
| `REQUEST_OPTION_ADDED` | non-breaking | Aparece una opción nueva en la composición del request. | request |
| `RESPONSE_OPTION_REMOVED` | non-breaking | Una opción de la composición de la respuesta ya no se devuelve. | response |
| `RESPONSE_OPTION_ADDED` | breaking | Aparece una opción nueva en la composición de la respuesta. | response |

La localización es `<location>.oneOf` o `<location>.anyOf`. El mensaje indica la palabra clave (`oneOf`/`anyOf`) y muestra la opción en JSON en los cambios de opciones.

## 11. Orden de emisión y localizaciones con varios cambios

El informe ordena los cambios por `location` de forma estable. Cuando una misma localización acumula varios cambios, el orden es el de evaluación del esquema: tipo, `nullable`, `format`, enum, propiedades (eliminadas, añadidas y comunes), arrays y composición. Por eso, por ejemplo, en un enum que cambia un valor se ve primero el valor eliminado y después el añadido si ambos afectan a la misma localización.

Ejemplo de localización completa:

```text
paths./payments.get.responses.200.content.application/json.schema.properties.items.items.properties.idempotencyKey
```

Indica: operación `GET /payments`, respuesta `200`, medio `application/json`, esquema de respuesta, propiedad `items` (array), sus elementos (`.items`) y, dentro de ellos, la propiedad `idempotencyKey`.
