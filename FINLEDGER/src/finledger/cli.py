"""Command-line interface for FinLedger."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections.abc import Sequence
from typing import Any

from finledger import __version__
from finledger.errors import DomainError, LedgerError
from finledger.models import Account, Direction, PostingDraft
from finledger.money import AmountError, parse_amount_to_minor
from finledger.reports import render_import_summary, render_statement, render_trial_balance
from finledger.service import LedgerService


def _parse_posting(raw: str, direction: Direction) -> PostingDraft:
    if ":" not in raw:
        raise DomainError("INVALID_POSTING", f"expected ACCOUNT:AMOUNT, got {raw!r}")
    account, _, amount_text = raw.partition(":")
    try:
        amount_minor = parse_amount_to_minor(amount_text)
    except AmountError as exc:
        raise DomainError(exc.code, str(exc)) from exc
    return PostingDraft(
        account_code=account.strip().upper(), direction=direction, amount_minor=amount_minor
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="finledger",
        description="Double-entry ledger with SQLite persistence and idempotent CSV imports.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    init_parser = subparsers.add_parser("init", help="create or validate the database schema")
    init_parser.add_argument("--db", required=True, help="path to the SQLite database")

    account_parser = subparsers.add_parser("account", help="manage chart-of-accounts entries")
    account_sub = account_parser.add_subparsers(dest="account_command", required=True)
    add_parser = account_sub.add_parser("add", help="add one account")
    add_parser.add_argument("--db", required=True)
    add_parser.add_argument("--code", required=True)
    add_parser.add_argument("--name", required=True)
    add_parser.add_argument("--type", required=True, dest="account_type")
    account_import_parser = account_sub.add_parser("import", help="import accounts from CSV")
    account_import_parser.add_argument("--db", required=True)
    account_import_parser.add_argument("--csv", required=True)
    account_import_parser.add_argument("--rejects", default=None)
    account_list_parser = account_sub.add_parser("list", help="list accounts")
    account_list_parser.add_argument("--db", required=True)
    account_list_parser.add_argument("--json", action="store_true")

    import_parser = subparsers.add_parser("import", help="import transactions from CSV")
    import_parser.add_argument("--db", required=True)
    import_parser.add_argument("--csv", required=True)
    import_parser.add_argument("--rejects", default=None)
    import_parser.add_argument("--source", default="csv")

    post_parser = subparsers.add_parser("post", help="post one balanced journal entry")
    post_parser.add_argument("--db", required=True)
    post_parser.add_argument("--date", required=True, dest="entry_date")
    post_parser.add_argument("--description", required=True)
    post_parser.add_argument("--debit", action="append", required=True, help="CODE:AMOUNT")
    post_parser.add_argument("--credit", action="append", required=True, help="CODE:AMOUNT")
    post_parser.add_argument("--external-id", default=None)

    trial_parser = subparsers.add_parser("trial-balance", help="print the trial balance")
    trial_parser.add_argument("--db", required=True)
    trial_parser.add_argument("--json", action="store_true")

    statement_parser = subparsers.add_parser("statement", help="print an account statement")
    statement_parser.add_argument("--db", required=True)
    statement_parser.add_argument("--account", required=True)
    statement_parser.add_argument("--from", dest="date_from", default=None)
    statement_parser.add_argument("--to", dest="date_to", default=None)
    statement_parser.add_argument("--json", action="store_true")

    verify_parser = subparsers.add_parser("verify", help="verify ledger invariants")
    verify_parser.add_argument("--db", required=True)
    return parser


def _render_accounts(accounts: Sequence[Account], *, as_json: bool) -> str:
    if as_json:
        payload = [
            {"code": item.code, "name": item.name, "type": item.account_type.value}
            for item in accounts
        ]
        return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    lines = [f"{'CODE':<6}  {'NAME':<32}  TYPE", "-" * 50]
    lines.extend(
        f"{item.code:<6}  {item.name[:32]:<32}  {item.account_type.value}" for item in accounts
    )
    return "\n".join(lines) + "\n"


def _handle_init(args: argparse.Namespace) -> int:
    with LedgerService(args.db):
        pass
    print(f"Database initialized: {args.db}")
    return 0


def _handle_account(args: argparse.Namespace) -> int:
    with LedgerService(args.db) as service:
        if args.account_command == "add":
            account = service.add_account(args.code, args.name, args.account_type)
            print(f"Account added: {account.code} - {account.name} ({account.account_type.value})")
            return 0
        if args.account_command == "import":
            summary = service.import_accounts_csv(args.csv, args.rejects)
            print(render_import_summary(summary), end="")
            if args.rejects is not None:
                print(f"Rejections written to: {args.rejects}")
            return 4 if summary.rejected else 0
        accounts = service.list_accounts()
        print(_render_accounts(accounts, as_json=args.json), end="")
        return 0


def _handle_import(args: argparse.Namespace) -> int:
    with LedgerService(args.db) as service:
        summary = service.import_transactions_csv(args.csv, args.rejects, source=args.source)
    print(render_import_summary(summary), end="")
    if args.rejects is not None:
        print(f"Rejections written to: {args.rejects}")
    return 4 if summary.rejected else 0


def _handle_post(args: argparse.Namespace) -> int:
    postings = [_parse_posting(item, Direction.DEBIT) for item in args.debit]
    postings.extend(_parse_posting(item, Direction.CREDIT) for item in args.credit)
    with LedgerService(args.db) as service:
        entry_id = service.post_entry(
            args.entry_date,
            args.description,
            postings,
            external_id=args.external_id,
        )
    print(f"Entry {entry_id} posted ({len(postings)} postings)")
    return 0


def _handle_trial_balance(args: argparse.Namespace) -> int:
    with LedgerService(args.db) as service:
        report = service.trial_balance()
    print(render_trial_balance(report, as_json=args.json), end="")
    return 0


def _handle_statement(args: argparse.Namespace) -> int:
    with LedgerService(args.db) as service:
        statement = service.statement(args.account, date_from=args.date_from, date_to=args.date_to)
    print(render_statement(statement, as_json=args.json), end="")
    return 0


def _handle_verify(args: argparse.Namespace) -> int:
    with LedgerService(args.db) as service:
        issues = service.verify()
        entries, postings = service.counts()
    if issues:
        print(f"Ledger verification FAILED ({len(issues)} issue(s)):")
        for issue in issues:
            print(f"- {issue}")
        return 4
    print(f"OK: ledger integrity verified ({entries} entries, {postings} postings).")
    return 0


def _run(args: argparse.Namespace) -> int:
    handlers: dict[str, Any] = {
        "init": _handle_init,
        "account": _handle_account,
        "import": _handle_import,
        "post": _handle_post,
        "trial-balance": _handle_trial_balance,
        "statement": _handle_statement,
        "verify": _handle_verify,
    }
    return int(handlers[str(args.command)](args))


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point used by the console script and ``python -m finledger``."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        return _run(args)
    except DomainError as exc:
        print(f"error {exc.code}: {exc}", file=sys.stderr)
        return 4
    except (LedgerError, OSError, sqlite3.Error) as exc:
        print(f"fatal: {exc}", file=sys.stderr)
        return 12


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
