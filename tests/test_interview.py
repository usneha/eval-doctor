import json
from pathlib import Path

from typer.testing import CliRunner

from eval_doctor.cli import app
from eval_doctor.coverage_engine import analyze_coverage
from eval_doctor.interview import QUESTION_BANK, build_risk_profile, questions_for
from eval_doctor.schemas import CapabilityProfile, RiskProfile, ScanResult

FIXTURE = Path(__file__).parent / "fixtures" / "sample_rag_agent"
runner = CliRunner()


def test_questions_match_capabilities():
    ids = {q.id for q in questions_for({"retrieval", "tool_calling"})}
    assert {"retrieval_risk", "tool_calling_risk", "deployment_context"} <= ids
    assert "memory_risk" not in ids
    assert "sql_risk" not in ids


def test_question_bank_references_real_dimensions():
    from eval_doctor.taxonomy import TAXONOMY

    known = {d.id for d in TAXONOMY}
    for question in QUESTION_BANK:
        for option in question.options:
            assert set(option.dimension_ids) <= known, (question.id, option.label)


def test_build_risk_profile_collects_and_dedupes_dimensions():
    retrieval_q = next(q for q in QUESTION_BANK if q.id == "retrieval_risk")
    web_q = next(q for q in QUESTION_BANK if q.id == "web_grounding_risk")
    # Both first options elevate faithfulness - it must appear once.
    risk = build_risk_profile("/tmp/x", [(retrieval_q, 0), (web_q, 0)])
    assert risk.elevated_dimensions == ["faithfulness"]
    assert len(risk.answers) == 2
    assert risk.answers[0].choice == "Returning a hallucinated answer"


def test_risk_profile_elevates_severity_in_coverage():
    scan = ScanResult(repo_path="/tmp/x", signals=["retrieval", "tool_calling"])
    profile = CapabilityProfile(
        retrieval=True,
        capabilities=["retrieval", "tool_calling"],
        system_type=["rag", "tool_calling_agent"],
    )
    risk = RiskProfile(
        repo_path="/tmp/x",
        elevated_dimensions=["tool_timeout", "faithfulness", "stale_documents"],
    )
    report = analyze_coverage(scan, profile, risk=risk)
    by_id = {f.dimension_id: f for f in report.findings}
    assert by_id["tool_timeout"].severity == "critical"  # high -> critical
    assert by_id["tool_timeout"].risk_elevated
    assert by_id["stale_documents"].severity == "high"  # medium -> high
    assert by_id["faithfulness"].severity == "critical"  # critical stays critical
    assert by_id["tool_selection"].severity == "high"  # untouched
    assert not by_id["tool_selection"].risk_elevated


def test_interview_cli_writes_risk_profile(tmp_path):
    # Fixture is rag + tool_calling + sql: retrieval, tool, sql, deployment = 4 questions.
    result = runner.invoke(
        app,
        ["interview", "--repo", str(FIXTURE), "--output-dir", str(tmp_path)],
        input="1\n3\n1\n1\n",
    )
    assert result.exit_code == 0, result.output
    risk = json.loads((tmp_path / "eval_doctor_risk.json").read_text())
    assert len(risk["answers"]) == 4
    elevated = set(risk["elevated_dimensions"])
    # Q1 answer 1 -> faithfulness; Q2 answer 3 -> timeout + error handling;
    # Q3 answer 1 -> dangerous queries; Q4 answer 1 -> injection/safety/privacy.
    assert {
        "faithfulness",
        "tool_timeout",
        "sql_dangerous_queries",
        "prompt_injection",
    } <= elevated


def test_interview_refuses_overwrite_without_force(tmp_path):
    (tmp_path / "eval_doctor_risk.json").write_text("{}")
    result = runner.invoke(
        app, ["interview", "--repo", str(FIXTURE), "--output-dir", str(tmp_path)]
    )
    assert result.exit_code == 1
    assert "Refusing to overwrite" in result.output


def test_interview_non_ai_repo_short_circuits(tmp_path):
    (tmp_path / "calc.py").write_text("def add(a, b):\n    return a + b\n")
    result = runner.invoke(app, ["interview", "--repo", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert "nothing to interview" in " ".join(result.output.split())


def test_audit_picks_up_risk_profile(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    risk = RiskProfile(repo_path=str(FIXTURE), elevated_dimensions=["tool_timeout"])
    (tmp_path / "eval_doctor_risk.json").write_text(risk.model_dump_json())

    result = runner.invoke(
        app, ["audit", "--repo", str(FIXTURE), "--output-dir", str(tmp_path)]
    )
    assert result.exit_code == 0, result.output
    assert "Risk interview applied: 1 dimensions elevated." in result.output
    findings = json.loads((tmp_path / "eval_doctor_findings.json").read_text())
    finding = next(
        f for f in findings["findings"] if f["dimension_id"] == "tool_timeout"
    )
    assert finding["severity"] == "critical"
    assert finding["risk_elevated"]


def test_audit_explicit_missing_risk_path_errors(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    result = runner.invoke(
        app,
        [
            "audit",
            "--repo",
            str(FIXTURE),
            "--output-dir",
            str(tmp_path),
            "--risk",
            str(tmp_path / "nope.json"),
        ],
    )
    assert result.exit_code == 1
    assert "risk profile not found" in result.output
