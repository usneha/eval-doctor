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


def test_faithfulness_named_by_evals_and_gaps_missing():
    report = _fixture_report()
    by_id = {f.dimension_id: f for f in report.findings}
    # The fixture's eval names faithfulness three ways but only asserts the
    # golden case is non-empty, so it is credited - not fully.
    assert by_id["faithfulness"].status == "weak"
    assert by_id["faithfulness"].evidence  # points at the eval file
    assert by_id["tool_timeout"].status == "missing"
    assert by_id["prompt_injection"].status == "missing"


def test_evals_that_cannot_fail_lose_full_credit():
    report = _fixture_report()
    by_id = {f.dimension_id: f for f in report.findings}
    reason = by_id["faithfulness"].evidence[-1]
    assert "no assertion can fail" in reason
    assert "evals/test_faithfulness.py" in reason


def test_real_assertion_keeps_full_credit():
    report = _rag_report(
        {
            "evals/run.py": "faithfulness faithfulness\n"
            "assert faithfulness_score(answer, context) >= 0.8\n"
        }
    )
    by_id = {f.dimension_id: f for f in report.findings}
    assert by_id["faithfulness"].status == "covered"
    assert not any("no assertion" in e for e in by_id["faithfulness"].evidence)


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


def test_tracing_credit_without_evals_rates_low_not_none():
    # "Overall: none" beside weak tracing-credit rows read as inconsistent.
    scan = ScanResult(
        repo_path="/tmp/x", signals=["retrieval", "observability:langfuse"]
    )
    profile = CapabilityProfile(retrieval=True, capabilities=["retrieval"])
    report = analyze_coverage(scan, profile)
    assert not report.profile.eval_files_detected
    by_id = {f.dimension_id: f for f in report.findings}
    assert by_id["latency_regression"].status == "weak"
    assert report.overall_coverage == "low"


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
    profile = CapabilityProfile(
        retrieval=True,
        capabilities=["retrieval"],
        eval_files_detected=list(eval_file_contents),
    )
    return analyze_coverage(scan, profile)


def test_underscored_metric_names_match():
    # ragas-style context_recall must match the "context recall" keyword.
    report = _rag_report(
        {
            "evals/run.py": "scores = evaluate(metrics=[context_recall])\n" * 3
            + "assert scores['context_recall'] >= 0.8\n"
        }
    )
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


def test_web_grounding_gets_grounding_dims_without_chunking_dims():
    scan = ScanResult(repo_path="/tmp/x", signals=["web_search", "tool_calling"])
    profile = CapabilityProfile(
        capabilities=["tool_calling", "web_grounding"],
        system_type=["tool_calling_agent"],
    )
    report = analyze_coverage(scan, profile)
    ids = {f.dimension_id for f in report.findings}
    # Grounding risks apply to web-search systems...
    assert {
        "faithfulness",
        "empty_retrieval",
        "citation_correctness",
        "stale_documents",
    } <= ids
    # ...but corpus/index mechanics do not.
    assert "chunk_relevance" not in ids
    assert "retrieval_recall" not in ids
    assert "retrieval_precision" not in ids
    assert "reranking_quality" not in ids


def test_non_ai_repo_yields_no_findings():
    # Without the guard, "any" dimensions would tell a plain arithmetic
    # library to add prompt-injection evals.
    scan = ScanResult(repo_path="/tmp/mathlib", files_scanned=12)
    report = analyze_coverage(scan, CapabilityProfile())
    assert report.findings == []
    assert report.overall_coverage == "none"
    assert "nothing to audit" in report.recommended_next_step


def test_gaps_reference_the_repos_own_code():
    report = _fixture_report()
    by_id = {f.dimension_id: f for f in report.findings}
    # The tool-timeout gap should point at the fixture's actual tool code.
    assert any("app/agent.py" in loc for loc in by_id["tool_timeout"].related_code)
    assert len(by_id["tool_timeout"].related_code) <= 3
    # Covered dimensions carry eval evidence instead.
    assert by_id["faithfulness"].related_code == []


def test_apply_coverage_judgments_overrides_status():
    from eval_doctor.coverage_engine import apply_coverage_judgments
    from eval_doctor.schemas import CoverageJudgment

    report = _rag_report({"evals/run.py": "# TODO: measure faithfulness someday"})
    by_id = {f.dimension_id: f for f in report.findings}
    assert by_id["faithfulness"].status == "weak"  # keyword match on a comment

    apply_coverage_judgments(
        report,
        [
            CoverageJudgment(
                dimension_id="faithfulness",
                status="missing",
                rationale="Only a TODO comment in evals/run.py; nothing is computed.",
            ),
            CoverageJudgment(dimension_id="not_a_real_dimension", status="covered"),
        ],
    )
    finding = by_id["faithfulness"]
    assert finding.status == "missing"
    assert finding.judged_by == "llm"
    assert "TODO" in finding.rationale
    # Unknown dimension ids are dropped, not added.
    assert "not_a_real_dimension" not in {f.dimension_id for f in report.findings}


def test_judgments_cannot_revoke_tracing_credit():
    from eval_doctor.coverage_engine import apply_coverage_judgments
    from eval_doctor.schemas import CoverageJudgment

    scan = ScanResult(
        repo_path="/tmp/x",
        signals=["retrieval", "observability:langsmith"],
        eval_files=["evals/run.py"],
        eval_file_contents={"evals/run.py": "faithfulness faithfulness faithfulness"},
    )
    profile = CapabilityProfile(
        retrieval=True, capabilities=["retrieval"], eval_files_detected=["evals/run.py"]
    )
    report = analyze_coverage(scan, profile)
    by_id = {f.dimension_id: f for f in report.findings}
    assert by_id["latency_regression"].status == "weak"  # tracing credit

    # The judge only sees eval files, so its "missing" cannot undo the credit.
    apply_coverage_judgments(
        report,
        [
            CoverageJudgment(
                dimension_id="latency_regression",
                status="missing",
                rationale="no tests",
            )
        ],
    )
    assert by_id["latency_regression"].status == "weak"
    assert "tracing detected" in by_id["latency_regression"].evidence[0]


def test_profile_rationale_appears_in_markdown():
    from eval_doctor.report_generator import render_markdown

    report = _rag_report({"evals/run.py": "faithfulness faithfulness faithfulness"})
    report.profile.rationale = "A RAG pipeline over product docs."
    md = render_markdown(report)
    assert "Analysis notes: A RAG pipeline over product docs." in md


def test_apply_coverage_judgments_recomputes_overall():
    from eval_doctor.coverage_engine import apply_coverage_judgments
    from eval_doctor.schemas import CoverageJudgment

    report = _rag_report({"evals/run.py": "runs the golden set"})
    assert report.overall_coverage != "high"
    judgments = [
        CoverageJudgment(
            dimension_id=f.dimension_id, status="covered", rationale="tested"
        )
        for f in report.findings
    ]
    apply_coverage_judgments(report, judgments)
    assert report.overall_coverage == "high"
    assert "Coverage looks strong" in report.recommended_next_step
