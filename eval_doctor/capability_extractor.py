"""Map scanner signals to a CapabilityProfile.

The static pass always runs and needs no API key. An optional LLM provider
(see llm.py) can enrich the static profile using the collected evidence.
"""

from __future__ import annotations

from .schemas import CapabilityProfile, Evidence, ScanResult

_RETRIEVAL_SIGNALS = {"retrieval", "embedding", "chunking", "query_rewriting", "reranking"}
_TOOL_SIGNALS = {"tool_calling", "http_tool"}

# Which scanner signals substantiate each capability tag (used to attach
# repo evidence to the taxonomy dimensions selected by that tag).
_TAG_SIGNALS: dict[str, set[str]] = {
    "retrieval": _RETRIEVAL_SIGNALS,
    "tool_calling": _TOOL_SIGNALS,
    "sql": {"sql", "sql_query_text"},
    "browser": {"browser"},
    "memory": {"memory"},
    "embedding": {"embedding"},
    "chunking": {"chunking"},
    "query_rewriting": {"query_rewriting"},
    "reranking": {"reranking"},
    "prompting": {"prompt_template"},
}
_TAG_SIGNAL_PREFIXES: dict[str, tuple[str, ...]] = {"retrieval": ("vector_db:",)}


def _has_prefix(signals: list[str], prefix: str) -> bool:
    return any(s.startswith(prefix) for s in signals)


def extract_static(scan: ScanResult) -> CapabilityProfile:
    """Rule-based capability extraction from scanner signals."""
    signals = scan.signals
    profile = CapabilityProfile(source="static")

    profile.retrieval = bool(_RETRIEVAL_SIGNALS & set(signals)) or _has_prefix(signals, "vector_db:")
    profile.sql = "sql" in signals
    profile.browser = "browser" in signals
    profile.memory = "memory" in signals
    tool_calling = bool(_TOOL_SIGNALS & set(signals))

    if profile.retrieval:
        profile.capabilities.append("retrieval")
        profile.system_type.append("rag")
    for cap in ("query_rewriting", "reranking", "chunking", "embedding"):
        if cap in signals:
            profile.capabilities.append(cap)
    if tool_calling:
        profile.capabilities.append("tool_calling")
        profile.system_type.append("tool_calling_agent")
    if profile.sql:
        profile.capabilities.append("sql")
        if tool_calling:
            profile.tools.append("sql_tool")
    if profile.browser:
        profile.capabilities.append("browser")
        profile.tools.append("browser_tool")
    if "http_tool" in signals:
        profile.tools.append("http_tool")
    if profile.memory:
        profile.capabilities.append("memory")
    if "prompt_template" in signals:
        profile.capabilities.append("prompting")
    if "sql" in signals and not tool_calling and not profile.retrieval:
        profile.system_type.append("sql_agent")
    if not profile.system_type and (_has_prefix(signals, "sdk:") or _has_prefix(signals, "framework:")):
        profile.system_type.append("llm_pipeline")

    profile.eval_files_detected = list(scan.eval_files)

    # Static analysis sees imports and patterns, not intent - cap confidence.
    strong = len(profile.capabilities)
    profile.confidence = min(0.75, 0.3 + 0.08 * strong) if strong else 0.2
    return profile


def evidence_for_tags(evidence: list[Evidence], tags: list[str]) -> list[Evidence]:
    """Scanner evidence that substantiates any of the given capability tags."""
    signals: set[str] = set()
    prefixes: tuple[str, ...] = ()
    for tag in tags:
        signals |= _TAG_SIGNALS.get(tag, set())
        prefixes += _TAG_SIGNAL_PREFIXES.get(tag, ())
    return [
        e for e in evidence
        if e.snippet and (e.signal in signals or e.signal.startswith(prefixes))
    ]


def capability_tags(profile: CapabilityProfile) -> set[str]:
    """Tags used to select applicable taxonomy dimensions."""
    tags = set(profile.capabilities)
    if profile.retrieval:
        tags.add("retrieval")
    if profile.sql:
        tags.add("sql")
    if profile.browser:
        tags.add("browser")
    if profile.memory:
        tags.add("memory")
    return tags
