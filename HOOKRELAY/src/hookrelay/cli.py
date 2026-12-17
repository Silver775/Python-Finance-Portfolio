"""Command-line interface for HookRelay: ``serve``, ``worker`` and ``demo``."""

from __future__ import annotations

import sqlite3
from dataclasses import replace
from typing import NoReturn

import click
import uvicorn

from hookrelay import __version__
from hookrelay.app import create_app
from hookrelay.config import Settings
from hookrelay.demo import run_demo
from hookrelay.errors import HookRelayError
from hookrelay.service import HookRelayService
from hookrelay.worker import DeliveryWorker

EXIT_FATAL = 12
_FATAL_ERRORS = (HookRelayError, ValueError, OSError, sqlite3.Error)


@click.group(context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option(__version__, "--version", prog_name="hookrelay")
def cli() -> None:
    """HookRelay: signed webhook delivery with retries, dead-letter and replay."""


def _load_settings(db_path: str | None) -> Settings:
    settings = Settings.from_env()
    if db_path is not None:
        settings = replace(settings, database_path=db_path)
    return settings


def _fatal(exc: Exception) -> NoReturn:
    click.echo(f"error: {exc}", err=True)
    raise SystemExit(EXIT_FATAL)


@cli.command("serve")
@click.option(
    "--db", "db_path", default=None, help="SQLite database path (overrides HOOKRELAY_DB)."
)
@click.option("--host", default="127.0.0.1", show_default=True, help="Bind address.")
@click.option(
    "--port",
    type=click.IntRange(0, 65535),
    default=8000,
    show_default=True,
    help="Bind port.",
)
def serve_command(db_path: str | None, host: str, port: int) -> None:
    """Run the HookRelay HTTP API with Uvicorn."""
    try:
        settings = _load_settings(db_path)
        app = create_app(settings)
        click.echo(
            f"HookRelay API listening on http://{host}:{port} (db: {settings.database_path})"
        )
        uvicorn.run(app, host=host, port=port, log_level="info")
    except _FATAL_ERRORS as exc:
        _fatal(exc)


@cli.command("worker")
@click.option(
    "--db", "db_path", default=None, help="SQLite database path (overrides HOOKRELAY_DB)."
)
@click.option("--once", is_flag=True, help="Process currently due deliveries once and exit.")
@click.option("--limit", type=click.IntRange(1, 500), default=20, show_default=True)
@click.option(
    "--poll-seconds",
    type=float,
    default=None,
    help="Idle poll interval (defaults to HOOKRELAY_POLL_SECONDS).",
)
def worker_command(db_path: str | None, once: bool, limit: int, poll_seconds: float | None) -> None:
    """Process due deliveries; loops until interrupted unless --once is given."""
    try:
        settings = _load_settings(db_path)
        service = HookRelayService(settings)
        worker = DeliveryWorker(service)
        if once:
            summary = worker.run_once(limit=limit)
            click.echo(
                f"Processed {summary.processed} deliveries: delivered={summary.delivered}, "
                f"retrying={summary.retrying}, dead={summary.dead}"
            )
            return
        interval = settings.poll_seconds if poll_seconds is None else poll_seconds
        if interval <= 0:
            raise ValueError("--poll-seconds must be positive")
        click.echo(
            f"HookRelay worker started (db: {settings.database_path}); polling every {interval}s"
        )
        try:
            worker.run_forever(poll_seconds=interval, limit=limit)
        except KeyboardInterrupt:
            click.echo("Worker stopped.")
    except _FATAL_ERRORS as exc:
        _fatal(exc)


@cli.command("demo")
@click.option(
    "--db",
    "db_path",
    default=None,
    help="Database path (defaults to a temporary directory; an existing file is recreated).",
)
def demo_command(db_path: str | None) -> None:
    """Run a self-contained local demo with a loopback receiver."""
    try:
        run_demo(db_path, out=click.echo)
    except (*_FATAL_ERRORS, RuntimeError) as exc:
        _fatal(exc)


if __name__ == "__main__":  # pragma: no cover
    cli(prog_name="hookrelay")
