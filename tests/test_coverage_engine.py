from pathlib import Path

from eval_doctor.capability_extractor import extract_static
from eval_doctor.coverage_engine import analyze_coverage
from eval_doctor.scanner import scan_repo
from eval_doctor.schemas import CapabilityProfile, ScanResult

FIXTURE = Path(__file__).parent / "fixtures" / "sample_rag_agent"


def _fixture_report():
    scan = scan_repo(FIXTURE)
    return analyze_coverage(scan, extract_static(scan))


def test_expected_dimensions_match_capabilities():
    report = _fixture_report()
    ids = {f.dimension_id for f in report.findings}
    # RAG + tool-calling + SQL + general dims apply; memory dims do not.
    assert "faithfulness" in ids
    assert "tool_timeout" in ids
    assert "sql_dangerous_queries" in ids
    assert "prompt_injection" in ids
    assert "memory_contamination" not in ids


def test_faithfulness_covered_and_gaps_missing():
    report = _fixture_report()
    by_id = {f.dimension_id: f for f in report.findings}
    assert by_id["faithfulness"].status == "covered"
    assert by_id["faithfulness"].evidence  # points at the eval file
    assert by_id["tool_timeout"].status == "missing"
    assert by_id["prompt_injection"].status == "missing"


def test_overall_rating_and_next_step():
    report = _fixture_report()
    # One covered dimension out of dozens -> low.
    assert report.overall_coverage == "low"
    assert report.recommended_next_step


def test_tracing_gives_weak_credit_for_latency_and_cost():
    report = _fixture_report()  # fixture requirements.txt includes langsmith
    by_id = {f.dimension_id: f for f in report.findings}
    for dim_id in ("latency_regression", "cost_regression"):
        assert by_id[dim_id].status == "weak"
        assert "tracing detected" in by_id[dim_id].evidence[0]


def test_no_tracing_keeps_latency_missing():
    scan = ScanResult(repo_path="/tmp/x", signals=["retrieval"])
    profile = CapabilityProfile(retrieval=True, capabilities=["retrieval"])
    report = analyze_coverage(scan, profile)
    by_id = {f.dimension_id: f for f in report.findings}
    assert by_id["latency_regression"].status == "missing"


def _rag_report(eval_file_contents):
    scan = ScanResult(
        repo_path="/tmp/x",
        signals=["retrieval"],
        eval_files=list(eval_file_contents),
        eval_file_contents=eval_file_contents,
    )
    profile = CapabilityProfile(retrieval=True, capabilities=["retrieval"])
    return analyze_coverage(scan, profile)


def test_underscored_metric_names_match():
    # ragas-style context_recall must match the "context recall" keyword.
    report = _rag_report({"evals/run.py": "scores = evaluate(metrics=[context_recall])\n" * 3})
    by_id = {f.dimension_id: f for f in report.findings}
    assert by_id["retrieval_recall"].status == "covered"


def test_single_repeated_metric_counts_as_covered():
    report = _rag_report({"evals/run.py": "faithfulness faithfulness faithfulness"})
    by_id = {f.dimension_id: f for f in report.findings}
    assert by_id["faithfulness"].status == "covered"


def test_single_stray_mention_is_weak():
    report = _rag_report({"evals/run.py": "# TODO: measure faithfulness someday"})
    by_id = {f.dimension_id: f for f in report.findings}
    assert by_id["faithfulness"].status == "weak"


def test_one_keyword_in_multiple_files_counts_as_covered():
    report = _rag_report(
        {"evals/a.py": "assert faithfulness > 0.8", "evals/b.py": "faithfulness scores"}
    )
    by_id = {f.dimension_id: f for f in report.findings}
    assert by_id["faithfulness"].status == "covered"


def test_no_eval_files_gives_none_coverage():
    scan = ScanResult(repo_path="/tmp/x", signals=["retrieval"])
    profile = CapabilityProfile(retrieval=True, capabilities=["retrieval"])
    report = analyze_coverage(scan, profile)
    assert report.overall_coverage == "none"
    assert all(f.status == "missing" for f in report.findings)
