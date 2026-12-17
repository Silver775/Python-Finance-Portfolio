"""Shared fixtures for the HookRelay test-suite."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from hookrelay.app import create_app
from hookrelay.config import Settings
from hookrelay.service import HookRelayService


class FakeClock:
    """Deterministic clock for service and worker tests."""

    def __init__(self, start: float = 1_700_000_000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> float:
        self.now += seconds
        return self.now


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        database_path=str(tmp_path / "hookrelay.db"),
        max_attempts=3,
        base_backoff_seconds=2.0,
        max_backoff_seconds=10.0,
        request_timeout_seconds=1.0,
        max_response_body_chars=200,
        poll_seconds=0.01,
    )


@pytest.fixture
def service(settings: Settings, clock: FakeClock) -> HookRelayService:
    return HookRelayService(settings, clock=clock)


@pytest.fixture
def client(settings: Settings) -> TestClient:
    app = create_app(settings)
    with TestClient(app) as test_client:
        yield test_client
