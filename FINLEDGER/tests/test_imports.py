from __future__ import annotations

import csv
from pathlib import Path

import pytest

from finledger import DomainError, FatalError, LedgerService

DATA = Path(__file__).resolve().parents[1] / "data"


def test_sample_accounts_and_transactions_end_to_end(
    service: LedgerService, tmp_path: Path
) -> None:
    accounts_summary = service.import_accounts_csv(DATA / "chart_of_accounts.csv")
    assert accounts_summary.total_rows == 7
    assert accounts_summary.imported == 7
    assert accounts_summary.skipped_duplicates == 0
    assert accounts_summary.rejected == 0

    rejects = tmp_path / "rejected_transactions.csv"
    summary = service.import_transactions_csv(DATA / "transactions.csv", rejects, source="csv")
    assert summary.total_rows == 11
    assert summary.imported == 6
    assert summary.skipped_duplicates == 1
    assert summary.rejected == 4
    assert [(item.line, item.key, item.reason) for item in summary.rejections] == [
        (8, "BAD-DATE", "INVALID_DATE"),
        (9, "BAD-ACC", "UNKNOWN_DEBIT_ACCOUNT"),
        (10, "BAD-SAME", "SAME_ACCOUNT"),
        (11, "BAD-AMT", "INVALID_AMOUNT"),
    ]
    assert rejects.read_text(encoding="utf-8").splitlines() == [
        "line,external_id,reason",
        "8,BAD-DATE,INVALID_DATE",
        "9,BAD-ACC,UNKNOWN_DEBIT_ACCOUNT",
        "10,BAD-SAME,SAME_ACCOUNT",
        "11,BAD-AMT,INVALID_AMOUNT",
    ]

    report = service.trial_balance()
    assert report.balanced
    assert report.total_debits_minor == 3_522_250
    assert report.total_credits_minor == 3_522_250
    balances = {row.account.code: row.balance_minor for row in report.rows}
    assert balances == {
        "1000": 2_916_750,
        "1100": 0,
        "2000": 89_000,
        "3000": 2_500_000,
        "4000": 450_000,
        "5000": 121_050,
        "5100": 1_200,
    }

    statement = service.statement("1000", date_from="2026-01-01", date_to="2026-01-31")
    assert statement.opening_balance_minor == 0
    assert statement.closing_balance_minor == 2_916_750
    assert len(statement.postings) == 4
    assert statement.postings[-1].balance_minor == 2_916_750
    assert service.verify() == []
    assert service.counts() == (6, 12)


def test_import_is_idempotent_per_source(service: LedgerService) -> None:
    service.import_accounts_csv(DATA / "chart_of_accounts.csv")
    first = service.import_transactions_csv(DATA / "transactions.csv", source="csv")
    assert first.imported == 6
    second = service.import_transactions_csv(DATA / "transactions.csv", source="csv")
    assert second.imported == 0
    assert second.skipped_duplicates == 7
    assert second.rejected == 4
    assert service.counts() == (6, 12)

    other_source = service.import_transactions_csv(DATA / "transactions.csv", source="batch2")
    assert other_source.imported == 6
    assert other_source.skipped_duplicates == 1
    assert other_source.rejected == 4
    assert service.counts() == (12, 24)


def test_account_import_rejections(service: LedgerService, tmp_path: Path) -> None:
    csv_path = tmp_path / "accounts.csv"
    rejects = tmp_path / "account_rejects.csv"
    long_name = "N" * 81
    lines = [
        "1000,Cash,ASSET",
        "1100,Accounts Receivable,ASSET",
        "bad code,Bad Code,ASSET",
        ",Nameless,ASSET",
        "1200,,ASSET",
        f"1300,{long_name},ASSET",
        "1400,Deposit,BOND",
        "1000,Duplicate Cash,ASSET",
        "1500,Short",
        "1600,Extra,ASSET,EXTRA",
        "",
        "1700,Valid,asset",
    ]
    csv_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    summary = service.import_accounts_csv(csv_path, rejects)
    assert summary.total_rows == 12
    assert summary.imported == 3
    assert summary.rejected == 9
    assert [(item.line, item.reason) for item in summary.rejections] == [
        (3, "INVALID_CODE"),
        (4, "INVALID_CODE"),
        (5, "NAME_REQUIRED"),
        (6, "NAME_TOO_LONG"),
        (7, "INVALID_TYPE"),
        (8, "DUPLICATE_ACCOUNT"),
        (9, "EXPECTED_3_FIELDS"),
        (10, "EXPECTED_3_FIELDS"),
        (11, "EMPTY_ROW"),
    ]
    reject_lines = rejects.read_text(encoding="utf-8").splitlines()
    assert reject_lines[0] == "line,code,reason"
    assert len(reject_lines) == 10
    assert reject_lines[1] == "3,bad code,INVALID_CODE"
    assert [account.code for account in service.list_accounts()] == ["1000", "1100", "1700"]

    existing = tmp_path / "existing.csv"
    existing.write_text("1000,New Name,ASSET\n", encoding="utf-8")
    duplicate_summary = service.import_accounts_csv(existing)
    assert duplicate_summary.imported == 0
    assert duplicate_summary.rejections[0].reason == "DUPLICATE_ACCOUNT"


def test_transaction_import_validation_matrix(service: LedgerService, tmp_path: Path) -> None:
    service.add_account("1000", "Cash", "ASSET")
    service.add_account("2000", "Payable", "LIABILITY")
    service.add_account("4000", "Revenue", "INCOME")
    csv_path = tmp_path / "transactions.csv"
    rejects = tmp_path / "rejects.csv"
    rows: list[list[str]] = [
        ["2026-03-01", "Consulting, March", "TX-1", "1000", "4000", "120.50"],
        [],
        ["2026-03-01", "x", "TX-3", "1000", "4000"],
        ["2026-02-30", "x", "TX-4", "1000", "4000", "1.00"],
        ["2026-03-01", "", "TX-5", "1000", "4000", "1.00"],
        ["2026-03-01", "x" * 121, "TX-6", "1000", "4000", "1.00"],
        ["2026-03-01", "x", "bad id", "1000", "4000", "1.00"],
        ["2026-03-01", "x", "TX-8", "1000", "4000", "1.234"],
        ["2026-03-01", "x", "TX-9", "1000", "4000", "0.00"],
        ["2026-03-01", "x", "TX-10", "1000", "4000", "10000000000.00"],
        ["2026-03-01", "x", "TX-11", "9999", "4000", "1.00"],
        ["2026-03-01", "x", "TX-12", "1000", "9999", "1.00"],
        ["2026-03-01", "x", "TX-13", "1000", "1000", "1.00"],
        [" 2026-03-02 ", " spaced description ", "TX-14", " 1000 ", " 4000 ", "1.5"],
        ["2026-03-03", "x", "X" * 45, "1000", "4000", "1.00"],
    ]
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerows(rows)

    summary = service.import_transactions_csv(csv_path, rejects)
    assert summary.total_rows == 15
    assert summary.imported == 2
    assert summary.skipped_duplicates == 0
    assert summary.rejected == 13
    assert [(item.line, item.key, item.reason) for item in summary.rejections] == [
        (2, "", "EMPTY_ROW"),
        (3, "TX-3", "EXPECTED_6_FIELDS"),
        (4, "TX-4", "INVALID_DATE"),
        (5, "TX-5", "INVALID_DESCRIPTION"),
        (6, "TX-6", "INVALID_DESCRIPTION"),
        (7, "bad id", "INVALID_EXTERNAL_ID"),
        (8, "TX-8", "INVALID_AMOUNT"),
        (9, "TX-9", "AMOUNT_MUST_BE_POSITIVE"),
        (10, "TX-10", "AMOUNT_TOO_LARGE"),
        (11, "TX-11", "UNKNOWN_DEBIT_ACCOUNT"),
        (12, "TX-12", "UNKNOWN_CREDIT_ACCOUNT"),
        (13, "TX-13", "SAME_ACCOUNT"),
        (15, "X" * 40, "INVALID_EXTERNAL_ID"),
    ]
    assert rejects.read_text(encoding="utf-8").splitlines()[0] == "line,external_id,reason"
    assert len(rejects.read_text(encoding="utf-8").splitlines()) == 14
    assert service.counts() == (2, 4)
    assert service.verify() == []
    cash = service.statement("1000")
    assert cash.closing_balance_minor == 12_200
    assert cash.postings[0].description == "Consulting, March"
    assert cash.postings[1].description == "spaced description"

    with pytest.raises(DomainError) as exc_info:
        service.import_transactions_csv(csv_path, source="BAD SOURCE")
    assert exc_info.value.code == "INVALID_SOURCE"


def test_import_io_errors(service: LedgerService, tmp_path: Path) -> None:
    missing = tmp_path / "missing.csv"
    with pytest.raises(FatalError):
        service.import_accounts_csv(missing)
    with pytest.raises(FatalError):
        service.import_transactions_csv(missing)
    sample = tmp_path / "accounts.csv"
    sample.write_text("1000,Cash,ASSET\n", encoding="utf-8")
    bad_rejects = tmp_path / "missing_dir" / "rejects.csv"
    with pytest.raises(FatalError):
        service.import_accounts_csv(sample, bad_rejects)
    with pytest.raises(FatalError):
        service.import_transactions_csv(DATA / "transactions.csv", bad_rejects)
