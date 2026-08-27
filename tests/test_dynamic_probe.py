from pathlib import Path

from eval_doctor.dynamic_probe import run_probe


def _write(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "probe.py"
    path.write_text(body, encoding="utf-8")
    return path


def test_probe_distinguishes_a_score_drop(tmp_path):
    probe = _write(
        tmp_path,
        "EXPECTED_OUTPUT = 'grounded answer'\n"
        "def score(candidate_output):\n"
        "    return 0.9 if candidate_output == EXPECTED_OUTPUT else 0.1\n",
    )
    result = run_probe(probe, tmp_path)
    assert result.outcome == "score_dropped"
    assert result.baseline_score == 0.9
    assert result.wrong_score == 0.1


def test_probe_distinguishes_a_score_that_holds(tmp_path):
    probe = _write(
        tmp_path,
        "EXPECTED_OUTPUT = 'grounded answer'\n"
        "def score(candidate_output):\n"
        "    return 1.0\n",
    )
    result = run_probe(probe, tmp_path)
    assert result.outcome == "score_held"
    assert result.baseline_score == result.wrong_score == 1.0


def test_probe_does_not_guess_past_an_import_failure(tmp_path):
    probe = _write(tmp_path, "import dependency_that_is_not_installed\n")
    result = run_probe(probe, tmp_path)
    assert result.outcome == "could_not_run"
    assert result.baseline_score is None
    assert "ModuleNotFoundError" in result.detail


def test_probe_rejects_non_numeric_scores(tmp_path):
    probe = _write(
        tmp_path,
        "EXPECTED_OUTPUT = 'grounded answer'\n"
        "def score(candidate_output):\n"
        "    return 'high'\n",
    )
    result = run_probe(probe, tmp_path)
    assert result.outcome == "could_not_run"
    assert "must return a number" in result.detail
