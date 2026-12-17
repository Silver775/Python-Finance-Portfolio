"""Immutable domain models for FinLedger."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class Direction(StrEnum):
    """Posting direction in a double-entry journal."""

    DEBIT = "DEBIT"
    CREDIT = "CREDIT"


class AccountType(StrEnum):
    """Chart-of-accounts classification."""

    ASSET = "ASSET"
    LIABILITY = "LIABILITY"
    EQUITY = "EQUITY"
    INCOME = "INCOME"
    EXPENSE = "EXPENSE"

    @property
    def debit_normal(self) -> bool:
        """Return True when the account increases on the debit side."""
        return self in (AccountType.ASSET, AccountType.EXPENSE)


@dataclass(frozen=True)
class Account:
    """An account in the chart of accounts."""

    code: str
    name: str
    account_type: AccountType


@dataclass(frozen=True)
class PostingDraft:
    """A posting requested by a caller before validation and persistence."""

    account_code: str
    direction: Direction
    amount_minor: int


@dataclass(frozen=True)
class PostingRecord:
    """A persisted posting joined with its journal entry metadata."""

    entry_id: int
    entry_date: str
    description: str
    source: str
    external_id: str | None
    direction: Direction
    amount_minor: int


@dataclass(frozen=True)
class TrialBalanceRow:
    """Debit and credit totals for one account."""

    account: Account
    debits_minor: int
    credits_minor: int
    net_minor: int

    @property
    def balance_minor(self) -> int:
        """Signed balance in the account's normal direction."""
        if self.account.account_type.debit_normal:
            return self.net_minor
        return -self.net_minor


@dataclass(frozen=True)
class TrialBalance:
    """Trial balance report across all accounts."""

    rows: tuple[TrialBalanceRow, ...]
    total_debits_minor: int
    total_credits_minor: int

    @property
    def balanced(self) -> bool:
        """Return True when total debits equal total credits."""
        return self.total_debits_minor == self.total_credits_minor


@dataclass(frozen=True)
class StatementPosting:
    """A posting line in an account statement with its running balance."""

    entry_id: int
    entry_date: str
    description: str
    source: str
    external_id: str | None
    direction: Direction
    amount_minor: int
    balance_minor: int


@dataclass(frozen=True)
class AccountStatement:
    """Account statement for an optional inclusive date range."""

    account: Account
    date_from: str | None
    date_to: str | None
    opening_balance_minor: int
    closing_balance_minor: int
    postings: tuple[StatementPosting, ...]


@dataclass(frozen=True)
class ImportRejection:
    """A rejected CSV row with its stable reason code."""

    line: int
    key: str
    reason: str
    detail: str


@dataclass(frozen=True)
class ImportSummary:
    """Outcome of an account or transaction CSV import."""

    total_rows: int
    imported: int
    skipped_duplicates: int
    rejections: tuple[ImportRejection, ...]

    @property
    def rejected(self) -> int:
        """Number of rejected rows."""
        return len(self.rejections)
