"""Run an opt-in eval scorer against expected and deliberately wrong output."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from .schemas import ProbeResult

_WRONG_OUTPUT = "This answer is deliberately wrong and unsupported."
_RESULT_PREFIX = "EVAL_DOCTOR_PROBE_RESULT="
_RUNNER = r"""
import importlib.util
import json
import math
import sys

path, mode = sys.argv[1], sys.argv[2]
spec = importlib.util.spec_from_file_location("eval_doctor_user_probe", path)
if spec is None or spec.loader is None:
    raise RuntimeError(f"cannot import probe: {path}")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
if not hasattr(module, "EXPECTED_OUTPUT"):
    raise RuntimeError("probe must define EXPECTED_OUTPUT")
score = getattr(module, "score", None)
if not callable(score):
    raise RuntimeError("probe must define score(candidate_output)")
candidate = module.EXPECTED_OUTPUT if mode == "expected" else sys.argv[3]
value = score(candidate)
if isinstance(value, bool) or not isinstance(value, (int, float)):
    raise RuntimeError("score(candidate_output) must return a number")
if not math.isfinite(value):
    raise RuntimeError("score(candidate_output) must return a finite number")
print("EVAL_DOCTOR_PROBE_RESULT=" + json.dumps(float(value)))
"""


def _score(probe: Path, mode: str, repo: Path, timeout: float) -> float:
    completed = subprocess.run(
        [sys.executable, "-c", _RUNNER, str(probe), mode, _WRONG_OUTPUT],
        cwd=repo,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if completed.returncode:
        detail = completed.stderr.strip().splitlines()
        raise RuntimeError(detail[-1] if detail else f"exit {completed.returncode}")
    for line in reversed(completed.stdout.splitlines()):
        if line.startswith(_RESULT_PREFIX):
            return float(json.loads(line.removeprefix(_RESULT_PREFIX)))
    raise RuntimeError("probe produced no score")


def run_probe(probe: str | Path, repo: str | Path, timeout: float = 30) -> ProbeResult:
    """Run a probe twice without guessing how to repair an unrunnable eval."""
    repo_path = Path(repo).resolve()
    probe_path = Path(probe)
    if not probe_path.is_absolute():
        probe_path = repo_path / probe_path
    probe_path = probe_path.resolve()
    label = str(probe_path)
    if not probe_path.is_file():
        return ProbeResult(
            probe=label,
            outcome="could_not_run",
            detail=f"probe not found: {probe_path}",
        )
    try:
        baseline = _score(probe_path, "expected", repo_path, timeout)
        wrong = _score(probe_path, "wrong", repo_path, timeout)
    except (RuntimeError, subprocess.TimeoutExpired) as exc:
        return ProbeResult(
            probe=label,
            outcome="could_not_run",
            detail=str(exc),
        )
    if wrong < baseline:
        outcome = "score_dropped"
        detail = "the deliberately wrong output scored below EXPECTED_OUTPUT"
    else:
        outcome = "score_held"
        detail = "the deliberately wrong output did not score below EXPECTED_OUTPUT"
    return ProbeResult(
        probe=label,
        outcome=outcome,
        baseline_score=baseline,
        wrong_score=wrong,
        detail=detail,
    )
