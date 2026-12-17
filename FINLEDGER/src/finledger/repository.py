"""SQLite repository: all SQL used by FinLedger lives here."""

from __future__ import annotations

import sqlite3

from finledger.models import (
    Account,
    AccountType,
    Direction,
    PostingDraft,
    PostingRecord,
    TrialBalanceRow,
)


class LedgerRepository:
    """Persistence gateway for accounts, entries, postings and reports."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def get_account(self, code: str) -> Account | None:
        row = self._conn.execute(
            "SELECT code, name, account_type FROM accounts WHERE code = ?", (code,)
        ).fetchone()
        if row is None:
            return None
        return Account(
            code=str(row["code"]),
            name=str(row["name"]),
            account_type=AccountType(str(row["account_type"])),
        )

    def list_accounts(self) -> list[Account]:
        rows = self._conn.execute(
            "SELECT code, name, account_type FROM accounts ORDER BY code"
        ).fetchall()
        return [
            Account(
                code=str(row["code"]),
                name=str(row["name"]),
                account_type=AccountType(str(row["account_type"])),
            )
            for row in rows
        ]

    def insert_account(self, account: Account, created_at: str) -> None:
        self._conn.execute(
            "INSERT INTO accounts (code, name, account_type, created_at) VALUES (?, ?, ?, ?)",
            (account.code, account.name, account.account_type.value, created_at),
        )

    def insert_entry(
        self,
        entry_date: str,
        description: str,
        source: str,
        external_id: str | None,
        created_at: str,
    ) -> int:
        cursor = self._conn.execute(
            """
            INSERT INTO entries (entry_date, description, source, external_id, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (entry_date, description, source, external_id, created_at),
        )
        if cursor.lastrowid is None:  # pragma: no cover - defensive
            raise sqlite3.DatabaseError("insert into entries did not return a row id")
        return int(cursor.lastrowid)

    def insert_posting(self, entry_id: int, posting: PostingDraft) -> None:
        self._conn.execute(
            """
            INSERT INTO postings (entry_id, account_code, direction, amount_minor)
            VALUES (?, ?, ?, ?)
            """,
            (entry_id, posting.account_code, posting.direction.value, posting.amount_minor),
        )

    def find_entry_by_external(self, source: str, external_id: str) -> int | None:
        row = self._conn.execute(
            "SELECT id FROM entries WHERE source = ? AND external_id = ?",
            (source, external_id),
        ).fetchone()
        return None if row is None else int(row["id"])

    def counts(self) -> tuple[int, int]:
        entries = int(self._conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0])
        postings = int(self._conn.execute("SELECT COUNT(*) FROM postings").fetchone()[0])
        return entries, postings

    def trial_balance_rows(self) -> list[TrialBalanceRow]:
        rows = self._conn.execute(
            """
            SELECT
                a.code,
                a.name,
                a.account_type,
                COALESCE(SUM(CASE WHEN p.direction = 'DEBIT' THEN p.amount_minor ELSE 0 END), 0)
                    AS debits_minor,
                COALESCE(SUM(CASE WHEN p.direction = 'CREDIT' THEN p.amount_minor ELSE 0 END), 0)
                    AS credits_minor
            FROM accounts AS a
            LEFT JOIN postings AS p ON p.account_code = a.code
            GROUP BY a.code, a.name, a.account_type
            ORDER BY a.code
            """
        ).fetchall()
        result: list[TrialBalanceRow] = []
        for row in rows:
            debits = int(row["debits_minor"])
            credits = int(row["credits_minor"])
            result.append(
                TrialBalanceRow(
                    account=Account(
                        code=str(row["code"]),
                        name=str(row["name"]),
                        account_type=AccountType(str(row["account_type"])),
                    ),
                    debits_minor=debits,
                    credits_minor=credits,
                    net_minor=debits - credits,
                )
            )
        return result

    def posting_records(self, account_code: str) -> list[PostingRecord]:
        rows = self._conn.execute(
            """
            SELECT
                e.id AS entry_id,
                e.entry_date,
                e.description,
                e.source,
                e.external_id,
                p.direction,
                p.amount_minor
            FROM postings AS p
            JOIN entries AS e ON e.id = p.entry_id
            WHERE p.account_code = ?
            ORDER BY e.entry_date, e.id, p.id
            """,
            (account_code,),
        ).fetchall()
        return [
            PostingRecord(
                entry_id=int(row["entry_id"]),
                entry_date=str(row["entry_date"]),
                description=str(row["description"]),
                source=str(row["source"]),
                external_id=None if row["external_id"] is None else str(row["external_id"]),
                direction=Direction(str(row["direction"])),
                amount_minor=int(row["amount_minor"]),
            )
            for row in rows
        ]

    def integrity_issues(self) -> list[str]:
        """Return human-readable descriptions of ledger invariant violations."""
        issues: list[str] = []
        rows = self._conn.execute(
            """
            SELECT
                e.id,
                COUNT(p.id) AS posting_count,
                COALESCE(
                    SUM(CASE WHEN p.direction = 'DEBIT' THEN p.amount_minor ELSE 0 END), 0
                ) AS debits_minor,
                COALESCE(
                    SUM(CASE WHEN p.direction = 'CREDIT' THEN p.amount_minor ELSE 0 END), 0
                ) AS credits_minor
            FROM entries AS e
            LEFT JOIN postings AS p ON p.entry_id = e.id
            GROUP BY e.id
            HAVING posting_count < 2 OR debits_minor != credits_minor
            ORDER BY e.id
            """
        ).fetchall()
        for row in rows:
            entry_id = int(row["id"])
            posting_count = int(row["posting_count"])
            if posting_count < 2:
                issues.append(f"entry {entry_id}: fewer than two postings ({posting_count})")
            else:
                issues.append(
                    f"entry {entry_id}: unbalanced "
                    f"(debits {row['debits_minor']}, credits {row['credits_minor']})"
                )

        for row in self._conn.execute(
            "SELECT id, amount_minor FROM postings WHERE amount_minor <= 0 ORDER BY id"
        ).fetchall():
            issues.append(f"posting {row['id']}: non-positive amount ({row['amount_minor']})")

        for row in self._conn.execute(
            """
            SELECT p.id
            FROM postings AS p
            LEFT JOIN entries AS e ON e.id = p.entry_id
            WHERE e.id IS NULL
            ORDER BY p.id
            """
        ).fetchall():
            issues.append(f"posting {row['id']}: references a missing entry")

        for row in self._conn.execute(
            """
            SELECT p.id, p.account_code
            FROM postings AS p
            LEFT JOIN accounts AS a ON a.code = p.account_code
            WHERE a.code IS NULL
            ORDER BY p.id
            """
        ).fetchall():
            issues.append(f"posting {row['id']}: references missing account {row['account_code']}")
        return issues
