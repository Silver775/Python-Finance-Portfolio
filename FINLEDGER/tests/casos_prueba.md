# Casos de prueba — FINLEDGER

Ejecuta `./check.sh` o `make test` desde el directorio `FINLEDGER`. Las pruebas usan bases de datos SQLite temporales (`tmp_path`) y no modifican `data/` ni `output/`.

## Resultado esperado con los datos incluidos

- `data/chart_of_accounts.csv`: 7 cuentas importadas, 0 rechazos.
- `data/transactions.csv`: 11 filas → 6 asientos importados, 1 duplicado omitido y 4 rechazos:
  - línea 8, `BAD-DATE`: `INVALID_DATE`;
  - línea 9, `BAD-ACC`: `UNKNOWN_DEBIT_ACCOUNT`;
  - línea 10, `BAD-SAME`: `SAME_ACCOUNT`;
  - línea 11, `BAD-AMT`: `INVALID_AMOUNT`.
- Balance equilibrado: débitos = créditos = `35222.50` EUR.
- Saldos por cuenta: `1000` = `29167.50`, `1100` = `0.00`, `2000` = `890.00`, `3000` = `25000.00`, `4000` = `4500.00`, `5000` = `1210.50`, `5100` = `12.00`.
- Extracto de `1000` del 2026-01-01 al 2026-01-31: saldo inicial `0.00`, saldo final `29167.50`.
- `verify`: `OK: ledger integrity verified (6 entries, 12 postings).`
- Código de retorno de la importación de ejemplo y de `./run.sh`: `4`.

## Cobertura automatizada

### Importes (`tests/test_money.py`)

| Caso | Entrada / condición | Resultado esperado |
|---|---|---|
| Entero | `25000` | `2500000` céntimos |
| Un decimal | `12.5` | `1250` céntimos |
| Dos decimales | `320.50` | `32050` céntimos |
| Espacios exteriores | `" 10.00 "` | `1000` céntimos |
| Formato inválido | `abc`, `1,50`, `1.234`, `-5.00`, vacío | `INVALID_AMOUNT` |
| Cero | `0`, `0.00` | `AMOUNT_MUST_BE_POSITIVE` |
| Límite superior | `999999999999` céntimos | Aceptado |
| Exceso | `10000000000.00` | `AMOUNT_TOO_LARGE` |
| Formato de salida | Positivo, negativo, con signo | Dos decimales y signo correcto |

### Dominio y servicio (`tests/test_service.py`)

| Caso | Entrada / condición | Resultado esperado |
|---|---|---|
| Alta de cuenta | Código en minúsculas, nombre con espacios | Normaliza código a mayúsculas y recorta nombre |
| Validación de cuenta | Código inválido, nombre vacío, nombre de 81 caracteres, tipo inválido | `INVALID_CODE`, `NAME_REQUIRED`, `NAME_TOO_LONG`, `INVALID_TYPE` |
| Cuenta duplicada | Mismo código dos veces | `DUPLICATE_ACCOUNT` |
| Asiento manual | Dos apuntes equilibrados con cuentas existentes | Asiento insertado y reflejado en el balance |
| Asientos sin `external_id` | Dos asientos manuales idénticos | Ambos se registran (los nulos no son únicos) |
| Validación de asiento | Menos de dos apuntes, cuenta inexistente, importe cero, desequilibrio, fecha inválida, descripción vacía o larga, `external_id` inválido | `TOO_FEW_POSTINGS`, `UNKNOWN_ACCOUNT`, `AMOUNT_MUST_BE_POSITIVE`, `UNBALANCED_ENTRY`, `INVALID_DATE`, `INVALID_DESCRIPTION`, `INVALID_EXTERNAL_ID` |
| Extracto con fechas | `--from` posterior al primer apunte y `--to` intermedio | Saldo inicial acumulado, solo apuntes del rango, saldo final correcto |
| Errores de extracto | Cuenta inexistente, fecha inválida, `from > to` | `UNKNOWN_ACCOUNT`, `INVALID_DATE`, `INVALID_DATE_RANGE` |
| Verificación con corrupción | Apunte con importe no positivo, asiento con un solo apunte, asiento desequilibrado, apunte huérfano | `verify` devuelve incidencias descriptivas |
| Verificación de integridad | Libro correcto | Lista vacía |

### Importaciones (`tests/test_imports.py`)

| Caso | Entrada / condición | Resultado esperado |
|---|---|---|
| Datos de ejemplo | `data/chart_of_accounts.csv` y `data/transactions.csv` | 7 cuentas; 6 importadas, 1 duplicada, 4 rechazos con códigos esperados; balance equilibrado |
| Idempotencia | Reimportar el mismo CSV con el mismo `source` | Todo se cuenta como duplicado omitido y no se crean asientos nuevos |
| Mismo `external_id`, otro `source` | Importar con `--source otro` | Se crea un asiento nuevo |
| Rechazos de cuentas | Fila vacía, 2 campos, 4 campos, código inválido, nombre vacío, tipo inválido, duplicada | Rechazos `EMPTY_ROW`, `EXPECTED_3_FIELDS`, `INVALID_CODE`, `NAME_REQUIRED`, `INVALID_TYPE`, `DUPLICATE_ACCOUNT`; CSV de rechazos con cabecera `line,code,reason` |
| Matriz de transacciones | Fila vacía, 5 campos, fecha inválida, fecha inexistente, descripción vacía, `external_id` inválido, importe inválido/cero/excesivo, cuenta de débito inexistente, cuenta de crédito inexistente, misma cuenta | Rechazos con el código correspondiente y CSV con cabecera `line,external_id,reason` |
| Error de lectura | CSV inexistente | `FatalError` / salida `12` |
| Error de escritura de rechazos | Ruta de rechazos en directorio inexistente | `FatalError` / salida `12` |

### CLI (`tests/test_cli.py`)

| Caso | Orden / condición | Resultado esperado |
|---|---|---|
| Inicialización y cuentas | `init`, `account add`, `account list`, `account list --json` | Código `0`; listado de texto y JSON correctos |
| Errores de cuentas | Cuenta duplicada, tipo inválido | Código `4` y mensaje `error CODIGO:` |
| Importación y reportes | `account import`, `import`, `trial-balance`, `statement`, `verify` | Código `0`/`4` según rechazos; salidas de texto y JSON con totales y saldos esperados |
| Asiento manual | `post` equilibrado y `post` desequilibrado | Código `0` y asiento creado; código `4` con `UNBALANCED_ENTRY` en desequilibrado |
| Verificación fallida | Base con un apunte corrupto | Código `4` e incidencias listadas |
| Errores fatales | CSV inexistente, base en directorio inválido, fichero de rechazos no escribible | Código `12` y prefijo `fatal:` |
| Versión | `--version` | Muestra `finledger 1.0.0` |

## Comprobaciones manuales recomendadas

- Ejecutar `./run.sh` y confirmar el resumen, el balance, el extracto y `verify` mostrados en el README.
- Reimportar `data/transactions.csv` sobre la misma base: las 7 filas válidas deben contarse como duplicadas omitidas y persistir los 4 rechazos.
- Revisar `output/rejected_transactions.csv` tras `./run.sh`.
- Abrir la base con `sqlite3 output/demo.db "PRAGMA user_version;"` y comprobar que devuelve `1`.
- Probar `statement` sin `--from`/`--to` y con una cuenta sin movimientos.

Los datos y resultados de estas pruebas son ficticios y no constituyen una validación contable, fiscal ni regulatoria.
