# Funcionamiento de FINLEDGER

Este documento describe las reglas de negocio, el flujo de procesamiento y los criterios de aceptación y rechazo de FINLEDGER. Todo el comportamiento descrito está cubierto por la suite de pruebas automatizada.

## 1. Modelo contable

FINLEDGER registra **asientos** (`entries`) compuestos por **apuntes** (`postings`). Cada apunte pertenece a una cuenta del plan de cuentas y tiene una dirección (`DEBIT` o `CREDIT`) y un importe positivo en unidades menores enteras.

Reglas estructurales:

1. Toda cuenta debe existir antes de recibir apuntes; SQLite aplica la clave foránea `postings.account_code -> accounts.code`.
2. Un asiento debe tener al menos dos apuntes y la suma de débitos debe igualar la suma de créditos. La comprobación se realiza antes de abrir la transacción de escritura.
3. Los importes son siempre mayores que cero y no superan `999999999999` céntimos (12 dígitos).
4. Los asientos no se modifican ni se eliminan desde la CLI. La base de datos conserva el registro histórico.
5. Cada asiento se guarda con fecha (`AAAA-MM-DD`), descripción, origen (`source`, por defecto `csv` o `manual`) y un `external_id` opcional. La pareja `(source, external_id)` es única cuando `external_id` no es nulo; SQLite permite varios nulos.

### Tipos de cuenta y dirección normal

| Tipo | Aumenta con | Saldo en balance |
|---|---|---|
| `ASSET` | Débito | `debits - credits` |
| `EXPENSE` | Débito | `debits - credits` |
| `LIABILITY` | Crédito | `credits - debits` |
| `EQUITY` | Crédito | `credits - debits` |
| `INCOME` | Crédito | `credits - debits` |

`TrialBalanceRow.net_minor` es siempre `debits - credits`; `balance_minor` aplica la dirección normal. En el extracto, un apunte aumenta el saldo cuando su dirección coincide con la dirección normal de la cuenta y lo disminuye en caso contrario.

## 2. Importes

`parse_amount_to_minor` acepta únicamente cadenas que cumplen `^[0-9]+(?:\.[0-9]{1,2})?$` tras recortar espacios exteriores:

- `25000` → `2500000`
- `25000.5` → `2500050`
- `25000.50` → `2500050`
- `-5.00`, `1,50`, `1.234`, `abc` o vacío → `INVALID_AMOUNT`
- `0` o `0.00` → `AMOUNT_MUST_BE_POSITIVE`
- Más de `999999999999` céntimos → `AMOUNT_TOO_LARGE`

El formato de salida usa siempre dos decimales (`format_minor`), sin separador de miles, y antepone `-` a los valores negativos.

## 3. Esquema y persistencia

La base de datos es un fichero SQLite local (o `:memory:` desde la biblioteca). Al abrirla se activa `PRAGMA foreign_keys = ON` y se crea el directorio padre si es necesario. `init_schema` usa `PRAGMA user_version` para versionar el esquema:

- versión `0`: crea las tablas e índices y fija la versión `1`;
- versión `1`: no hace nada;
- cualquier otra versión: error fatal.

Tablas:

| Tabla | Columnas relevantes | Restricciones |
|---|---|---|
| `accounts` | `code`, `name`, `account_type`, `created_at` | `code` es clave primaria; `CHECK` sobre el tipo. |
| `entries` | `id`, `entry_date`, `description`, `source`, `external_id`, `created_at` | `UNIQUE (source, external_id)`. |
| `postings` | `id`, `entry_id`, `account_code`, `direction`, `amount_minor` | Claves foráneas a `entries` y `accounts`; `CHECK` de dirección e importe positivo. |

Toda escritura se ejecuta dentro de `transaction()` (`BEGIN IMMEDIATE` … `COMMIT`, con `ROLLBACK` ante cualquier excepción). Si el `COMMIT` falla, se revierte y se convierte en `FatalError`.

## 4. Validación de cuentas

`add_account` y la importación CSV comparten `_parse_account_fields`:

1. `code` se recorta y se pasa a mayúsculas; debe cumplir `^[A-Z0-9][A-Z0-9._-]{0,11}$`.
2. `name` se recorta; es obligatorio y no puede superar 80 caracteres.
3. `type` se recorta y se pasa a mayúsculas; debe ser uno de los cinco valores de `AccountType`.

En la importación, un código duplicado produce el rechazo `DUPLICATE_ACCOUNT` y no detiene el lote. En `account add` el duplicado es un error de dominio (`DUPLICATE_ACCOUNT`, salida `4`).

## 5. Importación de cuentas (`account import`)

El fichero es CSV sin cabecera, leído con `encoding="utf-8-sig"` y `csv.reader`. Para cada fila:

1. Si está vacía o solo contiene espacios → `EMPTY_ROW` (clave vacía).
2. Si no tiene exactamente 3 campos → `EXPECTED_3_FIELDS` (clave: primeros 12 caracteres del primer campo).
3. Se intenta `add_account`; si falla una validación o hay duplicado, se registra el rechazo con el código del `DomainError`.
4. Si es válida, se inserta y cuenta como importada.

El resumen devuelve `total_rows`, `imported`, `skipped_duplicates` (siempre `0` en cuentas) y la lista de rechazos. Si se indican `--rejects`, se escribe un CSV con cabecera `line,code,reason` donde `reason` es el código estable del rechazo. Un error de apertura, lectura CSV o escritura de rechazos es fatal (salida `12`). Si hay al menos un rechazo, la CLI termina con `4` aunque las filas válidas quedan confirmadas.

## 6. Importación de transacciones (`import`)

El fichero es CSV sin cabecera con exactamente 6 columnas:

```text
date,description,external_id,debit_account,credit_account,amount
```

Para cada fila:

1. Fila vacía → `EMPTY_ROW`.
2. Número de campos distinto de 6 → `EXPECTED_6_FIELDS` (clave: `external_id` truncado a 40 caracteres si la columna existe).
3. Validación de campos: fecha real (`INVALID_DATE`), descripción (`INVALID_DESCRIPTION`), identificador externo (`INVALID_EXTERNAL_ID`) e importe (`INVALID_AMOUNT`, `AMOUNT_MUST_BE_POSITIVE`, `AMOUNT_TOO_LARGE`).
4. Los códigos de cuenta se normalizan a mayúsculas. Si la cuenta de débito no existe → `UNKNOWN_DEBIT_ACCOUNT`; si la de crédito no existe → `UNKNOWN_CREDIT_ACCOUNT`; si son iguales → `SAME_ACCOUNT`.
5. Si ya existe un asiento con el mismo `(source, external_id)` → se incrementa `skipped_duplicates` y no se inserta nada.
6. Si no existe, se crea el asiento con dos apuntes (débito y crédito) por el importe indicado. Si una carrera provoca `DUPLICATE_ENTRY` en la inserción, también se cuenta como duplicado omitido.

El `source` se valida antes de abrir el fichero (`^[a-z0-9][a-z0-9_.-]{0,19}$`); un valor inválido es un error de dominio (`INVALID_SOURCE`, salida `4`), no un rechazo por fila. El CSV de rechazos tiene cabecera `line,external_id,reason`.

La idempotencia es por lote y por fila: volver a importar el mismo fichero con el mismo `source` no duplica asientos y cuenta todas las filas ya presentes como duplicadas omitidas. Cambiar `source` permite importar el mismo `external_id` como asientos distintos.

## 7. Asiento manual (`post`)

`post` recibe fecha, descripción, una o más parejas `--debit CUENTA:IMPORTE` y `--credit CUENTA:IMPORTE`, y opcionalmente `--external-id`. El flujo es:

1. Analizar cada apunte (`INVALID_POSTING` si falta `:`; los errores de importe conservan su código).
2. Validar fecha, descripción, `external_id` (si existe) y origen `manual`.
3. Exigir al menos dos apuntes (`TOO_FEW_POSTINGS`).
4. Normalizar códigos a mayúsculas, exigir importe positivo y comprobar que cada cuenta existe (`UNKNOWN_ACCOUNT`).
5. Exigir que la suma de débitos sea igual a la de créditos (`UNBALANCED_ENTRY`).
6. Insertar asiento y apuntes en una única transacción.

`--external-id` es único dentro del origen `manual`; repetirlo produce `DUPLICATE_ENTRY`. Sin `--external-id` pueden registrarse varios asientos idénticos.

## 8. Balance de sumas y saldos (`trial-balance`)

Una consulta con `LEFT JOIN` agrega los apuntes por cuenta, de modo que las cuentas sin movimientos aparecen con ceros. Para cada cuenta:

- `debits_minor`: suma de apuntes `DEBIT`;
- `credits_minor`: suma de apuntes `CREDIT`;
- `net_minor = debits_minor - credits_minor`;
- `balance_minor = net_minor` si el tipo es `ASSET` o `EXPENSE`, y `-net_minor` en caso contrario.

Los totales son la suma de débitos y créditos de todas las cuentas; `balanced` es verdadero cuando coinciden. La cabecera de texto indica la divisa `EUR`.

## 9. Extracto de cuenta (`statement`)

1. Se valida que la cuenta exista (`UNKNOWN_ACCOUNT`) y que las fechas opcionales tengan formato correcto (`INVALID_DATE`).
2. Si se indican ambas fechas y `from > to` → `INVALID_DATE_RANGE`.
3. Se recuperan los apuntes de la cuenta ordenados por `entry_date`, `entries.id` y `postings.id`.
4. Para cada apunte se calcula su variación (`+importe` si su dirección es la normal de la cuenta, `-importe` en caso contrario).
5. Los apuntes con fecha anterior a `--from` acumulan el saldo inicial y no se listan.
6. Los apuntes con fecha posterior a `--to` se ignoran.
7. Los apuntes dentro del rango actualizan el saldo corriente y se listan con su saldo resultante.

`opening_balance_minor` es cero si no se especifica `--from`. `closing_balance_minor` es el saldo corriente tras el último apunte incluido. La columna `REF` del texto muestra `external_id` o, si es nulo, el `source`.

## 10. Verificación de integridad (`verify`)

`verify` ejecuta consultas de solo lectura y devuelve una lista de problemas:

1. Asientos con menos de dos apuntes (`entry N: fewer than two postings`).
2. Asientos con débitos distintos de créditos (`entry N: unbalanced (...)`).
3. Apuntes con importe menor o igual que cero.
4. Apuntes cuyo `entry_id` no existe.
5. Apuntes cuya cuenta no existe.

Sin problemas imprime `OK: ledger integrity verified (N entries, M postings).` y devuelve `0`; con problemas imprime el recuento y cada incidencia y devuelve `4`. `verify` no modifica la base de datos.

## 11. Códigos de retorno y errores

| Situación | Salida | Canal |
|---|---:|---|
| Orden correcta sin rechazos | `0` | — |
| Error de dominio (`DomainError`) | `4` | `stderr` con `error CODIGO: mensaje` |
| Importación con filas rechazadas | `4` | Resumen en `stdout`; filas válidas confirmadas |
| `verify` con problemas | `4` | Lista en `stdout` |
| Error fatal (`FatalError`, `OSError`, `sqlite3.Error`) | `12` | `stderr` con `fatal: mensaje` |
| Argumentos inválidos de `argparse` | `2` | `stderr` de `argparse` |

Los errores de dominio en importaciones se convierten en rechazos por fila y no abortan el lote. Los errores de E/S al leer el CSV o al escribir el fichero de rechazos sí abortan con salida `12`.

## 12. Datos de ejemplo

`data/chart_of_accounts.csv` contiene 7 cuentas ficticias. `data/transactions.csv` contiene 11 filas:

| Línea | `external_id` | Resultado |
|---:|---|---|
| 1 | `OPEN-001` | Importada: aportación inicial 25000.00. |
| 2 | `INV-1001` | Importada: factura de consultoría 4500.00. |
| 3 | `PAY-1001` | Importada: cobro de la factura 4500.00. |
| 4 | `HOST-01` | Importada: alojamiento 320.50. |
| 5 | `FEE-01` | Importada: comisiones 12.00. |
| 6 | `BILL-77` | Importada: factura de proveedor 890.00. |
| 7 | `INV-1001` | Duplicada omitida. |
| 8 | `BAD-DATE` | Rechazada: `INVALID_DATE` (30 de febrero). |
| 9 | `BAD-ACC` | Rechazada: `UNKNOWN_DEBIT_ACCOUNT` (9999). |
| 10 | `BAD-SAME` | Rechazada: `SAME_ACCOUNT` (1000 → 1000). |
| 11 | `BAD-AMT` | Rechazada: `INVALID_AMOUNT` (-5.00). |

Resultado: 6 asientos, 12 apuntes, débitos = créditos = `35222.50`, saldo de `1000` igual a `29167.50` y código de salida `4` para la importación.
