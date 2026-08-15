"""Compare expected eval dimensions against observed eval coverage."""

from __future__ import annotations

import re

from .assertion_check import assertion_gaps
from .capability_extractor import capability_tags, evidence_for_tags
from .schemas import (
    AuditReport,
    CapabilityProfile,
    CoverageFinding,
    CoverageJudgment,
    RiskProfile,
    ScanResult,
)
from .taxonomy import dimensions_for

_SEVERITY_WEIGHT = {"low": 1, "medium": 2, "high": 3, "critical": 4}
_STATUS_SCORE = {"covered": 1.0, "weak": 0.5, "missing": 0.0}
_SEVERITY_BUMP = {
    "low": "medium",
    "medium": "high",
    "high": "critical",
    "critical": "critical",
}

# Tracing/observability tooling gives you the data to catch these regressions
# even without explicit evals - worth partial credit, never full.
_OBSERVABILITY_CREDIT_DIMS = {"latency_regression", "cost_regression"}

_MAX_RELATED_CODE = 3


def _normalize(text: str) -> str:
    """Lowercase and treat _/- as spaces so context_recall == context recall."""
    return re.sub(r"[_\-]", " ", text.lower())


def _observed_keywords(
    keywords: list[str], eval_texts: dict[str, str]
) -> dict[str, dict[str, int]]:
    """keyword -> {eval file path -> occurrence count}, normalized matching."""
    normalized_keywords = {_normalize(kw) for kw in keywords}
    hits: dict[str, dict[str, int]] = {}
    for path, content in eval_texts.items():
        normalized = _normalize(content)
        for kw in normalized_keywords:
            count = normalized.count(kw)
            if count:
                hits.setdefault(kw, {})[path] = count
    return hits


def analyze_coverage(
    scan: ScanResult, profile: CapabilityProfile, risk: RiskProfile | None = None
) -> AuditReport:
    tags = capability_tags(profile)
    elevated_dims = set(risk.elevated_dimensions) if risk else set()
    # No detected AI system means nothing to audit - without this guard the
    # "any" dimensions would tell a plain arithmetic library to add
    # prompt-injection evals.
    if not profile.system_type and not tags:
        return AuditReport(
            repo_path=scan.repo_path,
            profile=profile,
            files_scanned=scan.files_scanned,
            signals=scan.signals,
            recommended_next_step="No AI system detected - nothing to audit.",
        )
    expected = dimensions_for(tags)
    observability = sorted(s for s in scan.signals if s.startswith("observability:"))
    # Keywords say a dimension is tested; they cannot say the test would go red.
    gaps = assertion_gaps(scan.eval_file_contents)

    findings: list[CoverageFinding] = []
    for dim in expected:
        hits = _observed_keywords(dim.detection_keywords, scan.eval_file_contents)
        # A single keyword match could be a stray comment - but two distinct
        # keywords, one keyword across multiple eval files, or one keyword
        # repeated several times all indicate the dimension is deliberately
        # tested (e.g. a ragas metric computed throughout an eval script).
        multi_file = any(len(paths) >= 2 for paths in hits.values())
        frequent = any(sum(paths.values()) >= 3 for paths in hits.values())
        if len(hits) >= 2 or multi_file or frequent:
            status = "covered"
        elif len(hits) == 1:
            status = "weak"
        else:
            status = "missing"
        evidence = sorted(
            {f"{kw!r} in {path}" for kw, paths in hits.items() for path in paths}
        )
        # Full credit needs a check that can fail. When every file backing this
        # dimension only names it - the fixture's `assert case["expected"]` is
        # the shape - the dimension is reported, not tested. Weak, not missing:
        # the intent is on record and a helper this checker cannot see may do
        # the real work.
        supporting = {path for paths in hits.values() for path in paths}
        keyword_status = status
        if status == "covered" and supporting and supporting <= gaps.keys():
            status = "weak"
            worst = sorted(supporting)[0]
            evidence.append(
                f"no assertion can fail for this dimension: {worst} {gaps[worst]}"
            )
        if (
            status == "missing"
            and dim.id in _OBSERVABILITY_CREDIT_DIMS
            and observability
        ):
            status = "weak"
            names = ", ".join(s.split(":", 1)[1] for s in observability)
            evidence = [
                f"tracing detected ({names}) - data exists, but no regression check on it"
            ]
        # Anchor gaps to the code that makes the dimension apply, so the
        # recommendation reads as "this file needs it", not boilerplate.
        related_code: list[str] = []
        # Keyed off the keyword verdict, not the final one: a dimension the
        # evals name but never check already carries its explanation in
        # `evidence`, and pointing at app code on top of that reads as a gap
        # nobody wrote an eval for.
        if keyword_status != "covered":
            for ev in evidence_for_tags(scan.evidence, dim.applies_when):
                line = f"{ev.path}: {ev.snippet}"
                if line not in related_code:
                    related_code.append(line)
                if len(related_code) >= _MAX_RELATED_CODE:
                    break
        risk_elevated = dim.id in elevated_dims
        findings.append(
            CoverageFinding(
                dimension_id=dim.id,
                dimension_name=dim.name,
                category=dim.category,
                status=status,
                severity=_SEVERITY_BUMP[dim.severity_default]
                if risk_elevated
                else dim.severity_default,
                evidence=evidence,
                recommendation=dim.recommendation,
                related_code=related_code,
                risk_elevated=risk_elevated,
            )
        )

    report = AuditReport(
        repo_path=scan.repo_path,
        profile=profile,
        files_scanned=scan.files_scanned,
        signals=scan.signals,
        findings=findings,
    )
    report.overall_coverage = _overall(findings, has_evals=bool(scan.eval_files))
    report.recommended_next_step = _next_step(findings)
    return report


def apply_coverage_judgments(
    report: AuditReport, judgments: list[CoverageJudgment]
) -> None:
    """Merge LLM coverage judgments into the report, in place.

    The LLM read the actual eval file contents, so its verdict overrides the
    keyword-based status. Judgments for dimensions the taxonomy did not select
    are dropped - the LLM cannot add or remove expected dimensions. The
    observability credit floor survives: the judge only sees eval files, so a
    "missing" verdict cannot revoke weak credit granted for tracing data.
    """
    has_observability = any(s.startswith("observability:") for s in report.signals)
    by_id = {f.dimension_id: f for f in report.findings}
    for judgment in judgments:
        finding = by_id.get(judgment.dimension_id)
        if finding is None:
            continue
        status = judgment.status
        if (
            status == "missing"
            and finding.dimension_id in _OBSERVABILITY_CREDIT_DIMS
            and has_observability
        ):
            status = "weak"
        finding.status = status
        finding.rationale = judgment.rationale
        finding.judged_by = "llm"
    report.overall_coverage = _overall(
        report.findings, has_evals=bool(report.profile.eval_files_detected)
    )
    report.recommended_next_step = _next_step(report.findings)


def _overall(findings: list[CoverageFinding], has_evals: bool) -> str:
    if not findings:
        return "none"
    if not has_evals:
        # Observability credit can leave weak findings even with zero eval
        # files; "none" next to weak rows reads as inconsistent - the tooling
        # earns a "low".
        return "low" if any(f.status != "missing" for f in findings) else "none"
    total = sum(_SEVERITY_WEIGHT[f.severity] for f in findings)
    score = (
        sum(_SEVERITY_WEIGHT[f.severity] * _STATUS_SCORE[f.status] for f in findings)
        / total
    )
    if score >= 0.75:
        return "high"
    if score >= 0.4:
        return "medium"
    if score > 0:
        return "low"
    return "none"


def _next_step(findings: list[CoverageFinding]) -> str:
    missing = [f for f in findings if f.status != "covered"]
    if not missing:
        return "Coverage looks strong. Consider adversarial and regression cases to keep it that way."
    missing.sort(key=lambda f: -_SEVERITY_WEIGHT[f.severity])
    worst = missing[:3]
    names = ", ".join(f.dimension_name.lower() for f in worst)
    return f"Start with the highest-severity gaps: {names}."
