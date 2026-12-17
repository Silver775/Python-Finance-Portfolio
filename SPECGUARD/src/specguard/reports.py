"""Text, Markdown and JSON renderers for SpecGuard reports."""

from __future__ import annotations

import json

from specguard.models import Change, DiffReport, Severity


def to_json(report: DiffReport, *, base: str, revision: str) -> str:
    """Render the report as pretty-printed JSON."""
    return (
        json.dumps(report.to_dict(base=base, revision=revision), indent=2, ensure_ascii=False)
        + "\n"
    )


def _escape_cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", " ")


def _summary_line(report: DiffReport) -> str:
    counts = report.summary()
    return (
        f"{counts['breaking']} breaking, {counts['non_breaking']} non-breaking, "
        f"{counts['total']} total"
    )


def _changes_for(report: DiffReport, severity: Severity) -> list[Change]:
    return [item for item in report.changes if item.severity is severity]


def to_text(report: DiffReport, *, base: str, revision: str) -> str:
    """Render a human-friendly plain-text report."""
    lines = [
        "SpecGuard compatibility report",
        f"Base:     {base}",
        f"Revision: {revision}",
        f"Summary:  {_summary_line(report)}",
        "",
    ]
    if not report.changes:
        lines.append("No differences detected.")
    else:
        for severity, title in (
            (Severity.BREAKING, "Breaking changes"),
            (Severity.NON_BREAKING, "Non-breaking changes"),
        ):
            items = _changes_for(report, severity)
            if not items:
                continue
            lines.append(f"{title} ({len(items)})")
            for item in items:
                lines.append(f"  {item.code}  {item.location}")
                lines.append(f"      {item.message}")
            lines.append("")
    return "\n".join(lines).rstrip("\n") + "\n"


def to_markdown(report: DiffReport, *, base: str, revision: str) -> str:
    """Render a Markdown report suitable for pull-request comments or CI summaries."""
    lines = [
        "## SpecGuard compatibility report",
        "",
        f"- **Base:** `{base}`",
        f"- **Revision:** `{revision}`",
        f"- **Summary:** {_summary_line(report)}",
        "",
    ]
    if not report.changes:
        lines.append("No differences detected.")
        return "\n".join(lines) + "\n"
    for severity, title in (
        (Severity.BREAKING, "Breaking changes"),
        (Severity.NON_BREAKING, "Non-breaking changes"),
    ):
        items = _changes_for(report, severity)
        if not items:
            continue
        lines.append(f"### {title} ({len(items)})")
        lines.append("")
        lines.append("| Code | Location | Detail |")
        lines.append("| --- | --- | --- |")
        for item in items:
            lines.append(
                f"| `{item.code}` | `{_escape_cell(item.location)}` | "
                f"{_escape_cell(item.message)} |"
            )
        lines.append("")
    return "\n".join(lines).rstrip("\n") + "\n"


def render_report(report: DiffReport, *, base: str, revision: str, output_format: str) -> str:
    """Dispatch to the renderer selected by ``output_format``."""
    if output_format == "json":
        return to_json(report, base=base, revision=revision)
    if output_format == "markdown":
        return to_markdown(report, base=base, revision=revision)
    return to_text(report, base=base, revision=revision)
