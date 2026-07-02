from pathlib import Path

from eval_doctor.scanner import scan_repo

FIXTURE = Path(__file__).parent / "fixtures" / "sample_rag_agent"


def test_detects_retrieval_signals():
    result = scan_repo(FIXTURE)
    assert "vector_db:chroma" in result.signals
    assert "embedding" in result.signals
    assert "chunking" in result.signals
    assert "retrieval" in result.signals


def test_detects_tool_and_sql_signals():
    result = scan_repo(FIXTURE)
    assert "tool_calling" in result.signals
    assert "sql" in result.signals
    assert "framework:langchain" in result.signals
    assert "prompt_template" in result.signals


def test_detects_eval_files_with_contents():
    result = scan_repo(FIXTURE)
    assert result.eval_files == ["evals/test_faithfulness.py"]
    content = result.eval_file_contents["evals/test_faithfulness.py"]
    assert "faithfulness" in content.lower()


def test_evidence_is_bounded_and_has_paths():
    result = scan_repo(FIXTURE)
    assert result.files_scanned >= 4
    for ev in result.evidence:
        assert ev.path
        assert ev.signal in result.signals
    per_signal = {}
    for ev in result.evidence:
        per_signal[ev.signal] = per_signal.get(ev.signal, 0) + 1
    assert all(count <= 5 for count in per_signal.values())


def test_detects_dependencies_in_requirements_txt():
    result = scan_repo(FIXTURE)
    assert "observability:langsmith" in result.signals
    req_evidence = [e for e in result.evidence if e.path == "requirements.txt"]
    signals = {e.signal for e in req_evidence}
    assert "framework:langchain" in signals
    assert "vector_db:chroma" in signals


def test_output_artifacts_are_not_eval_files():
    from eval_doctor.scanner import _is_eval_file

    assert not _is_eval_file("output/rag_eval.json", '{"answer": "use good formatting"}')
    assert not _is_eval_file("results/eval_run_2.json", "{}")
    assert _is_eval_file("evals/test_faithfulness.py", "")


def test_missing_repo_raises():
    import pytest

    with pytest.raises(FileNotFoundError):
        scan_repo(FIXTURE / "does_not_exist")
