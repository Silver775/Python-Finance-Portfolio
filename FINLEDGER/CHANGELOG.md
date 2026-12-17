# Changelog — FINLEDGER

## 1.0.0 — versión inicial

- Núcleo de contabilidad por partida doble con asientos y apuntes inmutables.
- Importes en unidades menores enteras con análisis estricto y límite de 12 dígitos en céntimos.
- Plan de cuentas con tipos `ASSET`, `LIABILITY`, `EQUITY`, `INCOME` y `EXPENSE` y saldo en dirección normal.
- Persistencia SQLite con claves foráneas, versión de esquema y transacciones `BEGIN IMMEDIATE`.
- Importación CSV de cuentas y transacciones con rechazos por fila y fichero de rechazos opcional.
- Idempotencia de transacciones por `(source, external_id)`; los duplicados se omiten sin error.
- Asiento manual equilibrado mediante `post`, con débitos y créditos repetibles.
- Balance de sumas y saldos y extracto de cuenta con saldo inicial, saldo corriente y filtro de fechas.
- Verificación de integridad del libro (`verify`) con detección de asientos incompletos, desequilibrados, importes no positivos, apuntes huérfanos y cuentas inexistentes.
- Salida de texto y JSON en cuentas, balance y extracto.
- CLI con códigos de retorno `0`, `4`, `12` y errores de uso `2`.
- Datos ficticios de ejemplo, scripts `build.sh`, `check.sh`, `run.sh` y `Makefile`.
- Pruebas unitarias, de importación, de servicio y de CLI con cobertura mínima exigida del 85 %.
- Documentación en español e inglés, guía funcional, notas de arquitectura y catálogo de casos de prueba.
- Workflow de integración continua para Python 3.11 y 3.12.
