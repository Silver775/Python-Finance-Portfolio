from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from finledger import LedgerService


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "ledger.db"


@pytest.fixture
def service(db_path: Path) -> Iterator[LedgerService]:
    with LedgerService(db_path) as svc:
        yield svc
