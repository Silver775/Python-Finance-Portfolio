from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from finledger.cli import main

DATA = Path(__file__).resolve().parents[1] / "data"


def test_init_account_add_list_and_errors(
    db_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["init", "--db", str(db_path)]) == 0
    assert "Database initialized" in capsys.readouterr().out

    args = [
        "account",
        "add",
        "--db",
        str(db_path),
        "--code",
        "1000",
        "--name",
        "Cash",
        "--type",
        "asset",
    ]
    assert main(args) == 0
    assert "Account added: 1000 - Cash (ASSET)" in capsys.readouterr().out

    assert main(args) == 4
    assert "DUPLICATE_ACCOUNT" in capsys.readouterr().err
    assert (
        main(
            [
                "account",
                "add",
                "--db",
                str(db_path),
                "--code",
                "4000",
                "--name",
                "Revenue",
                "--type",
                "INCOME",
            ]
        )
        == 0
    )
    capsys.readouterr()

    assert main(["account", "list", "--db", str(db_path)]) == 0
    text = capsys.readouterr().out
    assert "CODE" in text
    assert "Cash" in text
    assert main(["account", "list", "--db", str(db_path), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload == [
        {"code": "1000", "name": "Cash", "type": "ASSET"},
        {"code": "4000", "name": "Revenue", "type": "INCOME"},
    ]

    bad = [
        "account",
        "add",
        "--db",
        str(db_path),
        "--code",
        "2000",
        "--name",
        "Loan",
        "--type",
        "BOND",
    ]
    assert main(bad) == 4
    assert "INVALID_TYPE" in capsys.readouterr().err


def test_import_sample_and_reports(
    db_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    account_rejects = tmp_path / "account_rejects.csv"
    assert (
        main(
            [
                "account",
                "import",
                "--db",
                str(db_path),
                "--csv",
                str(DATA / "chart_of_accounts.csv"),
                "--rejects",
                str(account_rejects),
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "Imported: 7" in out
    assert "Rejected: 0" in out
    assert "Rejections written to:" in out
    assert account_rejects.read_text(encoding="utf-8") == "line,code,reason\n"

    rejects = tmp_path / "rejected_transactions.csv"
    assert (
        main(
            [
                "import",
                "--db",
                str(db_path),
                "--csv",
                str(DATA / "transactions.csv"),
                "--rejects",
                str(rejects),
            ]
        )
        == 4
    )
    out = capsys.readouterr().out
    assert "Rows: 11" in out
    assert "Imported: 6" in out
    assert "Skipped duplicates: 1" in out
    assert "Rejected: 4" in out
    assert "Reasons: INVALID_AMOUNT=1, INVALID_DATE=1, SAME_ACCOUNT=1" in out
    assert "UNKNOWN_DEBIT_ACCOUNT=1" in out
    assert "Rejections written to:" in out
    assert len(rejects.read_text(encoding="utf-8").splitlines()) == 5

    assert main(["trial-balance", "--db", str(db_path)]) == 0
    out = capsys.readouterr().out
    assert "Trial balance (EUR)" in out
    assert "Balanced: yes" in out
    assert "35222.50" in out
    assert "29167.50" in out

    assert main(["trial-balance", "--db", str(db_path), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["balanced"] is True
    assert payload["total_debits_minor"] == 3_522_250
    assert len(payload["rows"]) == 7
    cash_row = next(row for row in payload["rows"] if row["code"] == "1000")
    assert cash_row["balance_minor"] == 2_916_750

    assert main(["statement", "--db", str(db_path), "--account", "1000"]) == 0
    out = capsys.readouterr().out
    assert "Account statement: 1000 - Cash (ASSET, EUR)" in out
    assert "Opening balance: 0.00" in out
    assert "Closing balance: 29167.50" in out

    assert (
        main(
            [
                "statement",
                "--db",
                str(db_path),
                "--account",
                "1000",
                "--from",
                "2026-01-11",
                "--to",
                "2026-01-31",
                "--json",
            ]
        )
        == 0
    )
    statement = json.loads(capsys.readouterr().out)
    assert statement["opening_balance_minor"] == 2_950_000
    assert statement["closing_balance_minor"] == 2_916_750
    assert len(statement["postings"]) == 2
    assert statement["account"]["type"] == "ASSET"

    assert main(["verify", "--db", str(db_path)]) == 0
    assert "OK: ledger integrity verified (6 entries, 12 postings)." in capsys.readouterr().out


def test_post_command(db_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert (
        main(
            [
                "account",
                "import",
                "--db",
                str(db_path),
                "--csv",
                str(DATA / "chart_of_accounts.csv"),
            ]
        )
        == 0
    )
    capsys.readouterr()
    command = [
        "post",
        "--db",
        str(db_path),
        "--date",
        "2026-02-01",
        "--description",
        "Manual adjustment",
        "--debit",
        "1000:125.50",
        "--credit",
        "4000:125.50",
        "--external-id",
        "MAN-001",
    ]
    assert main(command) == 0
    assert "Entry 1 posted (2 postings)" in capsys.readouterr().out
    assert main(command) == 4
    assert "DUPLICATE_ENTRY" in capsys.readouterr().err

    assert (
        main(
            [
                "post",
                "--db",
                str(db_path),
                "--date",
                "2026-02-02",
                "--description",
                "Unbalanced",
                "--debit",
                "1000:10.00",
                "--credit",
                "4000:9.99",
            ]
        )
        == 4
    )
    assert "UNBALANCED_ENTRY" in capsys.readouterr().err

    assert (
        main(
            [
                "post",
                "--db",
                str(db_path),
                "--date",
                "2026-02-02",
                "--description",
                "Bad format",
                "--debit",
                "1000",
                "--credit",
                "4000:1.00",
            ]
        )
        == 4
    )
    assert "INVALID_POSTING" in capsys.readouterr().err

    assert (
        main(
            [
                "post",
                "--db",
                str(db_path),
                "--date",
                "2026-02-02",
                "--description",
                "Bad amount",
                "--debit",
                "1000:abc",
                "--credit",
                "4000:1.00",
            ]
        )
        == 4
    )
    assert "INVALID_AMOUNT" in capsys.readouterr().err

    assert (
        main(
            [
                "post",
                "--db",
                str(db_path),
                "--date",
                "2026-02-02",
                "--description",
                "Unknown account",
                "--debit",
                "9999:1.00",
                "--credit",
                "4000:1.00",
            ]
        )
        == 4
    )
    assert "UNKNOWN_ACCOUNT" in capsys.readouterr().err

    assert (
        main(
            [
                "post",
                "--db",
                str(db_path),
                "--date",
                "2026-02-03",
                "--description",
                "No external id",
                "--debit",
                "5000:20.00",
                "--credit",
                "1000:20.00",
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert main(["trial-balance", "--db", str(db_path), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["total_debits_minor"] == 14_550
    assert payload["balanced"] is True


def test_verify_failure_and_fatal_errors(
    db_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert (
        main(
            [
                "account",
                "import",
                "--db",
                str(db_path),
                "--csv",
                str(DATA / "chart_of_accounts.csv"),
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert (
        main(
            [
                "import",
                "--db",
                str(db_path),
                "--csv",
                str(DATA / "transactions.csv"),
            ]
        )
        == 4
    )
    capsys.readouterr()

    raw = sqlite3.connect(db_path)
    try:
        raw.execute("DELETE FROM postings WHERE id = 1")
        raw.commit()
    finally:
        raw.close()
    assert main(["verify", "--db", str(db_path)]) == 4
    out = capsys.readouterr().out
    assert "FAILED" in out
    assert "fewer than two postings" in out

    assert main(["import", "--db", str(db_path), "--csv", str(tmp_path / "missing.csv")]) == 12
    assert "fatal:" in capsys.readouterr().err
    assert (
        main(
            [
                "account",
                "import",
                "--db",
                str(db_path),
                "--csv",
                str(tmp_path / "missing.csv"),
            ]
        )
        == 12
    )
    assert "fatal:" in capsys.readouterr().err

    clean = tmp_path / "clean.csv"
    clean.write_text("", encoding="utf-8")
    assert (
        main(
            [
                "import",
                "--db",
                str(db_path),
                "--csv",
                str(clean),
                "--rejects",
                str(tmp_path / "missing_dir" / "rejects.csv"),
            ]
        )
        == 12
    )
    assert "cannot write rejections file" in capsys.readouterr().err

    bad_db = tmp_path / "directory.db"
    bad_db.mkdir()
    assert main(["init", "--db", str(bad_db)]) == 12
    assert "fatal:" in capsys.readouterr().err

    assert main(["statement", "--db", str(db_path), "--account", "9999"]) == 4
    assert "UNKNOWN_ACCOUNT" in capsys.readouterr().err
    assert (
        main(
            [
                "statement",
                "--db",
                str(db_path),
                "--account",
                "1000",
                "--from",
                "2026-02-30",
            ]
        )
        == 4
    )
    assert "INVALID_DATE" in capsys.readouterr().err
    assert (
        main(
            [
                "statement",
                "--db",
                str(db_path),
                "--account",
                "1000",
                "--from",
                "2026-02-01",
                "--to",
                "2026-01-01",
            ]
        )
        == 4
    )
    assert "INVALID_DATE_RANGE" in capsys.readouterr().err


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["--version"])
    assert exc_info.value.code == 0
    assert "finledger 1.0.0" in capsys.readouterr().out
