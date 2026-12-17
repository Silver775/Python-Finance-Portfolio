# FINLEDGER

**[Leer la documentación en español](README.md)**

**Double-entry ledger core with SQLite, idempotent CSV imports, and a CLI**

FINLEDGER is a Python library and command-line tool that records double-entry journal entries, imports charts of accounts and transactions from CSV, rejects invalid rows with stable reason codes, and produces a trial balance, account statements, and a ledger integrity verification.

> Educational portfolio project. It uses fictional data and does not implement accounting standards, tax rules, period closing, multi-currency, or audit workflows. It is not a production accounting system.

## Features

- Double-entry bookkeeping: every journal entry has two or more postings, and total debits must equal total credits.
- Amounts are stored as exact integer minor units (euro cents); floating point is never used for money.
- Chart of accounts with five types: `ASSET`, `LIABILITY`, `EQUITY`, `INCOME`, and `EXPENSE`.
- Headerless CSV import for accounts and transactions with row-by-row validation.
- Idempotency by `(source, external_id)` for transaction imports: an already imported row is skipped as a duplicate.
- Optional CSV rejections file with `line,code,reason` or `line,external_id,reason`.
- Trial balance with debits, credits, and each account's balance in its normal direction.
- Account statement with opening balance, running balance, and inclusive date filtering.
- Ledger invariant verification (`verify`): entries with fewer than two postings, unbalanced entries, non-positive amounts, orphan postings, and missing accounts.
- Text and JSON output (`--json`) for `account list`, `trial-balance`, and `statement`.
- Differentiated exit codes: `0`, `4`, and `12`.
- No runtime dependencies: Python standard library only.

## Requirements and execution

Requires Python 3.11 or newer and Bash for the scripts. From this directory:

```bash
python -m pip install -e ".[dev]"
./build.sh
./run.sh
./check.sh
```

`./build.sh` checks the Python version and byte-compiles `src` and `tests`. `./check.sh` runs `ruff check`, `ruff format --check`, `mypy --strict`, and `pytest` with a minimum coverage of 85 %. `./run.sh` does not require installation because it adds `src/` to `PYTHONPATH`; it honours `PYTHON` when set (for example, a virtual environment interpreter).

The following `Makefile` targets are also available:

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

With the supplied sample data:

- `data/chart_of_accounts.csv`: 7 valid accounts.
- `data/transactions.csv`: 11 rows → 6 entries imported, 1 duplicate skipped, and 4 rejected rows (`INVALID_DATE`, `UNKNOWN_DEBIT_ACCOUNT`, `SAME_ACCOUNT`, `INVALID_AMOUNT`).
- The trial balance is balanced with debits = credits = `35222.50` EUR.
- `verify` reports `6 entries, 12 postings`.
- `./run.sh` exits with code `4` because the sample import contains rejections; this is the expected result.

## CLI usage

After installing the package the `finledger` command is available; without installing, use `python -m finledger` with `PYTHONPATH=src`. Every command accepts `--db PATH`, and `finledger --version` prints the version.

| Command | Description |
|---|---|
| `init --db DB` | Create the schema when missing or validate the schema version. |
| `account add --db DB --code C --name N --type T` | Add one account to the chart of accounts. |
| `account import --db DB --csv F [--rejects R]` | Import accounts from CSV; invalid rows are rejected without aborting the batch. |
| `account list --db DB [--json]` | List accounts ordered by code. |
| `import --db DB --csv F [--rejects R] [--source S]` | Import transactions from CSV with idempotency by `(source, external_id)`. |
| `post --db DB --date YYYY-MM-DD --description D --debit C:AMOUNT --credit C:AMOUNT [--external-id ID]` | Post one balanced manual entry; `--debit` and `--credit` may be repeated. |
| `trial-balance --db DB [--json]` | Print the trial balance. |
| `statement --db DB --account C [--from YYYY-MM-DD] [--to YYYY-MM-DD] [--json]` | Print an account statement with opening and running balances. |
| `verify --db DB` | Check ledger invariants and exit `4` when problems are found. |

Examples:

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

The CLI uses `argparse`; argument usage errors exit with code `2`. Domain errors are written to `stderr` as `error CODE: message` and exit with code `4`. Fatal file, database, or write errors are written as `fatal: message` and exit with code `12`.

## CSV input formats

Both files are headerless UTF-8 CSV (a BOM is accepted). A row with a different number of fields than expected is rejected.

### Accounts (`account import`)

```text
code,name,type
1000,Cash,ASSET
```

| Field | Rule |
|---|---|
| `code` | 1 to 12 characters `[A-Z0-9._-]` starting with a letter or digit; normalized to uppercase. |
| `name` | Required; up to 80 characters. |
| `type` | `ASSET`, `LIABILITY`, `EQUITY`, `INCOME`, or `EXPENSE` (case-insensitive). |

A duplicate account is rejected with `DUPLICATE_ACCOUNT`. The rejections CSV uses the header `line,code,reason`.

### Transactions (`import`)

```text
date,description,external_id,debit_account,credit_account,amount
2026-01-02,Opening capital,OPEN-001,1000,3000,25000.00
```

| Field | Rule |
|---|---|
| `date` | Real calendar date in `YYYY-MM-DD` format. |
| `description` | Required; up to 120 characters. |
| `external_id` | 1 to 40 characters `[A-Za-z0-9._:-]` starting with a letter or digit; identifies the row within its `source`. |
| `debit_account` | Existing account code that receives the debit. |
| `credit_account` | Existing account code that receives the credit; must differ from the debit account. |
| `amount` | Positive decimal with at most two fractional digits, such as `4500.00` or `12.5`; at most 12 digits in cents (`999999999999`). |

Each valid row creates one entry with two postings: a debit to `debit_account` and a credit to `credit_account` for the same amount. `--source` (default `csv`) separates origins; the `(source, external_id)` pair is unique and an already stored row is counted as a skipped duplicate. The rejections CSV uses the header `line,external_id,reason`.

### Rejection reasons

| Code | Scope | Meaning |
|---|---|---|
| `EMPTY_ROW` | Both | Blank or whitespace-only row. |
| `EXPECTED_3_FIELDS` / `EXPECTED_6_FIELDS` | Accounts / transactions | Wrong number of fields. |
| `INVALID_CODE` | Accounts | Invalid account code. |
| `NAME_REQUIRED` / `NAME_TOO_LONG` | Accounts | Empty or over-80-character name. |
| `INVALID_TYPE` | Accounts | Unsupported account type. |
| `DUPLICATE_ACCOUNT` | Accounts | Account already exists. |
| `INVALID_DATE` | Transactions | Wrong format or non-existent date. |
| `INVALID_DESCRIPTION` | Transactions | Empty or over-120-character description. |
| `INVALID_EXTERNAL_ID` | Transactions | Invalid external identifier. |
| `INVALID_AMOUNT` | Transactions | Non-numeric, negative, or more than two decimals. |
| `AMOUNT_MUST_BE_POSITIVE` | Transactions / `post` | Amount equals zero. |
| `AMOUNT_TOO_LARGE` | Transactions / `post` | Amount above 12 digits in cents. |
| `UNKNOWN_DEBIT_ACCOUNT` / `UNKNOWN_CREDIT_ACCOUNT` | Transactions | Debit or credit account does not exist. |
| `SAME_ACCOUNT` | Transactions | Debit and credit use the same account. |

`post` additionally validates `TOO_FEW_POSTINGS`, `UNKNOWN_ACCOUNT`, `UNBALANCED_ENTRY`, `INVALID_SOURCE`, and `INVALID_EXTERNAL_ID`; `statement` validates `INVALID_DATE_RANGE`.

## Reports

- **Trial balance** (`trial-balance`): one row per account with debits, credits, and balance. Balances are expressed in each account's normal direction: positive for `ASSET` and `EXPENSE` when the net is a debit, and for `LIABILITY`, `EQUITY`, and `INCOME` when the net is a credit. Includes totals and a `Balanced` flag.
- **Statement** (`statement`): postings for the account ordered by date, entry, and posting. When `--from` is given, the opening balance includes all postings dated before it; the running balance follows the account's normal direction. The date range is inclusive.
- **Verification** (`verify`): reports entries with fewer than two postings, entries whose debits differ from credits, postings with non-positive amounts, postings referencing missing entries, and postings referencing missing accounts. It detects problems; it does not repair data.

JSON output for `trial-balance` and `statement` reports amounts in minor units (`*_minor`) and carries the same data as the text output.

## Exit codes

| Code | Meaning |
|---:|---|
| `0` | Command completed without rejections or policy violations. |
| `4` | Domain error, batch with one or more rejected rows, invalid entry, or problems found by `verify`. |
| `12` | Fatal error: database, file read/write, directory, or configuration. |
| `2` | `argparse` argument usage error. |

## Project layout

- `src/finledger/money.py`: strict parsing and formatting of integer-cent amounts.
- `src/finledger/models.py`: immutable domain models.
- `src/finledger/db.py`: SQLite connection, schema, and transactions.
- `src/finledger/repository.py`: all SQL in the project.
- `src/finledger/service.py`: business rules, imports, and reports.
- `src/finledger/reports.py`: text and JSON renderers.
- `src/finledger/cli.py`: command-line interface.
- `src/finledger/errors.py`: error hierarchy.
- `data/`: fictional chart of accounts and transactions.
- `output/`: database and rejections destination for the demo script.
- `tests/`: unit, import, service, and CLI tests.
- `tests/casos_prueba.md`: test-case catalogue (Spanish).
- `docs/funcionamiento.md`: processing rules and flow (Spanish).
- `docs/arquitectura.md`: layers, persistence, and testing design (Spanish).

## Continuous integration

The workflow `../.github/workflows/finledger-ci.yml` installs the project on Python 3.11 and 3.12 and runs `bash ./build.sh` and `bash ./check.sh` (ruff, formatting, strict mypy, and pytest with at least 85 % coverage).

## Known limitations

- Single currency labelled `EUR`; no FX conversion or foreign-currency accounts.
- Local SQLite and a single process; no distributed locking or database server.
- No authentication, users, permissions, change audit trail, or web interface.
- No period closing, reversal, or entry editing; entries are immutable once posted.
- CSV import creates two-posting entries per row; entries with more than two postings are only created via `post` or the library.
- Valid rows in a batch are committed even when other rows are rejected; this is not an all-or-nothing import.
- `verify` detects inconsistencies but does not fix them.
- Not an accounting, tax, or regulatory validation engine and not a replacement for an ERP.
- Sample data is fictional.

## License

MIT. See `../LICENSE`.
