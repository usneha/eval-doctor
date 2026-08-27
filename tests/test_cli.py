import json
from pathlib import Path

from typer.testing import CliRunner

from eval_doctor.cli import app

FIXTURE = Path(__file__).parent / "fixtures" / "sample_rag_agent"
runner = CliRunner()


def test_audit_static_only(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    result = runner.invoke(
        app, ["audit", "--repo", str(FIXTURE), "--output-dir", str(tmp_path)]
    )
    assert result.exit_code == 0, result.output
    assert "Eval Doctor Report" in result.output
    assert "rag" in result.output

    findings = json.loads((tmp_path / "eval_doctor_findings.json").read_text())
    assert findings["profile"]["source"] == "static"
    assert findings["overall_coverage"] == "low"
    report_md = (tmp_path / "eval_doctor_report.md").read_text()
    assert "# Eval Doctor Report" in report_md
    assert "Missing coverage" in report_md


def test_audit_refuses_overwrite_without_force(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    args = ["audit", "--repo", str(FIXTURE), "--output-dir", str(tmp_path)]
    assert runner.invoke(app, args).exit_code == 0
    second = runner.invoke(app, args)
    assert second.exit_code == 1
    assert "Refusing to overwrite" in second.output
    assert runner.invoke(app, args + ["--force"]).exit_code == 0


def test_audit_llm_flag_without_key_errors(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    # --llm may fall back to an installed claude CLI - hide it for this test.
    monkeypatch.setattr("eval_doctor.llm.shutil.which", lambda _name: None)
    result = runner.invoke(
        app, ["audit", "--repo", str(FIXTURE), "--output-dir", str(tmp_path), "--llm"]
    )
    assert result.exit_code == 1
    assert "no provider is available" in result.output


def test_audit_non_ai_repo_short_circuits(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    (tmp_path / "calc.py").write_text("def add(a, b):\n    return a + b\n")
    out = tmp_path / "out"
    result = runner.invoke(
        app, ["audit", "--repo", str(tmp_path), "--output-dir", str(out)]
    )
    assert result.exit_code == 0, result.output
    assert "nothing to audit" in result.output
    assert not (out / "eval_doctor_findings.json").exists()


def test_audit_missing_repo_errors(tmp_path):
    result = runner.invoke(app, ["audit", "--repo", str(tmp_path / "nope")])
    assert result.exit_code == 1


def test_audit_probe_records_dynamic_outcome(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    probe = tmp_path / "probe.py"
    probe.write_text(
        "EXPECTED_OUTPUT = 'grounded answer'\n"
        "def score(candidate_output):\n"
        "    return 1 if candidate_output == EXPECTED_OUTPUT else 0\n",
        encoding="utf-8",
    )
    output = tmp_path / "out"
    result = runner.invoke(
        app,
        [
            "audit",
            "--repo",
            str(FIXTURE),
            "--output-dir",
            str(output),
            "--probe",
            str(probe),
        ],
    )
    assert result.exit_code == 0, result.output
    assert "score_dropped" in result.output
    findings = json.loads((output / "eval_doctor_findings.json").read_text())
    assert findings["probe_results"][0]["outcome"] == "score_dropped"


def test_version_flag():
    from eval_doctor import __version__

    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert f"eval-doctor {__version__}" in result.output


def test_show_taxonomy():
    result = runner.invoke(app, ["show-taxonomy"])
    assert result.exit_code == 0
    # Single words only - rich wraps multi-word cells at narrow terminal widths.
    assert "injection" in result.output
    assert "Faithfulness" in result.output
