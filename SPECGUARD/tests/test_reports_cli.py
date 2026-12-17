from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner
from click.testing import Result as ClickResult

from specguard import Change, DiffReport, Severity, __version__, compare_specs, load_spec
from specguard.cli import cli
from specguard.reports import render_report, to_json, to_markdown, to_text

DATA = Path(__file__).resolve().parents[1] / "data"
V1 = DATA / "payments-v1.yaml"
V2 = DATA / "payments-v2.yaml"

EXPECTED_SAMPLE_CHANGES: list[tuple[str, str, str]] = [
    (
        "OPTIONAL_PARAMETER_ADDED",
        "NON_BREAKING",
        "paths./payments.get.parameters.query.cursor",
    ),
    (
        "REQUEST_FORMAT_CHANGED",
        "BREAKING",
        "paths./payments.get.parameters.query.limit.schema",
    ),
    (
        "REQUEST_ENUM_VALUE_REMOVED",
        "BREAKING",
        "paths./payments.get.parameters.query.status.schema",
    ),
    (
        "REQUEST_ENUM_VALUE_ADDED",
        "NON_BREAKING",
        "paths./payments.get.parameters.query.status.schema",
    ),
    ("REQUIRED_PARAMETER_ADDED", "BREAKING", "paths./payments.get.parameters.query.tenantId"),
    (
        "NULLABLE_REMOVED",
        "NON_BREAKING",
        "paths./payments.get.responses.200.content.application/json.schema.properties.items.items.properties.description",
    ),
    (
        "RESPONSE_PROPERTY_ADDED",
        "BREAKING",
        "paths./payments.get.responses.200.content.application/json.schema.properties.items.items.properties.idempotencyKey",
    ),
    (
        "RESPONSE_ENUM_VALUE_REMOVED",
        "NON_BREAKING",
        "paths./payments.get.responses.200.content.application/json.schema.properties.items.items.properties.status",
    ),
    (
        "RESPONSE_ENUM_VALUE_ADDED",
        "BREAKING",
        "paths./payments.get.responses.200.content.application/json.schema.properties.items.items.properties.status",
    ),
    ("RESPONSE_ADDED", "NON_BREAKING", "paths./payments.get.responses.429"),
    (
        "REQUEST_NULLABLE_REMOVED",
        "BREAKING",
        "paths./payments.post.requestBody.content.application/json.schema.properties.description",
    ),
    (
        "REQUEST_REQUIRED_PROPERTY_ADDED",
        "BREAKING",
        "paths./payments.post.requestBody.content.application/json.schema.properties.idempotencyKey",
    ),
    (
        "NULLABLE_REMOVED",
        "NON_BREAKING",
        "paths./payments.post.responses.201.content.application/json.schema.properties.description",
    ),
    (
        "RESPONSE_PROPERTY_ADDED",
        "BREAKING",
        "paths./payments.post.responses.201.content.application/json.schema.properties.idempotencyKey",
    ),
    (
        "RESPONSE_ENUM_VALUE_REMOVED",
        "NON_BREAKING",
        "paths./payments.post.responses.201.content.application/json.schema.properties.status",
    ),
    (
        "RESPONSE_ENUM_VALUE_ADDED",
        "BREAKING",
        "paths./payments.post.responses.201.content.application/json.schema.properties.status",
    ),
    ("RESPONSE_REMOVED", "BREAKING", "paths./payments.post.responses.400"),
    ("RESPONSE_ADDED", "NON_BREAKING", "paths./payments.post.responses.409"),
    (
        "NULLABLE_REMOVED",
        "NON_BREAKING",
        "paths./payments/{paymentId}.get.responses.200.content.application/json.schema.properties.description",
    ),
    (
        "RESPONSE_PROPERTY_ADDED",
        "BREAKING",
        "paths./payments/{paymentId}.get.responses.200.content.application/json.schema.properties.idempotencyKey",
    ),
    (
        "RESPONSE_ENUM_VALUE_REMOVED",
        "NON_BREAKING",
        "paths./payments/{paymentId}.get.responses.200.content.application/json.schema.properties.status",
    ),
    (
        "RESPONSE_ENUM_VALUE_ADDED",
        "BREAKING",
        "paths./payments/{paymentId}.get.responses.200.content.application/json.schema.properties.status",
    ),
    ("PATH_REMOVED", "BREAKING", "paths./payments/{paymentId}/refund"),
    ("PATH_ADDED", "NON_BREAKING", "paths./refunds"),
]


@pytest.fixture
def runner() -> CliRunner:
    return CliRunner()


def combined(result: ClickResult) -> str:
    return result.output + getattr(result, "stderr", "")


def test_sample_specs_diff_exact_changes() -> None:
    report = compare_specs(load_spec(V1), load_spec(V2))
    assert report.summary() == {"breaking": 13, "non_breaking": 11, "total": 24}
    assert report.has_breaking
    assert report.has_changes
    assert [
        (item.code, item.severity.value, item.location) for item in report.changes
    ] == EXPECTED_SAMPLE_CHANGES
    locations = [item.location for item in report.changes]
    assert locations == sorted(locations)
    assert all(item.message for item in report.changes)

    same = compare_specs(load_spec(V1), load_spec(V1))
    assert same.changes == ()
    assert not same.has_changes
    assert not same.has_breaking


def test_reports_for_empty_report() -> None:
    empty = DiffReport(changes=())
    assert to_text(empty, base="a.yaml", revision="b.yaml").endswith("No differences detected.\n")
    markdown = to_markdown(empty, base="a.yaml", revision="b.yaml")
    assert markdown.startswith("## SpecGuard compatibility report")
    assert "No differences detected." in markdown
    payload = json.loads(to_json(empty, base="a.yaml", revision="b.yaml"))
    assert payload == {
        "base": "a.yaml",
        "revision": "b.yaml",
        "summary": {"breaking": 0, "non_breaking": 0, "total": 0},
        "changes": [],
    }


def test_markdown_escapes_pipes() -> None:
    report = DiffReport(
        changes=(Change("SAMPLE_CODE", Severity.BREAKING, "paths./a|b.get", "value a | b changed"),)
    )
    rendered = to_markdown(report, base="a.yaml", revision="b.yaml")
    assert "`paths./a\\|b.get`" in rendered
    assert "value a \\| b changed" in rendered


def test_render_report_dispatch() -> None:
    report = DiffReport(changes=(Change("X", Severity.NON_BREAKING, "paths./x", "added"),))
    assert render_report(report, base="b", revision="r", output_format="text").startswith(
        "SpecGuard compatibility report"
    )
    assert render_report(report, base="b", revision="r", output_format="markdown").startswith(
        "## SpecGuard"
    )
    assert json.loads(render_report(report, base="b", revision="r", output_format="json"))[
        "changes"
    ] == [{"code": "X", "severity": "NON_BREAKING", "location": "paths./x", "message": "added"}]


def test_cli_sample_text_exits_4(runner: CliRunner) -> None:
    result = runner.invoke(cli, ["diff", str(V1), str(V2)])
    assert result.exit_code == 4
    assert "Summary:  13 breaking, 11 non-breaking, 24 total" in result.output
    assert "Breaking changes (13)" in result.output
    assert "Non-breaking changes (11)" in result.output
    assert "PATH_REMOVED  paths./payments/{paymentId}/refund" in result.output
    assert result.output.endswith("\n")


def test_cli_json_and_markdown_formats(runner: CliRunner) -> None:
    json_result = runner.invoke(cli, ["diff", str(V1), str(V2), "--format", "json"])
    assert json_result.exit_code == 4
    payload = json.loads(json_result.output)
    assert payload["base"] == str(V1)
    assert payload["revision"] == str(V2)
    assert payload["summary"] == {"breaking": 13, "non_breaking": 11, "total": 24}
    assert payload["changes"][0]["code"] == "OPTIONAL_PARAMETER_ADDED"

    md_result = runner.invoke(cli, ["diff", str(V1), str(V2), "--format", "markdown"])
    assert md_result.exit_code == 4
    assert "## SpecGuard compatibility report" in md_result.output
    assert "### Breaking changes (13)" in md_result.output
    assert "| `PATH_REMOVED` | `paths./payments/{paymentId}/refund` |" in md_result.output


def test_cli_fail_on_policies(runner: CliRunner) -> None:
    never = runner.invoke(cli, ["diff", str(V1), str(V2), "--fail-on", "never"])
    assert never.exit_code == 0
    assert "Summary:  13 breaking" in never.output
    any_result = runner.invoke(cli, ["diff", str(V1), str(V2), "--fail-on", "any"])
    assert any_result.exit_code == 4

    identical = runner.invoke(cli, ["diff", str(V1), str(V1)])
    assert identical.exit_code == 0
    assert "No differences detected." in identical.output
    identical_any = runner.invoke(cli, ["diff", str(V1), str(V1), "--fail-on", "any"])
    assert identical_any.exit_code == 0


def test_cli_non_breaking_only_policy(runner: CliRunner, tmp_path: Path) -> None:
    base = tmp_path / "base.yaml"
    revision = tmp_path / "revision.yaml"
    base.write_text("openapi: 3.0.3\npaths: {}\n", encoding="utf-8")
    revision.write_text(
        "openapi: 3.0.3\npaths:\n  /health:\n    get:\n      responses:\n"
        "        '200':\n          description: OK\n",
        encoding="utf-8",
    )
    default = runner.invoke(cli, ["diff", str(base), str(revision)])
    assert default.exit_code == 0
    assert "PATH_ADDED" in default.output
    assert "Non-breaking changes (1)" in default.output
    strict = runner.invoke(cli, ["diff", str(base), str(revision), "--fail-on", "any"])
    assert strict.exit_code == 4
    lenient = runner.invoke(cli, ["diff", str(base), str(revision), "--fail-on", "never"])
    assert lenient.exit_code == 0


def test_cli_output_file(runner: CliRunner, tmp_path: Path) -> None:
    target = tmp_path / "report.md"
    result = runner.invoke(
        cli,
        [
            "diff",
            str(V1),
            str(V2),
            "--format",
            "markdown",
            "--output",
            str(target),
            "--fail-on",
            "never",
        ],
    )
    assert result.exit_code == 0
    assert f"Report written to {target}" in result.output
    raw = target.read_bytes()
    assert b"\r\n" not in raw
    text = raw.decode("utf-8")
    assert text.startswith("## SpecGuard compatibility report\n")
    assert "### Non-breaking changes (11)" in text


def test_cli_fatal_errors(runner: CliRunner, tmp_path: Path) -> None:
    missing = runner.invoke(cli, ["diff", str(tmp_path / "missing.yaml"), str(V1)])
    assert missing.exit_code == 12
    assert "error: cannot read" in combined(missing)

    broken = tmp_path / "broken.yaml"
    broken.write_text("openapi: [unclosed", encoding="utf-8")
    invalid = runner.invoke(cli, ["diff", str(broken), str(V1)])
    assert invalid.exit_code == 12
    assert "invalid YAML/JSON" in combined(invalid)

    swagger = tmp_path / "swagger.yaml"
    swagger.write_text(
        "swagger: '2.0'\ninfo: {title: Old, version: '1'}\npaths: {}\n", encoding="utf-8"
    )
    old = runner.invoke(cli, ["diff", str(swagger), str(V1)])
    assert old.exit_code == 12
    assert "only OpenAPI 3.x" in combined(old)

    external = tmp_path / "external.yaml"
    external.write_text(
        "openapi: 3.0.3\npaths:\n  /x:\n    get:\n      responses:\n        '200':\n"
        "          description: OK\n          content:\n            application/json:\n"
        "              schema:\n                $ref: 'common.yaml#/Thing'\n",
        encoding="utf-8",
    )
    unresolved = runner.invoke(cli, ["diff", str(external), str(external)])
    assert unresolved.exit_code == 12
    assert "only local references" in combined(unresolved)

    good = tmp_path / "good.yaml"
    good.write_text("openapi: 3.0.3\npaths: {}\n", encoding="utf-8")
    write_error = runner.invoke(
        cli,
        [
            "diff",
            str(good),
            str(good),
            "--output",
            str(tmp_path / "missing-dir" / "out.txt"),
        ],
    )
    assert write_error.exit_code == 12
    assert "cannot write report" in combined(write_error)


def test_cli_version_help_and_usage(runner: CliRunner) -> None:
    version = runner.invoke(cli, ["--version"])
    assert version.exit_code == 0
    assert __version__ in version.output
    help_result = runner.invoke(cli, ["diff", "--help"])
    assert help_result.exit_code == 0
    assert "--fail-on" in help_result.output
    usage_error = runner.invoke(cli, ["diff"])
    assert usage_error.exit_code == 2
