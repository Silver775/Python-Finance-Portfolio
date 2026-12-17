# Changelog — SPECGUARD

## 1.0.0 — versión inicial

- Carga de documentos OpenAPI 3.x en YAML o JSON (UTF-8 con o sin BOM) con validación estructural mínima.
- Resolución de referencias locales `#/...` con punteros JSON (escapes `~0`/`~1` e índices de lista), cadenas de `$ref` y expansión de `allOf`.
- Motor de diff direccional para esquemas de request y de respuesta: tipos, `nullable`, `format`, `enum`/`const`, propiedades, `required`, arrays, `oneOf`/`anyOf`.
- Comparación de rutas, operaciones HTTP, parámetros (incluidos los de nivel de path), `requestBody`, tipos de medio y respuestas.
- Clasificación determinista de cambios en `BREAKING` y `NON_BREAKING` con localizaciones estables ordenadas por ruta.
- Informes en texto, Markdown y JSON; escritura opcional a fichero con `--output`.
- Política de salida configurable con `--fail-on breaking|any|never`.
- CLI con Click y códigos de retorno `0`, `4`, `12` y `2`.
- API de biblioteca con `load_spec`, `load_spec_text`, `compare_specs`, `DiffReport`, `Change`, `Severity` y `SpecError`.
- Contratos ficticios de ejemplo `payments-v1.yaml` y `payments-v2.yaml` con 13 cambios breaking, 11 non-breaking y 24 en total.
- Scripts `build.sh`, `check.sh`, `run.sh` y `Makefile`.
- Pruebas de carga, resolución, diff de esquemas, diff de API, informes y CLI con cobertura mínima exigida del 85 %.
- Documentación en español e inglés, guía de funcionamiento, catálogo de reglas y catálogo de casos de prueba.
- Workflow de integración continua para Python 3.11 y 3.12.
