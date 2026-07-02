"""Compare expected eval dimensions against observed eval coverage."""

from __future__ import annotations

import re

from .capability_extractor import capability_tags
from .schemas import AuditReport, CapabilityProfile, CoverageFinding, ScanResult
from .taxonomy import dimensions_for

_SEVERITY_WEIGHT = {"low": 1, "medium": 2, "high": 3, "critical": 4}
_STATUS_SCORE = {"covered": 1.0, "weak": 0.5, "missing": 0.0}

# Tracing/observability tooling gives you the data to catch these regressions
# even without explicit evals - worth partial credit, never full.
_OBSERVABILITY_CREDIT_DIMS = {"latency_regression", "cost_regression"}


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


def analyze_coverage(scan: ScanResult, profile: CapabilityProfile) -> AuditReport:
    tags = capability_tags(profile)
    expected = dimensions_for(tags)
    observability = sorted(s for s in scan.signals if s.startswith("observability:"))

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
        evidence = sorted({f"{kw!r} in {path}" for kw, paths in hits.items() for path in paths})
        if status == "missing" and dim.id in _OBSERVABILITY_CREDIT_DIMS and observability:
            status = "weak"
            names = ", ".join(s.split(":", 1)[1] for s in observability)
            evidence = [f"tracing detected ({names}) - data exists, but no regression check on it"]
        findings.append(
            CoverageFinding(
                dimension_id=dim.id,
                dimension_name=dim.name,
                category=dim.category,
                status=status,
                severity=dim.severity_default,
                evidence=evidence,
                recommendation=dim.recommendation,
            )
        )

    report = AuditReport(
        repo_path=scan.repo_path, profile=profile, signals=scan.signals, findings=findings
    )
    report.overall_coverage = _overall(findings, has_evals=bool(scan.eval_files))
    report.recommended_next_step = _next_step(findings)
    return report


def _overall(findings: list[CoverageFinding], has_evals: bool) -> str:
    if not findings:
        return "none"
    if not has_evals:
        return "none"
    total = sum(_SEVERITY_WEIGHT[f.severity] for f in findings)
    score = sum(_SEVERITY_WEIGHT[f.severity] * _STATUS_SCORE[f.status] for f in findings) / total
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
