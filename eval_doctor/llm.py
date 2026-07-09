"""Optional LLM enrichment layer.

The deterministic pipeline is fully functional without this module. Providers
implement two narrow contracts: enrich a static capability profile from
evidence, and judge real eval coverage from eval file contents. Adding a new
provider (local models, ...) means implementing `LLMProvider` and wiring it
into `get_default_provider`.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from typing import Protocol

from .schemas import (
    CapabilityProfile,
    CoverageFinding,
    CoverageJudgment,
    CoverageJudgments,
    Evidence,
)

ANTHROPIC_MODEL = "claude-opus-4-8"
OPENAI_MODEL = "gpt-4o-mini"
MAX_EVIDENCE_ITEMS = 80
MAX_EVAL_CONTENT_CHARS = 48_000
CLAUDE_CLI_TIMEOUT_SECONDS = 600

_SYSTEM_PROMPT = """You are Eval Doctor's capability analyst. You are given \
evidence snippets extracted from an AI system's repository, plus a capability \
profile produced by static analysis. Return a corrected and completed profile.

Rules:
- Only claim capabilities supported by the evidence.
- Static analysis misses custom-built systems (e.g. hand-rolled RAG without a \
framework) - infer those from the evidence when clear.
- Remove static-analysis false positives (e.g. an sqlite cache is not a SQL \
agent; a plain HTTP call is not necessarily a tool; documentation, prose, or \
rule/data files that merely mention SQL are not SQL usage).
- Evidence marked `unknown_import` lists imports/dependencies static analysis \
did not recognize - use them to spot AI frameworks and capabilities the static \
tables miss (e.g. pydantic_ai implies tool calling).
- Web-search grounding (DuckDuckGo/Tavily/etc. results feeding answers) is the \
`web_grounding` capability, not `retrieval` - reserve `retrieval` (and the rag \
system type) for a local corpus or vector index.
- system_type values: rag, tool_calling_agent, sql_agent, memory_agent, \
llm_pipeline, or similar short snake_case labels.
- Set rationale to one or two sentences: what the system appears to do, and \
any corrections you made to the static profile."""


_COVERAGE_SYSTEM_PROMPT = """You are Eval Doctor's coverage judge. You are \
given the eval/test files found in an AI system's repository, plus the eval \
dimensions the system should cover. Judge, per dimension, whether the eval \
files actually test it.

Rules:
- covered: an automated check meaningfully exercises this dimension (a metric \
is computed, an assertion is made, or cases specifically target it).
- weak: touched only incidentally, partially, or with trivially few cases.
- missing: not tested. A keyword in a comment, docstring, or TODO is not a test.
- Judge only from the eval files shown; do not assume other tests exist.
- Return one judgment per listed dimension, using its exact dimension_id.
- rationale: one short sentence naming the file/metric/case that justifies \
the verdict."""


class LLMProvider(Protocol):
    """Two narrow contracts: enrich a static profile, judge eval coverage."""

    name: str

    def extract(
        self, evidence: list[Evidence], static_profile: CapabilityProfile
    ) -> CapabilityProfile: ...

    def judge_coverage(
        self, eval_file_contents: dict[str, str], findings: list[CoverageFinding]
    ) -> list[CoverageJudgment]: ...


def _evidence_message(
    evidence: list[Evidence], static_profile: CapabilityProfile
) -> str:
    evidence_lines = "\n".join(
        f"- [{e.kind}] {e.path}: {e.signal} :: {e.snippet}"
        for e in evidence[:MAX_EVIDENCE_ITEMS]
    )
    return (
        f"Static profile:\n{static_profile.model_dump_json(indent=2)}\n\n"
        f"Evidence from the repository:\n{evidence_lines or '- (none)'}"
    )


def _coverage_message(
    eval_file_contents: dict[str, str], findings: list[CoverageFinding]
) -> str:
    from .taxonomy import TAXONOMY

    descriptions = {d.id: d.description for d in TAXONOMY}
    # Deliberately no static verdict here - showing it anchors the judge
    # (0 flips across 52 dims in live runs) and defeats independent judgment.
    dim_lines = "\n".join(
        f"- {f.dimension_id}: {f.dimension_name} - {descriptions.get(f.dimension_id, '')}"
        for f in findings
    )
    sections = []
    budget = MAX_EVAL_CONTENT_CHARS
    for path, content in eval_file_contents.items():
        if budget <= 0:
            break
        body = content[:budget]
        budget -= len(body)
        sections.append(f"--- {path} ---\n{body}")
    return (
        f"Expected eval dimensions:\n{dim_lines}\n\n"
        "Eval files found in the repository:\n\n" + "\n\n".join(sections)
    )


def enrich_profile(
    provider: LLMProvider, evidence: list[Evidence], static_profile: CapabilityProfile
) -> CapabilityProfile:
    """Run a provider's extraction and enforce the ground-truth clamps.

    Clamping happens here, at the call site, not inside each provider - a
    contributed provider that forgets a step cannot silently disable the
    "scanner ground truth beats LLM claims" invariant.
    """
    return _finalize(provider.extract(evidence, static_profile), static_profile)


def _finalize(
    profile: CapabilityProfile, static_profile: CapabilityProfile
) -> CapabilityProfile:
    profile.source = "static+llm"
    # The scanner's eval-file detection is ground truth; don't let the
    # model drop or invent eval files.
    profile.eval_files_detected = static_profile.eval_files_detected
    # Known confusion the prompt rule only sometimes prevents: web search gets
    # claimed as retrieval/rag. If the scanner saw web search but zero corpus
    # signals (retriever/vector store/embedding/chunking patterns are broad),
    # strip the claim - web_grounding already carries the grounding dims.
    if (
        profile.retrieval
        and not static_profile.retrieval
        and "web_grounding" in static_profile.capabilities
    ):
        profile.retrieval = False
        profile.system_type = [s for s in profile.system_type if s != "rag"]
        profile.capabilities = [c for c in profile.capabilities if c != "retrieval"]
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
            messages=[
                {"role": "user", "content": _evidence_message(evidence, static_profile)}
            ],
            output_format=CapabilityProfile,
        )
        return response.parsed_output

    def judge_coverage(
        self, eval_file_contents: dict[str, str], findings: list[CoverageFinding]
    ) -> list[CoverageJudgment]:
        response = self._client.messages.parse(
            model=self._model,
            max_tokens=4096,
            system=_COVERAGE_SYSTEM_PROMPT,
            messages=[
                {
                    "role": "user",
                    "content": _coverage_message(eval_file_contents, findings),
                }
            ],
            output_format=CoverageJudgments,
        )
        return response.parsed_output.judgments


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
                {
                    "role": "user",
                    "content": _evidence_message(evidence, static_profile),
                },
            ],
            response_format=CapabilityProfile,
        )
        profile = completion.choices[0].message.parsed
        if profile is None:
            raise ValueError("model returned no parsed profile")
        return profile

    def judge_coverage(
        self, eval_file_contents: dict[str, str], findings: list[CoverageFinding]
    ) -> list[CoverageJudgment]:
        completion = self._client.chat.completions.parse(
            model=self._model,
            messages=[
                {"role": "system", "content": _COVERAGE_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": _coverage_message(eval_file_contents, findings),
                },
            ],
            response_format=CoverageJudgments,
        )
        parsed = completion.choices[0].message.parsed
        if parsed is None:
            raise ValueError("model returned no parsed judgments")
        return parsed.judgments


def _extract_json(text: str) -> str:
    """Best-effort JSON object from CLI text output (tolerates prose/fences)."""
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError(f"no JSON object in claude CLI output: {text[:120]!r}")
    return text[start : end + 1]


class ClaudeCodeProvider:
    """Shells out to the user's installed `claude` CLI (Claude Code), so a
    Claude subscription works with zero API keys.

    Unlike the SDK providers there is no server-enforced structured output:
    JSON is requested by prompt and validated with pydantic; any failure
    raises, and the pipeline degrades to static analysis as with any provider.
    """

    name = "claude-code"

    def __init__(self, executable: str = "claude", run=None):
        self._executable = executable
        self._run = run or subprocess.run

    def _call(self, system: str, user: str, schema: dict) -> str:
        prompt = (
            f"{system}\n\n{user}\n\n"
            "Respond with only a JSON object matching this JSON schema - "
            "no prose, no code fences:\n" + json.dumps(schema)
        )
        result = self._run(
            [self._executable, "-p", "--output-format", "json"],
            input=prompt,
            capture_output=True,
            text=True,
            timeout=CLAUDE_CLI_TIMEOUT_SECONDS,
        )
        if result.returncode != 0:
            raise RuntimeError(
                f"claude CLI exited {result.returncode}: {result.stderr.strip()[:200]}"
            )
        try:
            # `--output-format json` wraps the reply in a result envelope.
            text = json.loads(result.stdout).get("result", "")
        except json.JSONDecodeError:
            text = result.stdout
        return _extract_json(text)

    def extract(
        self, evidence: list[Evidence], static_profile: CapabilityProfile
    ) -> CapabilityProfile:
        text = self._call(
            _SYSTEM_PROMPT,
            _evidence_message(evidence, static_profile),
            CapabilityProfile.model_json_schema(),
        )
        return CapabilityProfile.model_validate_json(text)

    def judge_coverage(
        self, eval_file_contents: dict[str, str], findings: list[CoverageFinding]
    ) -> list[CoverageJudgment]:
        text = self._call(
            _COVERAGE_SYSTEM_PROMPT,
            _coverage_message(eval_file_contents, findings),
            CoverageJudgments.model_json_schema(),
        )
        return CoverageJudgments.model_validate_json(text).judgments


def get_default_provider(include_claude_cli: bool = False) -> LLMProvider | None:
    """Return a provider if one is usable in this environment, else None.

    Order: explicit Anthropic credentials (the SDK also honors
    ANTHROPIC_AUTH_TOKEN, not just the API key), then OpenAI, then the local
    `claude` CLI - a Claude subscription with no keys at all.

    The claude CLI is only considered when explicitly allowed (the --llm
    flag): setting an API key states intent to spend on LLM calls, but merely
    having Claude Code installed does not.
    """
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        try:
            return AnthropicProvider()
        except ImportError:
            pass
    if os.environ.get("OPENAI_API_KEY"):
        try:
            return OpenAIProvider()
        except ImportError:
            pass
    if include_claude_cli and shutil.which("claude"):
        return ClaudeCodeProvider()
    return None
