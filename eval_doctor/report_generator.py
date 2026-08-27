"""Render the audit report: rich console summary + markdown + JSON files."""

from __future__ import annotations

from pathlib import Path

from rich.console import Console
from rich.table import Table

from .schemas import AuditReport, CoverageFinding

REPORT_MD = "eval_doctor_report.md"
FINDINGS_JSON = "eval_doctor_findings.json"

_STATUS_ICON = {
    "covered": "[green]v[/green]",
    "weak": "[yellow]~[/yellow]",
    "missing": "[red]x[/red]",
}
_SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}
_STACK_PREFIXES = (
    "framework:",
    "sdk:",
    "vector_db:",
    "observability:",
    "eval_framework:",
)


def _detected_stack(signals: list[str]) -> list[str]:
    """Prefixed signals worth showing as the repo's stack (e.g. framework:langgraph)."""
    return sorted(s for s in signals if s.startswith(_STACK_PREFIXES))


def _sorted(findings: list[CoverageFinding]) -> list[CoverageFinding]:
    return sorted(
        findings,
        key=lambda f: (_SEVERITY_ORDER[f.severity], f.category, f.dimension_name),
    )


def print_console_report(report: AuditReport, console: Console | None = None) -> None:
    console = console or Console()
    p = report.profile

    console.print("\n[bold]Eval Doctor Report[/bold]")
    console.print(f"[dim]{report.repo_path}[/dim]\n")

    console.print("[bold underline]Repository summary[/bold underline]")
    system = " + ".join(p.system_type) if p.system_type else "no AI system detected"
    console.print(f"Detected system type: [bold]{system}[/bold]")
    stack = _detected_stack(report.signals)
    if stack:
        console.print(f"Detected stack: {', '.join(s.split(':', 1)[1] for s in stack)}")
    console.print(
        f"Analysis source: {p.source} "
        f"({len(report.signals)} signals across {report.files_scanned} files)"
    )
    if p.rationale:
        console.print(f"[dim]{p.rationale}[/dim]")
    elevated = sum(f.risk_elevated for f in report.findings)
    if elevated:
        console.print(f"Risk interview applied: {elevated} dimensions elevated.")
    console.print()

    if p.capabilities:
        console.print("[bold underline]Detected capabilities[/bold underline]")
        for cap in p.capabilities:
            console.print(f"  [green]v[/green] {cap}")
        if p.tools:
            console.print(f"  tools: {', '.join(p.tools)}")
        console.print()

    if p.eval_files_detected:
        console.print("[bold underline]Detected eval files[/bold underline]")
        for f in p.eval_files_detected:
            console.print(f"  {f}")
    else:
        console.print("[yellow]No eval files detected.[/yellow]")
    console.print()

    if report.probe_results:
        console.print("[bold underline]Dynamic probe[/bold underline]")
        for result in report.probe_results:
            scores = ""
            if result.baseline_score is not None and result.wrong_score is not None:
                scores = f" ({result.baseline_score:g} -> {result.wrong_score:g})"
            console.print(f"  {result.outcome}{scores}: {result.detail}")
        console.print()

    covered = _sorted(report.covered)
    weak = _sorted(report.weak)
    missing = _sorted(report.missing)

    if covered:
        console.print("[bold underline]Covered[/bold underline]")
        for f in covered:
            console.print(f"  {_STATUS_ICON[f.status]} {f.dimension_name}")
        console.print()

    if weak or missing:
        console.print("[bold underline]Missing or weak eval coverage[/bold underline]")
        table = Table(show_header=True, header_style="bold", box=None, pad_edge=False)
        table.add_column("")
        table.add_column("Dimension")
        table.add_column("Severity")
        table.add_column("Category")
        for f in weak + missing:
            severity = f"{f.severity} ^" if f.risk_elevated else f.severity
            table.add_row(
                _STATUS_ICON[f.status], f.dimension_name, severity, f.category
            )
        console.print(table)
        if any(f.risk_elevated for f in weak + missing):
            console.print(
                "[dim]^ severity elevated by your risk interview answers[/dim]"
            )
        console.print()

    color = {"high": "green", "medium": "yellow", "low": "red", "none": "red"}[
        report.overall_coverage
    ]
    console.print(
        f"Overall eval coverage: [bold {color}]{report.overall_coverage}[/bold {color}]"
    )
    console.print(f"Recommended next step: {report.recommended_next_step}\n")


def render_markdown(report: AuditReport) -> str:
    p = report.profile
    lines = [
        "# Eval Doctor Report",
        "",
        f"Repository: `{report.repo_path}`",
        "",
        "## Repository summary",
        "",
        f"- Detected system type: **{' + '.join(p.system_type) or 'no AI system detected'}**",
        f"- Detected stack: {', '.join(s.split(':', 1)[1] for s in _detected_stack(report.signals)) or 'none'}",
        f"- Analysis source: {p.source} ({len(report.signals)} signals across {report.files_scanned} files)",
        *([f"- Analysis notes: {p.rationale}"] if p.rationale else []),
        *(
            [
                f"- Risk interview: {sum(f.risk_elevated for f in report.findings)} dimensions elevated"
            ]
            if any(f.risk_elevated for f in report.findings)
            else []
        ),
        f"- Eval files detected: {', '.join(f'`{f}`' for f in p.eval_files_detected) or 'none'}",
        "",
        "## Detected capabilities",
        "",
    ]
    lines += [f"- {cap}" for cap in p.capabilities] or ["- none detected"]
    if p.tools:
        lines += ["", f"Tools: {', '.join(p.tools)}"]

    if report.probe_results:
        lines += ["", "## Dynamic probe", ""]
        for result in report.probe_results:
            scores = ""
            if result.baseline_score is not None and result.wrong_score is not None:
                scores = f" ({result.baseline_score:g} -> {result.wrong_score:g})"
            lines.append(f"- **{result.outcome}**{scores}: {result.detail}")

    for title, findings in (
        ("Covered", _sorted(report.covered)),
        ("Weak coverage", _sorted(report.weak)),
        ("Missing coverage", _sorted(report.missing)),
    ):
        if not findings:
            continue
        lines += ["", f"## {title}", ""]
        for f in findings:
            severity = (
                f"{f.severity}, elevated by risk interview"
                if f.risk_elevated
                else f.severity
            )
            lines.append(f"### {f.dimension_name} ({severity}, {f.category})")
            lines.append("")
            if f.evidence:
                lines.append(f"Evidence: {'; '.join(f.evidence)}")
                lines.append("")
            if f.rationale:
                lines.append(f"LLM judgment: {f.rationale}")
                lines.append("")
            if f.status != "covered":
                lines.append(f"Recommendation: {f.recommendation}")
                lines.append("")
                if f.related_code:
                    lines.append("Relevant code in this repo:")
                    lines += [f"- `{loc}`" for loc in f.related_code]
                    lines.append("")

    lines += [
        "## Verdict",
        "",
        f"- Overall eval coverage: **{report.overall_coverage}**",
        f"- Recommended next step: {report.recommended_next_step}",
        "",
    ]
    return "\n".join(lines)


def write_reports(
    report: AuditReport, output_dir: str | Path, force: bool = False
) -> list[Path]:
    """Write markdown + JSON reports. Raises FileExistsError unless force."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    md_path = out / REPORT_MD
    json_path = out / FINDINGS_JSON

    if not force:
        existing = [p for p in (md_path, json_path) if p.exists()]
        if existing:
            raise FileExistsError(
                f"Refusing to overwrite {', '.join(str(p) for p in existing)} (use --force)."
            )

    md_path.write_text(render_markdown(report), encoding="utf-8")
    json_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    return [md_path, json_path]
