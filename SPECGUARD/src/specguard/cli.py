"""Command-line interface for SpecGuard."""

from __future__ import annotations

from pathlib import Path

import click

from specguard import __version__
from specguard.diff import compare_specs
from specguard.errors import SpecError
from specguard.loader import load_spec
from specguard.reports import render_report

EXIT_OK = 0
EXIT_POLICY = 4
EXIT_FATAL = 12


@click.group(context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option(__version__, "--version", prog_name="specguard")
def cli() -> None:
    """Detect breaking changes between two OpenAPI 3.x specifications."""


@cli.command("diff")
@click.argument("base", type=click.Path(dir_okay=False, path_type=Path))
@click.argument("revision", type=click.Path(dir_okay=False, path_type=Path))
@click.option(
    "--format",
    "output_format",
    type=click.Choice(["text", "markdown", "json"]),
    default="text",
    show_default=True,
    help="Report format.",
)
@click.option(
    "--output",
    "output_path",
    type=click.Path(dir_okay=False, path_type=Path),
    default=None,
    help="Write the report to a file instead of standard output.",
)
@click.option(
    "--fail-on",
    "fail_on",
    type=click.Choice(["breaking", "any", "never"]),
    default="breaking",
    show_default=True,
    help="Exit with code 4 when the selected kind of change is detected.",
)
def diff_command(
    base: Path,
    revision: Path,
    output_format: str,
    output_path: Path | None,
    fail_on: str,
) -> None:
    """Compare BASE against REVISION and classify compatibility changes.

    Exit codes: 0 no policy violation, 4 policy violation, 12 unreadable or
    invalid specification.
    """
    try:
        base_spec = load_spec(base)
        revision_spec = load_spec(revision)
        report = compare_specs(base_spec, revision_spec)
    except SpecError as exc:
        click.echo(f"error: {exc}", err=True)
        raise SystemExit(EXIT_FATAL) from exc

    rendered = render_report(
        report,
        base=str(base),
        revision=str(revision),
        output_format=output_format,
    )
    if output_path is None:
        click.echo(rendered, nl=False)
    else:
        try:
            output_path.write_text(rendered, encoding="utf-8", newline="\n")
        except OSError as exc:
            click.echo(f"error: cannot write report {output_path}: {exc}", err=True)
            raise SystemExit(EXIT_FATAL) from exc
        click.echo(f"Report written to {output_path}")

    if fail_on == "never":
        code = EXIT_OK
    elif fail_on == "any":
        code = EXIT_POLICY if report.has_changes else EXIT_OK
    else:
        code = EXIT_POLICY if report.has_breaking else EXIT_OK
    if code != EXIT_OK:
        raise SystemExit(code)


if __name__ == "__main__":  # pragma: no cover
    cli()
