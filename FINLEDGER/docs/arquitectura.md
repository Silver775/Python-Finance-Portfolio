# Arquitectura de FINLEDGER

## Visión general

FINLEDGER sigue una arquitectura en capas con dependencias unidireccionales hacia dentro: la CLI y los renderizadores dependen del servicio; el servicio depende del repositorio, el dominio y las utilidades de dinero; el repositorio es el único módulo que contiene SQL.

```text
cli.py ─────────────► service.py ─────────► repository.py ─────────► SQLite
   │                       │                      │
   │                       ├────────► models.py   └── usa db.py / errors.py
   │                       ├────────► money.py
   │                       └────────► db.py, errors.py
   └──► reports.py ──► models.py, money.py
```

| Módulo | Responsabilidad |
|---|---|
| `money.py` | Análisis estricto de importes a céntimos, límites y formato decimal. |
| `models.py` | Dataclasses inmutables (`Account`, `PostingDraft`, `TrialBalance`, `AccountStatement`, `ImportSummary`, etc.) y enumeraciones `Direction` y `AccountType`. |
| `errors.py` | `LedgerError`, `FatalError` y `DomainError` con código estable. |
| `db.py` | Conexión SQLite con claves foráneas, creación/versionado del esquema y contexto `transaction()`. |
| `repository.py` | Todo el SQL: cuentas, asientos, apuntes, agregaciones del balance, apuntes para extractos y consultas de integridad. |
| `service.py` | Validaciones de dominio, reglas de importación, idempotencia, construcción de reportes y traducción de `sqlite3.Error` a `FatalError`. |
| `reports.py` | Renderizado de texto y JSON a partir de los modelos; no accede a la base de datos. |
| `cli.py` | Análisis de argumentos con `argparse`, impresión de resultados y traducción de excepciones a códigos de retorno. |

## Decisiones de diseño

- **Dinero entero.** Los importes se guardan como `INTEGER` en céntimos. El análisis y el formato están aislados en `money.py` y se prueban con casos límite (decimales, ceros, negativos, exceso de precisión, 12 dígitos).
- **SQL confinado al repositorio.** El servicio nunca escribe SQL; el repositorio nunca valida reglas de negocio. Esto permite probar las reglas con una base en memoria y sustituir la persistencia sin tocar el dominio.
- **Transacciones explícitas.** Cada escritura compuesta (asiento + apuntes, importación de una fila) se ejecuta en `BEGIN IMMEDIATE`. En SQLite, `isolation_level=None` evita transacciones implícitas sorprendentes y deja el control en `db.transaction()`.
- **Esquema versionado.** `PRAGMA user_version` distingue una base vacía de una base de una versión futura; una versión desconocida se rechaza en lugar de modificarse.
- **Idempotencia en base de datos.** La restricción `UNIQUE (source, external_id)` es la garantía última; el servicio comprueba antes de insertar para contar duplicados y también captura `IntegrityError` para cubrir carreras.
- **Rechazos como datos.** Las importaciones devuelven `ImportSummary` con objetos `ImportRejection` (línea, clave, código, detalle). La CLI decide cómo imprimirlos y si escribe el CSV de rechazos.
- **Errores tipados.** `DomainError` (salida `4`) representa datos inválidos del usuario o del lote; `FatalError` (salida `12`) representa fallos de infraestructura. La CLI traduce ambos sin mezclar responsabilidades.
- **Sin dependencias de ejecución.** Todo el proyecto usa la biblioteca estándar (`sqlite3`, `csv`, `argparse`, `json`, `dataclasses`, `enum`), lo que simplifica la instalación y el despliegue local.

## Esquema de datos

```sql
accounts(code PK, name, account_type CHECK(...), created_at)
entries(id PK AUTOINCREMENT, entry_date, description, source, external_id, created_at,
        UNIQUE(source, external_id))
postings(id PK AUTOINCREMENT, entry_id FK -> entries(id) ON DELETE CASCADE,
         account_code FK -> accounts(code), direction CHECK(...),
         amount_minor CHECK(amount_minor > 0))
```

Índices: `idx_postings_account(account_code, entry_id)` para extractos y agregaciones, e `idx_postings_entry(entry_id)` para el detalle de asientos.

Las claves foráneas están activas por conexión (`PRAGMA foreign_keys = ON`). La tabla `postings` tiene `ON DELETE CASCADE` sobre `entries`, aunque la CLI no expone borrado de asientos.

## Flujos principales

### Importación CSV

```text
csv.reader
  └─ por fila: validación estructural → validación de dominio
        ├─ error → ImportRejection (se continúa)
        └─ válida → inserción en transacción → imported += 1
  └─ al final: resumen + escritura opcional de rechazos
```

- Cuentas: `add_account` dentro del bucle; `IntegrityError` se convierte en `DUPLICATE_ACCOUNT`.
- Transacciones: validación de campos, comprobación de cuentas, búsqueda de duplicado por `(source, external_id)` e inserción de asiento con dos apuntes.

### Reportes

- **Balance:** una única consulta agregada con `LEFT JOIN` y `GROUP BY`, mapeada a `TrialBalanceRow`; los totales y `balanced` se calculan en el modelo `TrialBalance`.
- **Extracto:** se recuperan todos los apuntes de la cuenta ordenados y se recorre una vez calculando saldo inicial, saldo corriente y líneas incluidas. No se usan consultas por fila.
- **Verificación:** cinco consultas de solo lectura en `integrity_issues()` que devuelven mensajes legibles.

## Pruebas y calidad

| Fichero | Qué cubre |
|---|---|
| `tests/test_money.py` | Análisis y formato de importes, límites y errores. |
| `tests/test_service.py` | Cuentas, asientos manuales, balance, extracto, verificación y corrupción controlada de la base. |
| `tests/test_imports.py` | Importación de los datos de ejemplo, idempotencia, matriz de rechazos y errores de E/S. |
| `tests/test_cli.py` | Órdenes de la CLI, salida JSON, códigos `0`, `4`, `12` y `--version`. |

La cobertura se mide con `pytest-cov` en modo rama y el umbral mínimo es del 85 %. `ruff` aplica las reglas `E`, `F`, `I`, `UP`, `B`, `SIM`, `C4` y `PIE` con longitud de línea 100; `mypy --strict` comprueba los tipos de `src/finledger`. `check.sh` ejecuta las cuatro comprobaciones en ese orden y `build.sh` verifica la versión mínima de Python y compila `src` y `tests`.

## Posibles extensiones

- Asientos con más de dos apuntes en CSV mediante columnas repetidas o un formato de líneas.
- Anulación de asientos mediante contra-asiento enlazado.
- Cierre de periodos y bloqueo de fechas.
- Exportación de balance y extracto a CSV.
- Importación desde otros orígenes (JSON, OFX) implementando un nuevo caso de uso en `service.py`.
