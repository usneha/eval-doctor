"""Optional LLM enrichment layer.

The deterministic pipeline is fully functional without this module. Providers
implement one narrow contract: evidence + static profile in, corrected
CapabilityProfile out. Adding a new provider (OpenAI, local models, ...) means
implementing `LLMProvider` and wiring it into `get_default_provider`.
"""

from __future__ import annotations

import os
from typing import Protocol

from .schemas import CapabilityProfile, Evidence

ANTHROPIC_MODEL = "claude-opus-4-8"
OPENAI_MODEL = "gpt-4o-mini"
MAX_EVIDENCE_ITEMS = 80

_SYSTEM_PROMPT = """You are Eval Doctor's capability analyst. You are given \
evidence snippets extracted from an AI system's repository, plus a capability \
profile produced by static analysis. Return a corrected and completed profile.

Rules:
- Only claim capabilities supported by the evidence.
- Static analysis misses custom-built systems (e.g. hand-rolled RAG without a \
framework) - infer those from the evidence when clear.
- Remove static-analysis false positives (e.g. an sqlite cache is not a SQL \
agent; a plain HTTP call is not necessarily a tool).
- system_type values: rag, tool_calling_agent, sql_agent, memory_agent, \
llm_pipeline, or similar short snake_case labels.
- Set confidence to your own confidence in the final profile (0-1)."""


class LLMProvider(Protocol):
    """One narrow contract: enrich a static capability profile."""

    name: str

    def extract(
        self, evidence: list[Evidence], static_profile: CapabilityProfile
    ) -> CapabilityProfile: ...


def _evidence_message(evidence: list[Evidence], static_profile: CapabilityProfile) -> str:
    evidence_lines = "\n".join(
        f"- [{e.kind}] {e.path}: {e.signal} :: {e.snippet}"
        for e in evidence[:MAX_EVIDENCE_ITEMS]
    )
    return (
        f"Static profile:\n{static_profile.model_dump_json(indent=2)}\n\n"
        f"Evidence from the repository:\n{evidence_lines or '- (none)'}"
    )


def _finalize(profile: CapabilityProfile, static_profile: CapabilityProfile) -> CapabilityProfile:
    profile.source = "static+llm"
    # The scanner's eval-file detection is ground truth; don't let the
    # model drop or invent eval files.
    profile.eval_files_detected = static_profile.eval_files_detected
    return profile


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, model: str = ANTHROPIC_MODEL, client=None):
        if client is None:
            import anthropic

            client = anthropic.Anthropic()
        self._client = client
        self._model = model

    def extract(
        self, evidence: list[Evidence], static_profile: CapabilityProfile
    ) -> CapabilityProfile:
        response = self._client.messages.parse(
            model=self._model,
            max_tokens=2048,
            system=_SYSTEM_PROMPT,
            messages=[{"role": "user", "content": _evidence_message(evidence, static_profile)}],
            output_format=CapabilityProfile,
        )
        return _finalize(response.parsed_output, static_profile)


class OpenAIProvider:
    name = "openai"

    def __init__(self, model: str = OPENAI_MODEL, client=None):
        if client is None:
            import openai

            client = openai.OpenAI()
        self._client = client
        self._model = model

    def extract(
        self, evidence: list[Evidence], static_profile: CapabilityProfile
    ) -> CapabilityProfile:
        completion = self._client.chat.completions.parse(
            model=self._model,
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": _evidence_message(evidence, static_profile)},
            ],
            response_format=CapabilityProfile,
        )
        profile = completion.choices[0].message.parsed
        if profile is None:
            raise ValueError("model returned no parsed profile")
        return _finalize(profile, static_profile)


def get_default_provider() -> LLMProvider | None:
    """Return a provider if one is usable in this environment, else None."""
    for env_var, provider_cls in (
        ("ANTHROPIC_API_KEY", AnthropicProvider),
        ("OPENAI_API_KEY", OpenAIProvider),
    ):
        if os.environ.get(env_var):
            try:
                return provider_cls()
            except ImportError:
                continue
    return None
