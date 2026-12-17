from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from finledger import AccountType, Direction, DomainError, LedgerService, PostingDraft


def postings(debit: str = "1000", credit: str = "4000", amount: int = 10000) -> list[PostingDraft]:
    return [
        PostingDraft(debit, Direction.DEBIT, amount),
        PostingDraft(credit, Direction.CREDIT, amount),
    ]


def test_add_account_normalizes_and_lists(service: LedgerService) -> None:
    account = service.add_account(" 1000 ", " Cash ", "asset")
    assert account.code == "1000"
    assert account.name == "Cash"
    assert account.account_type is AccountType.ASSET
    service.add_account("4000", "Revenue", "INCOME")
    service.add_account("2000", "Payable", "LIABILITY")
    assert [item.code for item in service.list_accounts()] == ["1000", "2000", "4000"]


@pytest.mark.parametrize(
    ("code", "name", "kind", "expected_code"),
    [
        ("", "Cash", "ASSET", "INVALID_CODE"),
        ("A" * 13, "Cash", "ASSET", "INVALID_CODE"),
        ("bad code", "Cash", "ASSET", "INVALID_CODE"),
        ("-1000", "Cash", "ASSET", "INVALID_CODE"),
        ("1000", "   ", "ASSET", "NAME_REQUIRED"),
        ("1000", "x" * 81, "ASSET", "NAME_TOO_LONG"),
        ("1000", "Cash", "BOND", "INVALID_TYPE"),
    ],
)
def test_add_account_validation(
    service: LedgerService, code: str, name: str, kind: str, expected_code: str
) -> None:
    with pytest.raises(DomainError) as exc_info:
        service.add_account(code, name, kind)
    assert exc_info.value.code == expected_code


def test_add_account_duplicate(service: LedgerService) -> None:
    service.add_account("1000", "Cash", "ASSET")
    with pytest.raises(DomainError) as exc_info:
        service.add_account("1000", "Other Cash", "ASSET")
    assert exc_info.value.code == "DUPLICATE_ACCOUNT"


def test_post_entry_and_trial_balance(service: LedgerService) -> None:
    assert service.trial_balance().rows == ()
    assert service.trial_balance().balanced
    service.add_account("1000", "Cash", "ASSET")
    service.add_account("2000", "Loan", "LIABILITY")
    service.add_account("4000", "Revenue", "INCOME")

    entry_id = service.post_entry("2026-01-15", "Consulting", postings(), external_id="TX-1")
    assert entry_id == 1
    service.post_entry("2026-01-16", "Loan received", postings("1000", "2000", 2500))

    report = service.trial_balance()
    assert report.balanced
    assert report.total_debits_minor == 12500
    assert report.total_credits_minor == 12500
    rows = {row.account.code: row for row in report.rows}
    assert rows["1000"].debits_minor == 12500
    assert rows["1000"].balance_minor == 12500
    assert rows["2000"].credits_minor == 2500
    assert rows["2000"].net_minor == -2500
    assert rows["2000"].balance_minor == 2500
    assert rows["4000"].credits_minor == 10000
    assert rows["4000"].balance_minor == 10000
    assert service.verify() == []
    assert service.counts() == (2, 4)


def test_manual_entries_without_external_id_are_not_unique(service: LedgerService) -> None:
    service.add_account("1000", "Cash", "ASSET")
    service.add_account("4000", "Revenue", "INCOME")
    service.post_entry("2026-01-15", "One", postings())
    service.post_entry("2026-01-16", "Two", postings())
    assert service.counts() == (2, 4)


def test_post_entry_validation(service: LedgerService) -> None:
    service.add_account("1000", "Cash", "ASSET")
    service.add_account("4000", "Revenue", "INCOME")

    def expect(code: str, *args: object, **kwargs: object) -> None:
        with pytest.raises(DomainError) as exc_info:
            service.post_entry(*args, **kwargs)  # type: ignore[arg-type]
        assert exc_info.value.code == code

    expect("INVALID_DATE", "2026-02-30", "x", postings())
    expect("INVALID_DATE", "2026-1-1", "x", postings())
    expect("INVALID_DESCRIPTION", "2026-01-01", "  ", postings())
    expect("INVALID_DESCRIPTION", "2026-01-01", "x" * 121, postings())
    expect("INVALID_EXTERNAL_ID", "2026-01-01", "x", postings(), external_id="bad id")
    expect("INVALID_SOURCE", "2026-01-01", "x", postings(), source="BAD SOURCE")
    expect("TOO_FEW_POSTINGS", "2026-01-01", "x", [PostingDraft("1000", Direction.DEBIT, 1)])
    expect(
        "AMOUNT_MUST_BE_POSITIVE",
        "2026-01-01",
        "x",
        [PostingDraft("1000", Direction.DEBIT, 0), PostingDraft("4000", Direction.CREDIT, 0)],
    )
    expect("UNKNOWN_ACCOUNT", "2026-01-01", "x", postings("1000", "9999"))
    with pytest.raises(DomainError) as exc_info:
        service.post_entry(
            "2026-01-01",
            "x",
            [
                PostingDraft("1000", Direction.DEBIT, 100),
                PostingDraft("4000", Direction.CREDIT, 99),
            ],
        )
    assert exc_info.value.code == "UNBALANCED_ENTRY"

    service.post_entry("2026-01-01", "first", postings(), external_id="DUP-1")
    with pytest.raises(DomainError) as exc_info:
        service.post_entry("2026-01-02", "second", postings(), external_id="DUP-1")
    assert exc_info.value.code == "DUPLICATE_ENTRY"


def test_statement_opening_balance_and_filters(service: LedgerService) -> None:
    service.add_account("1000", "Cash", "ASSET")
    service.add_account("2000", "Bank Loan", "LIABILITY")
    service.add_account("3000", "Owner Equity", "EQUITY")
    service.add_account("4000", "Consulting Revenue", "INCOME")
    service.add_account("5000", "Software Expense", "EXPENSE")
    service.post_entry(
        "2026-01-01",
        "Opening capital",
        [
            PostingDraft("1000", Direction.DEBIT, 2_500_000),
            PostingDraft("3000", Direction.CREDIT, 2_500_000),
        ],
    )
    service.post_entry(
        "2026-01-10",
        "Invoice",
        [
            PostingDraft("1000", Direction.DEBIT, 450_000),
            PostingDraft("4000", Direction.CREDIT, 450_000),
        ],
    )
    service.post_entry(
        "2026-01-20",
        "Hosting",
        [
            PostingDraft("5000", Direction.DEBIT, 30_000),
            PostingDraft("1000", Direction.CREDIT, 30_000),
        ],
    )
    service.post_entry(
        "2026-01-25",
        "Loan",
        [
            PostingDraft("1000", Direction.DEBIT, 100_000),
            PostingDraft("2000", Direction.CREDIT, 100_000),
        ],
    )

    full = service.statement("1000")
    assert full.opening_balance_minor == 0
    assert full.closing_balance_minor == 3_020_000
    assert [line.balance_minor for line in full.postings] == [
        2_500_000,
        2_950_000,
        2_920_000,
        3_020_000,
    ]

    ranged = service.statement("1000", date_from="2026-01-11", date_to="2026-01-31")
    assert ranged.opening_balance_minor == 2_950_000
    assert ranged.closing_balance_minor == 3_020_000
    assert [line.description for line in ranged.postings] == ["Hosting", "Loan"]

    upto = service.statement("1000", date_to="2026-01-10")
    assert upto.opening_balance_minor == 0
    assert upto.closing_balance_minor == 2_950_000
    assert len(upto.postings) == 2

    empty_window = service.statement("1000", date_from="2026-02-01", date_to="2026-02-28")
    assert empty_window.opening_balance_minor == 3_020_000
    assert empty_window.closing_balance_minor == 3_020_000
    assert empty_window.postings == ()

    equity = service.statement("3000")
    assert equity.opening_balance_minor == 0
    assert equity.closing_balance_minor == 2_500_000

    service.post_entry(
        "2026-02-01",
        "Distribution",
        [
            PostingDraft("3000", Direction.DEBIT, 50_000),
            PostingDraft("1000", Direction.CREDIT, 50_000),
        ],
    )
    equity_after = service.statement("3000")
    assert equity_after.closing_balance_minor == 2_450_000


def test_statement_errors(service: LedgerService) -> None:
    service.add_account("1000", "Cash", "ASSET")
    with pytest.raises(DomainError) as exc_info:
        service.statement("9999")
    assert exc_info.value.code == "UNKNOWN_ACCOUNT"
    with pytest.raises(DomainError) as exc_info:
        service.statement("1000", date_from="2026-02-30")
    assert exc_info.value.code == "INVALID_DATE"
    with pytest.raises(DomainError) as exc_info:
        service.statement("1000", date_from="2026-02-01", date_to="2026-01-01")
    assert exc_info.value.code == "INVALID_DATE_RANGE"


def test_verify_detects_corrupted_ledger(service: LedgerService, db_path: Path) -> None:
    service.add_account("1000", "Cash", "ASSET")
    service.add_account("4000", "Revenue", "INCOME")
    service.post_entry("2026-01-15", "Consulting", postings())
    assert service.verify() == []

    raw = sqlite3.connect(db_path)
    try:
        raw.execute("DELETE FROM postings WHERE id = 1")
        raw.commit()
    finally:
        raw.close()
    issues = service.verify()
    assert issues == ["entry 1: fewer than two postings (1)"]

    raw = sqlite3.connect(db_path)
    try:
        raw.execute("DELETE FROM accounts WHERE code = '4000'")
        raw.commit()
    finally:
        raw.close()
    issues = service.verify()
    assert any("missing account 4000" in issue for issue in issues)


def test_verify_detects_unbalanced_and_orphan_postings(
    service: LedgerService, db_path: Path
) -> None:
    raw = sqlite3.connect(db_path)
    try:
        raw.execute(
            "INSERT INTO entries (entry_date, description, source, external_id, created_at) "
            "VALUES ('2026-01-01', 'Broken', 'manual', NULL, '2026-01-01T00:00:00Z')"
        )
        entry_id = raw.execute("SELECT last_insert_rowid()").fetchone()[0]
        raw.execute(
            "INSERT INTO postings (entry_id, account_code, direction, amount_minor) "
            "VALUES (?, '1000', 'DEBIT', 100)",
            (entry_id,),
        )
        raw.execute(
            "INSERT INTO postings (entry_id, account_code, direction, amount_minor) "
            "VALUES (?, '4000', 'CREDIT', 50)",
            (entry_id,),
        )
        raw.commit()
        raw.execute("DELETE FROM entries WHERE id = ?", (entry_id,))
        raw.commit()
    finally:
        raw.close()
    issues = service.verify()
    assert any("references a missing entry" in issue for issue in issues)
    assert any("references missing account 1000" in issue for issue in issues)
