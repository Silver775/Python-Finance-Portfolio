"""Application service: validation rules, CSV imports and ledger reports."""

from __future__ import annotations

import csv
import re
import sqlite3
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path

from finledger.db import connect, init_schema, transaction
from finledger.errors import DomainError, FatalError
from finledger.models import (
    Account,
    AccountStatement,
    AccountType,
    Direction,
    ImportRejection,
    ImportSummary,
    PostingDraft,
    StatementPosting,
    TrialBalance,
)
from finledger.money import AmountError, parse_amount_to_minor
from finledger.repository import LedgerRepository

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ACCOUNT_CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9._-]{0,11}$")
_EXTERNAL_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,39}$")
_SOURCE_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,19}$")

ACCOUNT_REJECT_HEADER = ("line", "code", "reason")
TRANSACTION_REJECT_HEADER = ("line", "external_id", "reason")


def _now_utc() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _validate_date(value: str) -> str:
    text = value.strip()
    if not _DATE_RE.fullmatch(text):
        raise DomainError("INVALID_DATE", f"date must use YYYY-MM-DD: {value!r}")
    try:
        date.fromisoformat(text)
    except ValueError as exc:
        raise DomainError("INVALID_DATE", f"not a real calendar date: {value!r}") from exc
    return text


def _validate_description(value: str) -> str:
    text = value.strip()
    if not text:
        raise DomainError("INVALID_DESCRIPTION", "description is required")
    if len(text) > 120:
        raise DomainError("INVALID_DESCRIPTION", "description exceeds 120 characters")
    return text


def _validate_external_id(value: str) -> str:
    text = value.strip()
    if not _EXTERNAL_ID_RE.fullmatch(text):
        raise DomainError(
            "INVALID_EXTERNAL_ID",
            "external id must be 1-40 chars of letters, digits and . _ : -",
        )
    return text


def _validate_source(value: str) -> str:
    text = value.strip().lower()
    if not _SOURCE_RE.fullmatch(text):
        raise DomainError(
            "INVALID_SOURCE",
            "source must be 1-20 chars of lowercase letters, digits and . _ -",
        )
    return text


def _parse_account_fields(code_raw: str, name_raw: str, type_raw: str) -> Account:
    code = code_raw.strip().upper()
    if not _ACCOUNT_CODE_RE.fullmatch(code):
        raise DomainError(
            "INVALID_CODE",
            "code must be 1-12 uppercase letters, digits or . _ - and start alphanumeric",
        )
    name = name_raw.strip()
    if not name:
        raise DomainError("NAME_REQUIRED", "account name is required")
    if len(name) > 80:
        raise DomainError("NAME_TOO_LONG", "account name exceeds 80 characters")
    raw_type = type_raw.strip().upper()
    try:
        account_type = AccountType(raw_type)
    except ValueError as exc:
        allowed = ", ".join(member.value for member in AccountType)
        raise DomainError("INVALID_TYPE", f"account type must be one of {allowed}") from exc
    return Account(code=code, name=name, account_type=account_type)


def _write_rejections(
    path: str | Path | None,
    header: tuple[str, ...],
    rows: Sequence[tuple[str, ...]],
) -> None:
    if path is None:
        return
    try:
        with Path(path).open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(header)
            writer.writerows(rows)
    except OSError as exc:
        raise FatalError(f"cannot write rejections file {path}: {exc}") from exc


class LedgerService:
    """High-level ledger operations backed by a SQLite database."""

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self._conn = connect(db_path)
        init_schema(self._conn)
        self._repo = LedgerRepository(self._conn)

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> LedgerService:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()

    def add_account(self, code: str, name: str, account_type: str) -> Account:
        """Validate and persist a chart-of-accounts entry."""
        account = _parse_account_fields(code, name, account_type)
        try:
            with transaction(self._conn):
                self._repo.insert_account(account, _now_utc())
        except sqlite3.IntegrityError as exc:
            raise DomainError(
                "DUPLICATE_ACCOUNT", f"account already exists: {account.code}"
            ) from exc
        except sqlite3.Error as exc:
            raise FatalError(f"cannot store account: {exc}") from exc
        return account

    def list_accounts(self) -> list[Account]:
        """Return all accounts ordered by code."""
        try:
            return self._repo.list_accounts()
        except sqlite3.Error as exc:
            raise FatalError(f"cannot list accounts: {exc}") from exc

    def _insert_entry(
        self,
        entry_date: str,
        description: str,
        source: str,
        external_id: str | None,
        postings: Sequence[PostingDraft],
    ) -> int:
        try:
            with transaction(self._conn):
                entry_id = self._repo.insert_entry(
                    entry_date, description, source, external_id, _now_utc()
                )
                for posting in postings:
                    self._repo.insert_posting(entry_id, posting)
                return entry_id
        except sqlite3.IntegrityError as exc:
            raise DomainError(
                "DUPLICATE_ENTRY",
                f"entry already exists for source={source!r} external_id={external_id!r}",
            ) from exc
        except sqlite3.Error as exc:
            raise FatalError(f"cannot store journal entry: {exc}") from exc

    def post_entry(
        self,
        entry_date: str,
        description: str,
        postings: Sequence[PostingDraft],
        *,
        source: str = "manual",
        external_id: str | None = None,
    ) -> int:
        """Validate and persist a balanced journal entry."""
        normalized_source = _validate_source(source)
        normalized_date = _validate_date(entry_date)
        normalized_description = _validate_description(description)
        normalized_external = None if external_id is None else _validate_external_id(external_id)
        if len(postings) < 2:
            raise DomainError("TOO_FEW_POSTINGS", "an entry needs at least two postings")

        normalized: list[PostingDraft] = []
        debit_total = 0
        credit_total = 0
        for posting in postings:
            code = posting.account_code.strip().upper()
            if posting.amount_minor <= 0:
                raise DomainError("AMOUNT_MUST_BE_POSITIVE", "posting amount must be positive")
            try:
                account = self._repo.get_account(code)
            except sqlite3.Error as exc:
                raise FatalError(f"cannot read account: {exc}") from exc
            if account is None:
                raise DomainError("UNKNOWN_ACCOUNT", f"unknown account: {code}")
            normalized.append(
                PostingDraft(
                    account_code=account.code,
                    direction=posting.direction,
                    amount_minor=posting.amount_minor,
                )
            )
            if posting.direction is Direction.DEBIT:
                debit_total += posting.amount_minor
            else:
                credit_total += posting.amount_minor

        if debit_total != credit_total:
            raise DomainError(
                "UNBALANCED_ENTRY",
                f"debits {debit_total} do not equal credits {credit_total}",
            )
        return self._insert_entry(
            normalized_date,
            normalized_description,
            normalized_source,
            normalized_external,
            normalized,
        )

    def import_accounts_csv(
        self, csv_path: str | Path, rejects_path: str | Path | None = None
    ) -> ImportSummary:
        """Import accounts from a headerless code,name,type CSV file."""
        rejections: list[ImportRejection] = []
        imported = 0
        total_rows = 0
        try:
            with Path(csv_path).open("r", encoding="utf-8-sig", newline="") as handle:
                reader = csv.reader(handle)
                for row in reader:
                    line = reader.line_num
                    total_rows += 1
                    if not row or all(not cell.strip() for cell in row):
                        rejections.append(ImportRejection(line, "", "EMPTY_ROW", "blank row"))
                        continue
                    key = row[0].strip()[:12]
                    if len(row) != 3:
                        rejections.append(
                            ImportRejection(
                                line,
                                key,
                                "EXPECTED_3_FIELDS",
                                f"expected 3 fields, got {len(row)}",
                            )
                        )
                        continue
                    try:
                        account = _parse_account_fields(row[0], row[1], row[2])
                        self.add_account(account.code, account.name, account.account_type.value)
                    except DomainError as exc:
                        rejections.append(ImportRejection(line, key, exc.code, str(exc)))
                        continue
                    imported += 1
        except (csv.Error, OSError) as exc:
            raise FatalError(f"cannot read CSV file {csv_path}: {exc}") from exc
        _write_rejections(
            rejects_path,
            ACCOUNT_REJECT_HEADER,
            [(str(item.line), item.key, item.reason) for item in rejections],
        )
        return ImportSummary(
            total_rows=total_rows,
            imported=imported,
            skipped_duplicates=0,
            rejections=tuple(rejections),
        )

    def import_transactions_csv(
        self,
        csv_path: str | Path,
        rejects_path: str | Path | None = None,
        *,
        source: str = "csv",
    ) -> ImportSummary:
        """Import two-sided journal entries from a CSV file with idempotency."""
        normalized_source = _validate_source(source)
        rejections: list[ImportRejection] = []
        imported = 0
        skipped = 0
        total_rows = 0
        try:
            with Path(csv_path).open("r", encoding="utf-8-sig", newline="") as handle:
                reader = csv.reader(handle)
                for row in reader:
                    line = reader.line_num
                    total_rows += 1
                    if not row or all(not cell.strip() for cell in row):
                        rejections.append(ImportRejection(line, "", "EMPTY_ROW", "blank row"))
                        continue
                    key = row[2].strip()[:40] if len(row) > 2 else ""
                    if len(row) != 6:
                        rejections.append(
                            ImportRejection(
                                line,
                                key,
                                "EXPECTED_6_FIELDS",
                                f"expected 6 fields, got {len(row)}",
                            )
                        )
                        continue
                    try:
                        entry_date = _validate_date(row[0])
                        description = _validate_description(row[1])
                        external_id = _validate_external_id(row[2])
                        amount_minor = parse_amount_to_minor(row[5])
                    except DomainError as exc:
                        rejections.append(ImportRejection(line, key, exc.code, str(exc)))
                        continue
                    except AmountError as exc:
                        rejections.append(ImportRejection(line, key, exc.code, str(exc)))
                        continue

                    debit_code = row[3].strip().upper()
                    credit_code = row[4].strip().upper()
                    try:
                        if self._repo.get_account(debit_code) is None:
                            rejections.append(
                                ImportRejection(
                                    line,
                                    key,
                                    "UNKNOWN_DEBIT_ACCOUNT",
                                    f"unknown debit account: {debit_code}",
                                )
                            )
                            continue
                        if self._repo.get_account(credit_code) is None:
                            rejections.append(
                                ImportRejection(
                                    line,
                                    key,
                                    "UNKNOWN_CREDIT_ACCOUNT",
                                    f"unknown credit account: {credit_code}",
                                )
                            )
                            continue
                        if debit_code == credit_code:
                            rejections.append(
                                ImportRejection(
                                    line,
                                    key,
                                    "SAME_ACCOUNT",
                                    f"debit and credit account are both {debit_code}",
                                )
                            )
                            continue
                        existing = self._repo.find_entry_by_external(normalized_source, external_id)
                    except sqlite3.Error as exc:
                        raise FatalError(f"cannot validate CSV row: {exc}") from exc

                    if existing is not None:
                        skipped += 1
                        continue

                    postings = [
                        PostingDraft(debit_code, Direction.DEBIT, amount_minor),
                        PostingDraft(credit_code, Direction.CREDIT, amount_minor),
                    ]
                    try:
                        self._insert_entry(
                            entry_date,
                            description,
                            normalized_source,
                            external_id,
                            postings,
                        )
                    except DomainError as exc:
                        if exc.code == "DUPLICATE_ENTRY":
                            skipped += 1
                            continue
                        raise
                    imported += 1
        except (csv.Error, OSError) as exc:
            raise FatalError(f"cannot read CSV file {csv_path}: {exc}") from exc

        _write_rejections(
            rejects_path,
            TRANSACTION_REJECT_HEADER,
            [(str(item.line), item.key, item.reason) for item in rejections],
        )
        return ImportSummary(
            total_rows=total_rows,
            imported=imported,
            skipped_duplicates=skipped,
            rejections=tuple(rejections),
        )

    def trial_balance(self) -> TrialBalance:
        """Compute the trial balance across every account."""
        try:
            rows = self._repo.trial_balance_rows()
        except sqlite3.Error as exc:
            raise FatalError(f"cannot compute trial balance: {exc}") from exc
        return TrialBalance(
            rows=tuple(rows),
            total_debits_minor=sum(row.debits_minor for row in rows),
            total_credits_minor=sum(row.credits_minor for row in rows),
        )

    def statement(
        self,
        account_code: str,
        *,
        date_from: str | None = None,
        date_to: str | None = None,
    ) -> AccountStatement:
        """Build an account statement with opening balance and date filters."""
        code = account_code.strip().upper()
        try:
            account = self._repo.get_account(code)
        except sqlite3.Error as exc:
            raise FatalError(f"cannot read account: {exc}") from exc
        if account is None:
            raise DomainError("UNKNOWN_ACCOUNT", f"unknown account: {code}")
        start = None if date_from is None else _validate_date(date_from)
        end = None if date_to is None else _validate_date(date_to)
        if start is not None and end is not None and start > end:
            raise DomainError("INVALID_DATE_RANGE", "from date must not be after to date")
        try:
            records = self._repo.posting_records(account.code)
        except sqlite3.Error as exc:
            raise FatalError(f"cannot read postings: {exc}") from exc

        opening = 0
        running = 0
        lines: list[StatementPosting] = []
        for record in records:
            increases = (
                record.direction is Direction.DEBIT
                if account.account_type.debit_normal
                else record.direction is Direction.CREDIT
            )
            change = record.amount_minor if increases else -record.amount_minor
            if start is not None and record.entry_date < start:
                opening += change
                running = opening
                continue
            if end is not None and record.entry_date > end:
                continue
            running += change
            lines.append(
                StatementPosting(
                    entry_id=record.entry_id,
                    entry_date=record.entry_date,
                    description=record.description,
                    source=record.source,
                    external_id=record.external_id,
                    direction=record.direction,
                    amount_minor=record.amount_minor,
                    balance_minor=running,
                )
            )
        return AccountStatement(
            account=account,
            date_from=start,
            date_to=end,
            opening_balance_minor=opening,
            closing_balance_minor=running,
            postings=tuple(lines),
        )

    def verify(self) -> list[str]:
        """Check ledger invariants and return a list of problems."""
        try:
            return self._repo.integrity_issues()
        except sqlite3.Error as exc:
            raise FatalError(f"cannot verify ledger: {exc}") from exc

    def counts(self) -> tuple[int, int]:
        """Return the number of stored entries and postings."""
        try:
            return self._repo.counts()
        except sqlite3.Error as exc:
            raise FatalError(f"cannot count ledger rows: {exc}") from exc
