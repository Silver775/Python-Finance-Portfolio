# FINLEDGER

**[Read this documentation in English](README.en.md)**

**Núcleo de contabilidad por partida doble con SQLite, importación CSV idempotente y CLI**

FINLEDGER es una biblioteca Python y una herramienta de línea de comandos que registra asientos contables por partida doble, importa planes de cuentas y transacciones desde CSV, rechaza filas inválidas con motivos estables y genera balance de sumas y saldos, extractos de cuenta y una verificación de integridad del libro.

> Proyecto educativo de portfolio. Usa datos ficticios y no implementa normativa contable, fiscal, cierres de ejercicio, multimoneda ni auditoría. No es un sistema contable de producción.

## Funcionalidad

- Contabilidad por partida doble: cada asiento tiene dos o más apuntes y los débitos deben igualar a los créditos.
- Importes en unidades menores enteras (céntimos de euro); nunca se usa coma flotante para el dinero.
- Plan de cuentas con cinco tipos: `ASSET`, `LIABILITY`, `EQUITY`, `INCOME` y `EXPENSE`.
- Importación CSV de cuentas y de transacciones con cabecera inexistente y validación fila a fila.
- Idempotencia por `(source, external_id)` en la importación de transacciones: una fila ya importada se omite como duplicada.
- Fichero de rechazos CSV opcional con `line,code,reason` o `line,external_id,reason`.
- Balance de sumas y saldos con débitos, créditos y saldo en la dirección normal de cada cuenta.
- Extracto de cuenta con saldo inicial, saldo corriente y filtro inclusivo por fechas.
- Verificación de invariantes del libro (`verify`): asientos con menos de dos apuntes, asientos desequilibrados, importes no positivos, apuntes huérfanos y cuentas inexistentes.
- Salida de texto y JSON (`--json`) en `account list`, `trial-balance` y `statement`.
- Códigos de retorno diferenciados: `0`, `4` y `12`.
- Sin dependencias de ejecución: solo la biblioteca estándar de Python.

## Requisitos y ejecución

Requiere Python 3.11 o superior y Bash para los scripts. Desde este directorio:

```bash
python -m pip install -e ".[dev]"
./build.sh
./run.sh
./check.sh
```

`./build.sh` comprueba la versión de Python y compila `src` y `tests`. `./check.sh` ejecuta `ruff check`, `ruff format --check`, `mypy --strict` y `pytest` con cobertura mínima del 85 %. `./run.sh` no necesita instalación previa porque añade `src/` a `PYTHONPATH`, y usa `PYTHON` si está definida (por ejemplo, el intérprete de un entorno virtual).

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

Con los datos de ejemplo incluidos:

- `data/chart_of_accounts.csv`: 7 cuentas válidas.
- `data/transactions.csv`: 11 filas → 6 asientos importados, 1 duplicado omitido y 4 filas rechazadas (`INVALID_DATE`, `UNKNOWN_DEBIT_ACCOUNT`, `SAME_ACCOUNT`, `INVALID_AMOUNT`).
- El balance de sumas y saldos está equilibrado con débitos = créditos = `35222.50` EUR.
- `verify` confirma `6 entries, 12 postings`.
- `./run.sh` termina con código `4` porque la importación de ejemplo contiene rechazos; es el resultado esperado.

## Uso de la CLI

Tras instalar el paquete está disponible `finledger`; sin instalar puede usarse `python -m finledger` con `PYTHONPATH=src`. Todas las órdenes aceptan `--db RUTA` y `finledger --version` muestra la versión.

| Orden | Descripción |
|---|---|
| `init --db DB` | Crea el esquema si no existe o valida la versión del esquema. |
| `account add --db DB --code C --name N --type T` | Añade una cuenta al plan de cuentas. |
| `account import --db DB --csv F [--rejects R]` | Importa cuentas desde CSV; las filas inválidas se rechazan sin abortar el lote. |
| `account list --db DB [--json]` | Lista las cuentas ordenadas por código. |
| `import --db DB --csv F [--rejects R] [--source S]` | Importa transacciones desde CSV con idempotencia por `(source, external_id)`. |
| `post --db DB --date AAAA-MM-DD --description D --debit C:IMPORTE --credit C:IMPORTE [--external-id ID]` | Registra un asiento manual equilibrado; `--debit` y `--credit` pueden repetirse. |
| `trial-balance --db DB [--json]` | Imprime el balance de sumas y saldos. |
| `statement --db DB --account C [--from AAAA-MM-DD] [--to AAAA-MM-DD] [--json]` | Imprime el extracto de una cuenta con saldo inicial y corriente. |
| `verify --db DB` | Comprueba las invariantes del libro y devuelve `4` si encuentra problemas. |

Ejemplos:

```bash
python -m finledger init --db output/demo.db
python -m finledger account import --db output/demo.db --csv data/chart_of_accounts.csv
python -m finledger import --db output/demo.db --csv data/transactions.csv --rejects output/rejected_transactions.csv
python -m finledger trial-balance --db output/demo.db
python -m finledger statement --db output/demo.db --account 1000 --from 2026-01-01 --to 2026-01-31
python -m finledger verify --db output/demo.db
python -m finledger post --db output/demo.db --date 2026-01-25 \
  --description "Consulting invoice INV-1002" --debit 1100:1200.00 --credit 4000:1200.00
```

La CLI usa `argparse`; los errores de uso de argumentos terminan con código `2`. Los errores de dominio se escriben en `stderr` como `error CODIGO: mensaje` y terminan con código `4`. Los errores fatales de fichero, base de datos o escritura se escriben como `fatal: mensaje` y terminan con código `12`.

## Formatos de entrada CSV

Ambos ficheros son CSV sin cabecera, codificados en UTF-8 (se acepta BOM) y sin límite de columnas adicionales: una fila con un número de campos distinto del esperado se rechaza.

### Cuentas (`account import`)

```text
code,name,type
1000,Cash,ASSET
```

| Campo | Regla |
|---|---|
| `code` | 1 a 12 caracteres `[A-Z0-9._-]` que empiezan por letra o dígito; se normaliza a mayúsculas. |
| `name` | Obligatorio; hasta 80 caracteres. |
| `type` | `ASSET`, `LIABILITY`, `EQUITY`, `INCOME` o `EXPENSE` (sin distinguir mayúsculas). |

Una cuenta duplicada se rechaza con `DUPLICATE_ACCOUNT`. El CSV de rechazos usa la cabecera `line,code,reason`.

### Transacciones (`import`)

```text
date,description,external_id,debit_account,credit_account,amount
2026-01-02,Opening capital,OPEN-001,1000,3000,25000.00
```

| Campo | Regla |
|---|---|
| `date` | Fecha real en formato `AAAA-MM-DD`. |
| `description` | Obligatoria; hasta 120 caracteres. |
| `external_id` | 1 a 40 caracteres `[A-Za-z0-9._:-]` que empiezan por letra o dígito; identifica la fila dentro del `source`. |
| `debit_account` | Código de cuenta existente que recibe el débito. |
| `credit_account` | Código de cuenta existente que recibe el crédito; no puede ser igual a la de débito. |
| `amount` | Decimal positivo con hasta dos decimales, por ejemplo `4500.00` o `12.5`; máximo 12 dígitos en céntimos (`999999999999`). |

Cada fila válida crea un asiento con dos apuntes: débito en `debit_account` y crédito en `credit_account` por el mismo importe. `--source` (por defecto `csv`) permite separar orígenes; la pareja `(source, external_id)` es única y una fila ya registrada se cuenta como duplicada omitida. El CSV de rechazos usa la cabecera `line,external_id,reason`.

### Motivos de rechazo

| Código | Ámbito | Significado |
|---|---|---|
| `EMPTY_ROW` | Ambos | Fila vacía o solo con espacios. |
| `EXPECTED_3_FIELDS` / `EXPECTED_6_FIELDS` | Cuentas / transacciones | Número de campos distinto del esperado. |
| `INVALID_CODE` | Cuentas | Código con formato inválido. |
| `NAME_REQUIRED` / `NAME_TOO_LONG` | Cuentas | Nombre vacío o de más de 80 caracteres. |
| `INVALID_TYPE` | Cuentas | Tipo de cuenta no admitido. |
| `DUPLICATE_ACCOUNT` | Cuentas | La cuenta ya existe. |
| `INVALID_DATE` | Transacciones | Formato incorrecto o fecha inexistente. |
| `INVALID_DESCRIPTION` | Transacciones | Descripción vacía o de más de 120 caracteres. |
| `INVALID_EXTERNAL_ID` | Transacciones | Identificador externo inválido. |
| `INVALID_AMOUNT` | Transacciones | Importe no numérico, negativo o con más de dos decimales. |
| `AMOUNT_MUST_BE_POSITIVE` | Transacciones / `post` | Importe igual a cero. |
| `AMOUNT_TOO_LARGE` | Transacciones / `post` | Importe superior a 12 dígitos en céntimos. |
| `UNKNOWN_DEBIT_ACCOUNT` / `UNKNOWN_CREDIT_ACCOUNT` | Transacciones | La cuenta de débito o crédito no existe. |
| `SAME_ACCOUNT` | Transacciones | Débito y crédito usan la misma cuenta. |

`post` valida además `TOO_FEW_POSTINGS`, `UNKNOWN_ACCOUNT`, `UNBALANCED_ENTRY`, `INVALID_SOURCE` e `INVALID_EXTERNAL_ID`, y salida de `statement` valida `INVALID_DATE_RANGE`.

## Reportes

- **Balance de sumas y saldos** (`trial-balance`): una fila por cuenta con débitos, créditos y saldo. El saldo se expresa en la dirección normal: positivo para `ASSET` y `EXPENSE` cuando el neto deudor es positivo, y para `LIABILITY`, `EQUITY` e `INCOME` cuando el neto acreedor es positivo. Incluye totales y el indicador `Balanced`.
- **Extracto** (`statement`): apuntes de la cuenta ordenados por fecha, asiento y apunte. Si se indica `--from`, el saldo inicial recoge los apuntes anteriores a esa fecha; el saldo corriente se calcula en la dirección normal de la cuenta. El rango es inclusivo.
- **Verificación** (`verify`): informa de asientos con menos de dos apuntes, asientos con débitos distintos de créditos, apuntes con importe no positivo, apuntes que referencian asientos inexistentes y apuntes que referencian cuentas inexistentes. Detecta problemas, no repara datos.

La salida JSON de `trial-balance` y `statement` usa importes en unidades menores (`*_minor`) e incluye los mismos datos que la salida de texto.

## Códigos de retorno

| Código | Significado |
|---:|---|
| `0` | Orden completada sin rechazos ni infracciones de política. |
| `4` | Error de dominio, lote con una o más filas rechazadas, asiento inválido o problemas detectados por `verify`. |
| `12` | Error fatal: base de datos, lectura/escritura de ficheros, directorio o configuración. |
| `2` | Error de uso de argumentos de `argparse`. |

## Estructura

- `src/finledger/money.py`: análisis y formato estricto de importes en céntimos.
- `src/finledger/models.py`: modelos inmutables del dominio.
- `src/finledger/db.py`: conexión SQLite, esquema y transacciones.
- `src/finledger/repository.py`: todo el SQL del proyecto.
- `src/finledger/service.py`: reglas de negocio, importaciones y reportes.
- `src/finledger/reports.py`: renderizadores de texto y JSON.
- `src/finledger/cli.py`: interfaz de línea de comandos.
- `src/finledger/errors.py`: jerarquía de errores.
- `data/`: plan de cuentas y transacciones ficticias.
- `output/`: destino de la base de datos y rechazos del script de demostración.
- `tests/`: pruebas unitarias, de importación, de servicio y de CLI.
- `tests/casos_prueba.md`: catálogo de casos.
- `docs/funcionamiento.md`: reglas y flujo de procesamiento (español).
- `docs/arquitectura.md`: diseño de capas, persistencia y pruebas (español).

## Integración continua

El workflow `../.github/workflows/finledger-ci.yml` instala el proyecto en Python 3.11 y 3.12, ejecuta `bash ./build.sh` y `bash ./check.sh` (ruff, formato, mypy estricto y pytest con cobertura mínima del 85 %).

## Límites conocidos

- Una sola divisa etiquetada como `EUR`; no hay conversión ni cuentas en otras divisas.
- SQLite local y un único proceso; no hay bloqueo distribuido ni servidor de base de datos.
- Sin autenticación, usuarios, permisos, auditoría de cambios ni interfaz web.
- No hay cierre de periodo, anulación o edición de asientos; los asientos no se modifican una vez registrados.
- La importación CSV crea asientos de dos apuntes por fila; los asientos con más de dos apuntes solo se crean con `post` o desde la biblioteca.
- Las filas válidas de un lote se confirman aunque otras filas se rechacen; no es una importación todo o nada.
- `verify` detecta inconsistencias, pero no las corrige.
- No es una validación contable, fiscal o regulatoria ni sustituye a un ERP.
- Los datos de ejemplo son ficticios.

## Licencia

MIT. Consulta `../LICENSE`.
