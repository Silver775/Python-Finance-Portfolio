"""Text and JSON renderers for FinLedger reports."""

from __future__ import annotations

import json
from collections import Counter
from typing import Any

from finledger.models import AccountStatement, ImportSummary, TrialBalance
from finledger.money import format_minor


def _clip(value: str, width: int) -> str:
    if len(value) <= width:
        return value
    return value[: width - 1] + "~"


def trial_balance_to_dict(report: TrialBalance) -> dict[str, Any]:
    """Convert a trial balance to a JSON-serialisable dictionary."""
    return {
        "rows": [
            {
                "code": row.account.code,
                "name": row.account.name,
                "type": row.account.account_type.value,
                "debits_minor": row.debits_minor,
                "credits_minor": row.credits_minor,
                "net_minor": row.net_minor,
                "balance_minor": row.balance_minor,
            }
            for row in report.rows
        ],
        "total_debits_minor": report.total_debits_minor,
        "total_credits_minor": report.total_credits_minor,
        "balanced": report.balanced,
    }


def render_trial_balance(report: TrialBalance, *, as_json: bool = False) -> str:
    """Render a trial balance as JSON or a fixed-width text table."""
    if as_json:
        return json.dumps(trial_balance_to_dict(report), indent=2, ensure_ascii=False) + "\n"
    header = (
        f"{'CODE':<6}  {'NAME':<24}  {'TYPE':<10}  {'DEBITS':>15}  {'CREDITS':>15}  {'BALANCE':>15}"
    )
    lines = ["Trial balance (EUR)", header, "-" * len(header)]
    for row in report.rows:
        lines.append(
            f"{row.account.code:<6}  {_clip(row.account.name, 24):<24}  "
            f"{row.account.account_type.value:<10}  "
            f"{format_minor(row.debits_minor):>15}  "
            f"{format_minor(row.credits_minor):>15}  "
            f"{format_minor(row.balance_minor):>15}"
        )
    lines.append("-" * len(header))
    lines.append(
        f"{'TOTAL':<6}  {'':<24}  {'':<10}  "
        f"{format_minor(report.total_debits_minor):>15}  "
        f"{format_minor(report.total_credits_minor):>15}  {'':>15}"
    )
    lines.append(f"Balanced: {'yes' if report.balanced else 'NO'}")
    return "\n".join(lines) + "\n"


def statement_to_dict(statement: AccountStatement) -> dict[str, Any]:
    """Convert an account statement to a JSON-serialisable dictionary."""
    return {
        "account": {
            "code": statement.account.code,
            "name": statement.account.name,
            "type": statement.account.account_type.value,
        },
        "date_from": statement.date_from,
        "date_to": statement.date_to,
        "opening_balance_minor": statement.opening_balance_minor,
        "closing_balance_minor": statement.closing_balance_minor,
        "postings": [
            {
                "entry_id": line.entry_id,
                "date": line.entry_date,
                "description": line.description,
                "source": line.source,
                "external_id": line.external_id,
                "direction": line.direction.value,
                "amount_minor": line.amount_minor,
                "balance_minor": line.balance_minor,
            }
            for line in statement.postings
        ],
    }


def render_statement(statement: AccountStatement, *, as_json: bool = False) -> str:
    """Render an account statement as JSON or a fixed-width text table."""
    if as_json:
        return json.dumps(statement_to_dict(statement), indent=2, ensure_ascii=False) + "\n"
    period = f"{statement.date_from or 'beginning'} to {statement.date_to or 'latest'}"
    header = (
        f"{'DATE':<10}  {'ENTRY':>5}  {'REF':<12}  {'DESCRIPTION':<28}  "
        f"{'DEBIT':>13}  {'CREDIT':>13}  {'BALANCE':>14}"
    )
    lines = [
        f"Account statement: {statement.account.code} - "
        f"{statement.account.name} ({statement.account.account_type.value}, EUR)",
        f"Period: {period}",
        f"Opening balance: {format_minor(statement.opening_balance_minor)}",
        header,
        "-" * len(header),
    ]
    for line in statement.postings:
        reference = line.external_id if line.external_id is not None else line.source
        debit = format_minor(line.amount_minor) if line.direction.value == "DEBIT" else "-"
        credit = format_minor(line.amount_minor) if line.direction.value == "CREDIT" else "-"
        lines.append(
            f"{line.entry_date:<10}  {line.entry_id:>5}  {_clip(reference, 12):<12}  "
            f"{_clip(line.description, 28):<28}  "
            f"{debit:>13}  {credit:>13}  {format_minor(line.balance_minor):>14}"
        )
    lines.append("-" * len(header))
    lines.append(f"Closing balance: {format_minor(statement.closing_balance_minor)}")
    return "\n".join(lines) + "\n"


def render_import_summary(summary: ImportSummary) -> str:
    """Render a concise import summary with a rejection reason breakdown."""
    lines = [
        f"Rows: {summary.total_rows}",
        f"Imported: {summary.imported}",
        f"Skipped duplicates: {summary.skipped_duplicates}",
        f"Rejected: {summary.rejected}",
    ]
    if summary.rejections:
        counts = Counter(item.reason for item in summary.rejections)
        breakdown = ", ".join(f"{reason}={count}" for reason, count in sorted(counts.items()))
        lines.append(f"Reasons: {breakdown}")
    return "\n".join(lines) + "\n"
