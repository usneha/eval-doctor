"""Pydantic models shared across all pipeline stages."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Severity = Literal["low", "medium", "high", "critical"]
CoverageStatus = Literal["covered", "weak", "missing"]


class Evidence(BaseModel):
    """A single piece of evidence found in the scanned repo."""

    path: str
    kind: Literal["import", "pattern", "filename"]
    signal: str
    snippet: str = ""


class ScanResult(BaseModel):
    """Raw output of the deterministic repo scanner."""

    repo_path: str
    files_scanned: int = 0
    signals: list[str] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    eval_files: list[str] = Field(default_factory=list)
    eval_file_contents: dict[str, str] = Field(default_factory=dict)


class CapabilityProfile(BaseModel):
    """What the scanned system appears to do."""

    system_type: list[str] = Field(default_factory=list)
    capabilities: list[str] = Field(default_factory=list)
    tools: list[str] = Field(default_factory=list)
    memory: bool = False
    retrieval: bool = False
    sql: bool = False
    browser: bool = False
    eval_files_detected: list[str] = Field(default_factory=list)
    source: Literal["static", "static+llm"] = "static"
    # Filled by the LLM: what the system appears to do, in one or two sentences.
    rationale: str = ""


class EvalDimension(BaseModel):
    """One dimension of the built-in eval coverage taxonomy."""

    id: str
    name: str
    category: str
    applies_when: list[str]
    severity_default: Severity
    description: str
    detection_keywords: list[str] = Field(default_factory=list)
    recommendation: str = ""


class RiskAnswer(BaseModel):
    """One answered risk-interview question."""

    question_id: str
    question: str
    choice: str
    dimension_ids: list[str] = Field(default_factory=list)


class RiskProfile(BaseModel):
    """Output of `eval-doctor interview`, serialized to eval_doctor_risk.json.

    Answers only ever elevate dimension severity - the interview never argues
    a risk away.
    """

    repo_path: str
    answers: list[RiskAnswer] = Field(default_factory=list)
    elevated_dimensions: list[str] = Field(default_factory=list)


class CoverageFinding(BaseModel):
    """Coverage verdict for one expected eval dimension."""

    dimension_id: str
    dimension_name: str
    category: str
    status: CoverageStatus
    severity: Severity
    evidence: list[str] = Field(default_factory=list)
    recommendation: str = ""
    # Where in the scanned repo the capability behind this dimension lives -
    # anchors recommendations to the user's actual code.
    related_code: list[str] = Field(default_factory=list)
    # Set when an LLM judged this dimension from the eval file contents.
    rationale: str = ""
    judged_by: Literal["static", "llm"] = "static"
    # True when the risk interview elevated this dimension's severity.
    risk_elevated: bool = False


class CoverageJudgment(BaseModel):
    """LLM verdict on whether the eval files really test one dimension."""

    dimension_id: str
    status: CoverageStatus
    rationale: str = ""


class CoverageJudgments(BaseModel):
    """Structured-output wrapper for a batch of coverage judgments."""

    judgments: list[CoverageJudgment] = Field(default_factory=list)


class ProbeResult(BaseModel):
    """Outcome of an explicitly requested dynamic scoring probe."""

    probe: str
    outcome: Literal["score_dropped", "score_held", "could_not_run"]
    baseline_score: float | None = None
    wrong_score: float | None = None
    detail: str = ""


class AuditReport(BaseModel):
    """Full audit result, serialized to eval_doctor_findings.json."""

    repo_path: str
    profile: CapabilityProfile
    files_scanned: int = 0
    signals: list[str] = Field(default_factory=list)
    findings: list[CoverageFinding] = Field(default_factory=list)
    probe_results: list[ProbeResult] = Field(default_factory=list)
    overall_coverage: Literal["high", "medium", "low", "none"] = "none"
    recommended_next_step: str = ""

    @property
    def covered(self) -> list[CoverageFinding]:
        return [f for f in self.findings if f.status == "covered"]

    @property
    def weak(self) -> list[CoverageFinding]:
        return [f for f in self.findings if f.status == "weak"]

    @property
    def missing(self) -> list[CoverageFinding]:
        return [f for f in self.findings if f.status == "missing"]
