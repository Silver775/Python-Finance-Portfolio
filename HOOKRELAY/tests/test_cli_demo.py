"""Tests for the CLI, the end-to-end demo and the loopback demo receiver."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest
from click.testing import CliRunner, Result

from hookrelay.cli import cli
from hookrelay.config import Settings
from hookrelay.delivery import SendResult
from hookrelay.demo import run_demo
from hookrelay.demo_receiver import DemoReceiver
from hookrelay.service import HookRelayService


def combined(result: Result) -> str:
    """Return stdout and stderr regardless of the Click version."""
    return result.output + getattr(result, "stderr", "")


def test_version_and_help() -> None:
    runner = CliRunner()
    version = runner.invoke(cli, ["--version"])
    assert version.exit_code == 0
    assert "hookrelay, version 1.0.0" in version.output

    help_result = runner.invoke(cli, ["--help"])
    assert help_result.exit_code == 0
    for command in ("serve", "worker", "demo"):
        assert command in help_result.output


def test_demo_command_runs_end_to_end(tmp_path: Path) -> None:
    runner = CliRunner()
    db_path = tmp_path / "nested" / "demo.db"
    # An existing stale file is recreated by the demo.
    db_path.parent.mkdir(parents=True)
    db_path.write_text("stale", encoding="utf-8")
    result = runner.invoke(cli, ["demo", "--db", str(db_path)])
    assert result.exit_code == 0, combined(result)
    output = result.output
    assert "Receiver listening at http://127.0.0.1:" in output
    assert "Endpoint registered" in output
    assert "Secret (returned only at creation): whsec_" in output
    assert "replay" in output.lower()
    assert "Unsubscribed event customer.created: deliveries created: 0" in output
    assert "Worker pass 1: processed=1, delivered=0, retrying=1, dead=0" in output
    assert "Worker pass 2: processed=1, delivered=1, retrying=0, dead=0" in output
    assert "attempt trail: 503/RETRY, 200/DELIVERED" in output
    assert "Signature valid: yes" in output
    assert "Demo completed: delivered after one retry with a valid HMAC signature." in output
    assert db_path.exists()
    assert db_path.stat().st_size > 0


def test_run_demo_uses_temporary_database_by_default() -> None:
    lines: list[str] = []
    run_demo(out=lines.append)
    text = "\n".join(lines)
    assert "Demo completed" in text
    assert "status=DELIVERED" in text


def test_worker_once_on_empty_database(tmp_path: Path) -> None:
    runner = CliRunner()
    db_path = tmp_path / "empty.db"
    result = runner.invoke(cli, ["worker", "--db", str(db_path), "--once"])
    assert result.exit_code == 0, combined(result)
    assert "Processed 0 deliveries: delivered=0, retrying=0, dead=0" in result.output
    assert db_path.exists()


def test_worker_once_uses_env_database(tmp_path: Path) -> None:
    runner = CliRunner()
    db_path = tmp_path / "env.db"
    result = runner.invoke(
        cli,
        ["worker", "--once"],
        env={"HOOKRELAY_DB": str(db_path), "HOOKRELAY_MAX_ATTEMPTS": "2"},
    )
    assert result.exit_code == 0, combined(result)
    assert db_path.exists()
    assert Settings.from_env({"HOOKRELAY_DB": str(db_path)}).database_path == str(db_path)


def test_worker_once_processes_due_delivery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "work.db"
    settings = Settings(database_path=str(db_path), max_attempts=2)
    service = HookRelayService(settings)
    service.register_endpoint("https://hooks.example.test/hook", "Hook", ["invoice.paid"])
    service.ingest_event("invoice.paid", {"invoice_id": "INV-1"})

    calls: list[str] = []

    def fake_send(url: str, body: bytes, headers: dict[str, str], **kwargs: Any) -> SendResult:
        calls.append(url)
        return SendResult(
            status_code=200,
            response_body="ok",
            error=None,
            duration_ms=3,
            retry_after_header=None,
        )

    monkeypatch.setattr("hookrelay.worker.send_request", fake_send)
    runner = CliRunner()
    result = runner.invoke(cli, ["worker", "--db", str(db_path), "--once", "--limit", "5"])
    assert result.exit_code == 0, combined(result)
    assert "Processed 1 deliveries: delivered=1, retrying=0, dead=0" in result.output
    assert calls == ["https://hooks.example.test/hook"]
    assert service.delivery_counts() == {"PENDING": 0, "DELIVERED": 1, "DEAD": 0}


def test_worker_loop_stops_on_keyboard_interrupt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def interrupt(*_args: object, **_kwargs: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr("hookrelay.cli.DeliveryWorker.run_forever", interrupt)
    runner = CliRunner()
    result = runner.invoke(
        cli, ["worker", "--db", str(tmp_path / "loop.db"), "--poll-seconds", "0.5"]
    )
    assert result.exit_code == 0, combined(result)
    assert "HookRelay worker started" in result.output
    assert "polling every 0.5s" in result.output
    assert "Worker stopped." in result.output


def test_worker_rejects_non_positive_poll_interval(tmp_path: Path) -> None:
    runner = CliRunner()
    result = runner.invoke(
        cli, ["worker", "--db", str(tmp_path / "poll.db"), "--poll-seconds", "0"]
    )
    assert result.exit_code == 12
    assert "error: --poll-seconds must be positive" in combined(result)


def test_worker_fatal_error_when_database_is_a_directory(tmp_path: Path) -> None:
    runner = CliRunner()
    result = runner.invoke(cli, ["worker", "--db", str(tmp_path), "--once"])
    assert result.exit_code == 12
    assert "error:" in combined(result)


def test_worker_usage_errors_exit_with_code_2() -> None:
    runner = CliRunner()
    result = runner.invoke(cli, ["worker", "--once", "--limit", "0"])
    assert result.exit_code == 2


def test_serve_runs_uvicorn_with_expected_arguments(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: dict[str, Any] = {}

    def fake_run(app: Any, **kwargs: Any) -> None:
        captured["app"] = app
        captured["kwargs"] = kwargs

    monkeypatch.setattr("hookrelay.cli.uvicorn.run", fake_run)
    db_path = tmp_path / "serve.db"
    runner = CliRunner()
    result = runner.invoke(
        cli,
        ["serve", "--db", str(db_path), "--host", "127.0.0.1", "--port", "8123"],
    )
    assert result.exit_code == 0, combined(result)
    assert f"HookRelay API listening on http://127.0.0.1:8123 (db: {db_path})" in result.output
    assert captured["kwargs"] == {"host": "127.0.0.1", "port": 8123, "log_level": "info"}
    app = captured["app"]
    assert app.title == "HookRelay"
    assert app.state.settings.database_path == str(db_path)
    assert db_path.exists()


def test_serve_reports_invalid_environment(tmp_path: Path) -> None:
    runner = CliRunner()
    result = runner.invoke(
        cli,
        ["serve", "--db", str(tmp_path / "serve.db")],
        env={"HOOKRELAY_MAX_ATTEMPTS": "many"},
    )
    assert result.exit_code == 12
    output = combined(result)
    assert "error: HOOKRELAY_MAX_ATTEMPTS must be an integer" in output


def test_serve_rejects_invalid_port() -> None:
    runner = CliRunner()
    result = runner.invoke(cli, ["serve", "--port", "70000"])
    assert result.exit_code == 2


def test_demo_reports_runtime_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("receiver exploded")

    monkeypatch.setattr("hookrelay.cli.run_demo", broken)
    runner = CliRunner()
    result = runner.invoke(cli, ["demo"])
    assert result.exit_code == 12
    assert "error: receiver exploded" in combined(result)


def test_demo_receiver_contract() -> None:
    with DemoReceiver(fail_first=True) as receiver:
        url = receiver.url
        assert url.startswith("http://127.0.0.1:")
        assert url.endswith("/hooks")
        assert receiver.requests == []

        first = httpx.post(url, json={"hello": "world"})
        assert first.status_code == 503
        assert first.json() == {"status": "temporary failure"}

        second = httpx.post(url, content=b"plain body", headers={"X-Test": "yes"})
        assert second.status_code == 200
        assert second.json() == {"status": "accepted"}

        captured = receiver.requests
        assert len(captured) == 2
        assert captured[0].path == "/hooks"
        assert captured[0].header("content-type") == "application/json"
        assert captured[0].header("X-Unknown") is None
        assert captured[0].json_body() == {"hello": "world"}
        assert captured[1].body == b"plain body"
        assert captured[1].header("x-test") == "yes"


def test_demo_receiver_can_accept_everything() -> None:
    with DemoReceiver(fail_first=False) as receiver:
        for _ in range(2):
            response = httpx.post(receiver.url, content=b"{}")
            assert response.status_code == 200
        assert len(receiver.requests) == 2


def test_demo_receiver_direct_handle_request() -> None:
    sender = DemoReceiver()
    try:
        status, headers, body = sender.handle_request("/hooks", {}, b"{}")
        assert status == 503
        assert headers == {}
        status, _headers, body = sender.handle_request("/hooks", {}, b"{}")
        assert status == 200
        assert body == b'{"status":"accepted"}'
    finally:
        # Never started: shutdown() still cleans up the server socket.
        sender.stop()
