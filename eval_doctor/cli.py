"""Eval Doctor CLI."""

from __future__ import annotations

from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from . import __version__
from .capability_extractor import capability_tags, evidence_for_tags, extract_static
from .coverage_engine import analyze_coverage, apply_coverage_judgments
from .dynamic_probe import run_probe
from .interview import RISK_JSON, build_risk_profile, questions_for
from .llm import enrich_profile, get_default_provider
from .report_generator import print_console_report, write_reports
from .scanner import scan_repo
from .schemas import RiskProfile
from .taxonomy import TAXONOMY

app = typer.Typer(
    name="eval-doctor",
    help="Know what you are not testing before you ship - an eval coverage auditor for RAG and agent systems.",
    no_args_is_help=True,
)
console = Console()


@app.command()
def audit(
    repo: Path = typer.Option(Path("."), "--repo", help="Path to the repo to audit."),
    evals: Path | None = typer.Option(
        None, "--evals", help="Extra path to eval files outside the repo."
    ),
    output_dir: Path = typer.Option(
        Path("."), "--output-dir", help="Where to write report files."
    ),
    llm: bool | None = typer.Option(
        None,
        "--llm/--no-llm",
        help="Force LLM enrichment on/off. Default: use it when an API key is available.",
    ),
    risk: Path | None = typer.Option(
        None,
        "--risk",
        help=f"Risk profile from `eval-doctor interview`. Default: {RISK_JSON} in --output-dir, if present.",
    ),
    force: bool = typer.Option(
        False, "--force", help="Overwrite existing report files."
    ),
    probe: Path | None = typer.Option(
        None,
        "--probe",
        help="Opt in to a dynamic score probe adapter; executes local code.",
    ),
):
    """Scan a repo and produce an eval coverage report."""
    try:
        scan = scan_repo(repo, evals_path=evals)
    except FileNotFoundError as exc:
        console.print(f"[red]error:[/red] {exc}")
        raise typer.Exit(code=1) from None

    risk_path = risk if risk is not None else output_dir / RISK_JSON
    risk_profile = None
    if risk_path.exists():
        try:
            risk_profile = RiskProfile.model_validate_json(
                risk_path.read_text(encoding="utf-8")
            )
        except ValueError as exc:
            console.print(f"[red]error:[/red] invalid risk profile {risk_path}: {exc}")
            raise typer.Exit(code=1) from None
    elif risk is not None:
        console.print(f"[red]error:[/red] risk profile not found: {risk}")
        raise typer.Exit(code=1)

    profile = extract_static(scan)

    provider = None
    if llm is not False:
        # The claude CLI (subscription, no keys) is opt-in via --llm only.
        provider = get_default_provider(include_claude_cli=llm is True)
        if llm is True and provider is None:
            console.print(
                "[red]error:[/red] --llm requested but no provider is available. "
                "Set ANTHROPIC_API_KEY or OPENAI_API_KEY (and install "
                "eval-doctor\\[anthropic] or eval-doctor\\[openai]), or install "
                "Claude Code so the `claude` CLI can be used."
            )
            raise typer.Exit(code=1)
    if provider is not None:
        try:
            with console.status(f"Enriching capability profile via {provider.name}..."):
                profile = enrich_profile(provider, scan.evidence, profile)
        except Exception as exc:  # degrade, don't crash the audit
            console.print(
                f"[yellow]warning:[/yellow] LLM enrichment failed ({exc}); using static analysis only."
            )
    elif llm is None:
        console.print(
            "[dim]Static analysis only - set ANTHROPIC_API_KEY or OPENAI_API_KEY "
            "(and pip install 'eval-doctor\\[anthropic]' or 'eval-doctor\\[openai]'), "
            "or pass --llm to use an installed Claude Code (`claude` CLI), for "
            "deeper capability detection and eval-quality judgment.[/dim]"
        )

    report = analyze_coverage(scan, profile, risk=risk_profile)

    if not report.findings and not profile.system_type:
        console.print(
            f"No AI system detected in {scan.repo_path} "
            f"({scan.files_scanned} files scanned) - nothing to audit."
        )
        raise typer.Exit()

    if provider is not None and scan.eval_files:
        try:
            with console.status(f"Judging eval coverage via {provider.name}..."):
                judgments = provider.judge_coverage(
                    scan.eval_file_contents, report.findings
                )
            apply_coverage_judgments(report, judgments)
        except Exception as exc:  # degrade, don't crash the audit
            console.print(
                f"[yellow]warning:[/yellow] LLM coverage judgment failed ({exc}); "
                "keeping keyword-based coverage."
            )

    if probe is not None:
        report.probe_results.append(run_probe(probe, repo))

    print_console_report(report, console)

    try:
        paths = write_reports(report, output_dir, force=force)
    except FileExistsError as exc:
        console.print(f"[red]error:[/red] {exc}")
        raise typer.Exit(code=1) from None
    console.print(f"Wrote {', '.join(str(p) for p in paths)}")


@app.command()
def interview(
    repo: Path = typer.Option(
        Path("."), "--repo", help="Path to the repo the interview is about."
    ),
    output_dir: Path = typer.Option(
        Path("."), "--output-dir", help=f"Where to write {RISK_JSON}."
    ),
    force: bool = typer.Option(
        False, "--force", help="Overwrite an existing risk profile."
    ),
):
    """Short risk interview based on what the scanner found; feeds `audit`."""
    try:
        scan = scan_repo(repo)
    except FileNotFoundError as exc:
        console.print(f"[red]error:[/red] {exc}")
        raise typer.Exit(code=1) from None

    profile = extract_static(scan)
    tags = capability_tags(profile)
    if not profile.system_type and not tags:
        console.print(
            f"No AI system detected in {scan.repo_path} "
            f"({scan.files_scanned} files scanned) - nothing to interview."
        )
        raise typer.Exit()

    risk_path = Path(output_dir) / RISK_JSON
    if risk_path.exists() and not force:
        console.print(
            f"[red]error:[/red] Refusing to overwrite {risk_path} (use --force)."
        )
        raise typer.Exit(code=1)

    questions = questions_for(tags)
    console.print("\n[bold]Eval Doctor Risk Interview[/bold]")
    console.print(f"[dim]{scan.repo_path}[/dim]")
    console.print(
        f"Detected system type: [bold]{' + '.join(profile.system_type)}[/bold]\n"
    )

    answered = []
    for number, question in enumerate(questions, 1):
        anchors = evidence_for_tags(scan.evidence, question.applies_when)
        location = f" [dim]({anchors[0].path})[/dim]" if anchors else ""
        console.print(
            f"[bold]\\[{number}/{len(questions)}][/bold] {question.context}{location}"
        )
        console.print(question.prompt)
        for n, option in enumerate(question.options, 1):
            console.print(f"  {n}. {option.label}")
        while True:
            choice = typer.prompt("Answer", type=int)
            if 1 <= choice <= len(question.options):
                break
            console.print(f"Enter a number between 1 and {len(question.options)}.")
        answered.append((question, choice - 1))
        console.print()

    risk = build_risk_profile(scan.repo_path, answered)
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    risk_path.write_text(risk.model_dump_json(indent=2), encoding="utf-8")

    names = {d.id: d.name for d in TAXONOMY}
    if risk.elevated_dimensions:
        elevated = ", ".join(names.get(d, d) for d in risk.elevated_dimensions)
        console.print(f"Elevated severity for: [bold]{elevated}[/bold]")
    else:
        console.print("No dimensions elevated - default severities stand.")
    console.print(
        f"Wrote {risk_path}. Run [bold]eval-doctor audit --repo {repo}[/bold] "
        "to see the re-prioritized report."
    )


@app.command("show-taxonomy")
def show_taxonomy():
    """Print the built-in eval coverage taxonomy."""
    table = Table(
        title=f"Eval Doctor taxonomy ({len(TAXONOMY)} dimensions)", show_lines=False
    )
    table.add_column("Category", style="bold")
    table.add_column("Dimension")
    table.add_column("Applies when")
    table.add_column("Severity")
    table.add_column("Description", max_width=60)
    for dim in TAXONOMY:
        table.add_row(
            dim.category,
            dim.name,
            ", ".join(dim.applies_when),
            dim.severity_default,
            dim.description,
        )
    console.print(table)


def _print_version(value: bool):
    if value:
        console.print(f"eval-doctor {__version__}")
        raise typer.Exit()


@app.callback()
def _main(
    version: bool = typer.Option(
        False,
        "--version",
        help="Show version and exit.",
        callback=_print_version,
        is_eager=True,
    ),
):
    pass
