import json
from unittest.mock import MagicMock

from eval_doctor.llm import (
    AnthropicProvider,
    ClaudeCodeProvider,
    enrich_profile,
    get_default_provider,
)
from eval_doctor.schemas import CapabilityProfile, Evidence


def _mock_client(returned_profile: CapabilityProfile) -> MagicMock:
    client = MagicMock()
    response = MagicMock()
    response.parsed_output = returned_profile
    client.messages.parse.return_value = response
    return client


def test_anthropic_provider_enriches_profile():
    static = CapabilityProfile(
        capabilities=["retrieval"],
        retrieval=True,
        eval_files_detected=["evals/test_faithfulness.py"],
    )
    llm_profile = CapabilityProfile(
        system_type=["rag"],
        capabilities=["retrieval", "reranking"],
        retrieval=True,
        eval_files_detected=[],  # model dropped these - must be restored
        rationale="Hand-rolled RAG over a Chroma index with a cohere reranker.",
    )
    client = _mock_client(llm_profile)
    provider = AnthropicProvider(client=client)

    evidence = [
        Evidence(path="app/retriever.py", kind="import", signal="vector_db:chroma")
    ]
    result = enrich_profile(provider, evidence, static)

    assert result.source == "static+llm"
    assert "reranking" in result.capabilities
    assert result.rationale.startswith("Hand-rolled RAG")
    # Scanner's eval-file detection is ground truth.
    assert result.eval_files_detected == ["evals/test_faithfulness.py"]

    call = client.messages.parse.call_args.kwargs
    assert call["model"] == "claude-opus-4-8"
    assert call["output_format"] is CapabilityProfile
    assert "vector_db:chroma" in call["messages"][0]["content"]


def test_openai_provider_enriches_profile():
    from eval_doctor.llm import OpenAIProvider

    static = CapabilityProfile(capabilities=["retrieval"], retrieval=True)
    llm_profile = CapabilityProfile(
        system_type=["rag"], capabilities=["retrieval"], retrieval=True
    )
    client = MagicMock()
    completion = MagicMock()
    completion.choices = [MagicMock()]
    completion.choices[0].message.parsed = llm_profile
    client.chat.completions.parse.return_value = completion

    provider = OpenAIProvider(client=client)
    result = enrich_profile(provider, [], static)

    assert result.source == "static+llm"
    call = client.chat.completions.parse.call_args.kwargs
    assert call["model"] == "gpt-4o-mini"
    assert call["response_format"] is CapabilityProfile


def test_openai_provider_raises_on_unparsed_response():
    import pytest

    from eval_doctor.llm import OpenAIProvider

    client = MagicMock()
    completion = MagicMock()
    completion.choices = [MagicMock()]
    completion.choices[0].message.parsed = None
    client.chat.completions.parse.return_value = completion

    with pytest.raises(ValueError):
        OpenAIProvider(client=client).extract([], CapabilityProfile())


def _finding(dimension_id: str, status: str = "missing"):
    from eval_doctor.schemas import CoverageFinding

    return CoverageFinding(
        dimension_id=dimension_id,
        dimension_name=dimension_id.replace("_", " "),
        category="RAG",
        status=status,
        severity="high",
    )


def test_finalize_strips_retrieval_claimed_from_web_search_alone():
    # Live repro (market-research-agent): the model sometimes ignores the
    # prompt rule and marks a web-search agent as rag/retrieval.
    static = CapabilityProfile(
        system_type=["tool_calling_agent"],
        capabilities=["tool_calling", "web_grounding"],
    )
    llm_profile = CapabilityProfile(
        system_type=["tool_calling_agent", "rag"],
        capabilities=["tool_calling", "web_grounding", "retrieval"],
        retrieval=True,
    )
    result = enrich_profile(
        AnthropicProvider(client=_mock_client(llm_profile)), [], static
    )
    assert not result.retrieval
    assert "rag" not in result.system_type
    assert "retrieval" not in result.capabilities
    assert "web_grounding" in result.capabilities


def test_finalize_keeps_retrieval_when_static_saw_corpus_signals():
    static = CapabilityProfile(
        retrieval=True, capabilities=["retrieval", "web_grounding"]
    )
    llm_profile = CapabilityProfile(
        system_type=["rag"], capabilities=["retrieval", "web_grounding"], retrieval=True
    )
    result = enrich_profile(
        AnthropicProvider(client=_mock_client(llm_profile)), [], static
    )
    assert result.retrieval
    assert "rag" in result.system_type


def test_anthropic_provider_judges_coverage():
    from eval_doctor.schemas import CoverageJudgment, CoverageJudgments

    judgments = CoverageJudgments(
        judgments=[
            CoverageJudgment(
                dimension_id="faithfulness",
                status="covered",
                rationale="ragas metric computed",
            )
        ]
    )
    client = MagicMock()
    response = MagicMock()
    response.parsed_output = judgments
    client.messages.parse.return_value = response
    provider = AnthropicProvider(client=client)

    result = provider.judge_coverage(
        {"evals/run.py": "evaluate(metrics=[faithfulness])"},
        [_finding("faithfulness", status="weak"), _finding("empty_retrieval")],
    )

    assert result[0].dimension_id == "faithfulness"
    call = client.messages.parse.call_args.kwargs
    assert call["output_format"] is CoverageJudgments
    content = call["messages"][0]["content"]
    # The judge must see the eval file contents and every expected dimension.
    assert "evaluate(metrics=[faithfulness])" in content
    assert "evals/run.py" in content
    assert "empty_retrieval" in content
    # ... but NOT the static verdict - it anchors the judge (0 flips across
    # 52 dims in live runs when it was included).
    assert "static verdict" not in content


def test_openai_provider_judges_coverage():
    from eval_doctor.llm import OpenAIProvider
    from eval_doctor.schemas import CoverageJudgment, CoverageJudgments

    client = MagicMock()
    completion = MagicMock()
    completion.choices = [MagicMock()]
    completion.choices[0].message.parsed = CoverageJudgments(
        judgments=[CoverageJudgment(dimension_id="faithfulness", status="missing")]
    )
    client.chat.completions.parse.return_value = completion

    result = OpenAIProvider(client=client).judge_coverage(
        {"evals/run.py": "x"}, [_finding("faithfulness")]
    )
    assert result[0].status == "missing"
    call = client.chat.completions.parse.call_args.kwargs
    assert call["response_format"] is CoverageJudgments


def _clear_credentials(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)


def test_default_provider_none_without_key(monkeypatch):
    _clear_credentials(monkeypatch)
    monkeypatch.setattr("eval_doctor.llm.shutil.which", lambda _name: None)
    assert get_default_provider() is None
    assert get_default_provider(include_claude_cli=True) is None


def test_default_provider_prefers_openai_when_only_openai_key(monkeypatch):
    import pytest

    pytest.importorskip("openai")
    _clear_credentials(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    provider = get_default_provider()
    assert provider is not None and provider.name == "openai"


def test_default_provider_accepts_anthropic_auth_token(monkeypatch):
    import pytest

    pytest.importorskip("anthropic")
    _clear_credentials(monkeypatch)
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "oat-test")
    provider = get_default_provider()
    assert provider is not None and provider.name == "anthropic"


def test_default_provider_falls_back_to_claude_cli_only_when_opted_in(monkeypatch):
    _clear_credentials(monkeypatch)
    monkeypatch.setattr(
        "eval_doctor.llm.shutil.which", lambda _name: "/usr/local/bin/claude"
    )
    # A merely-installed claude CLI is not intent to spend subscription usage.
    assert get_default_provider() is None
    provider = get_default_provider(include_claude_cli=True)
    assert provider is not None and provider.name == "claude-code"


def _cli_run_stub(reply_text: str, calls: list, returncode: int = 0, stderr: str = ""):
    """Fake subprocess.run returning a claude `--output-format json` envelope."""

    def run(cmd, input, capture_output, text, timeout):
        calls.append({"cmd": cmd, "input": input})
        result = MagicMock()
        result.returncode = returncode
        result.stdout = json.dumps({"type": "result", "result": reply_text})
        result.stderr = stderr
        return result

    return run


def test_claude_code_provider_extracts_profile_from_cli_output():
    profile = CapabilityProfile(
        system_type=["rag"], capabilities=["retrieval"], retrieval=True
    )
    # The model was told not to fence its JSON, but tolerate it anyway.
    calls: list = []
    provider = ClaudeCodeProvider(
        run=_cli_run_stub(f"```json\n{profile.model_dump_json()}\n```", calls)
    )

    static = CapabilityProfile()
    evidence = [
        Evidence(path="app/retriever.py", kind="import", signal="vector_db:chroma")
    ]
    result = provider.extract(evidence, static)

    assert result.retrieval and result.system_type == ["rag"]
    assert calls[0]["cmd"][:2] == ["claude", "-p"]
    # Prompt travels via stdin: evidence, system prompt, and schema all present.
    assert "vector_db:chroma" in calls[0]["input"]
    assert "capability analyst" in calls[0]["input"]
    assert "JSON schema" in calls[0]["input"]


def test_claude_code_provider_judges_coverage():
    from eval_doctor.schemas import CoverageJudgment, CoverageJudgments

    judgments = CoverageJudgments(
        judgments=[CoverageJudgment(dimension_id="faithfulness", status="covered")]
    )
    calls: list = []
    provider = ClaudeCodeProvider(run=_cli_run_stub(judgments.model_dump_json(), calls))

    result = provider.judge_coverage(
        {"evals/run.py": "evaluate(metrics=[faithfulness])"}, [_finding("faithfulness")]
    )

    assert result[0].dimension_id == "faithfulness" and result[0].status == "covered"
    assert "evaluate(metrics=[faithfulness])" in calls[0]["input"]
    # The judge never sees the static verdict, regardless of provider.
    assert "static verdict" not in calls[0]["input"]


def test_claude_code_provider_raises_on_cli_failure():
    import pytest

    calls: list = []
    provider = ClaudeCodeProvider(
        run=_cli_run_stub("", calls, returncode=1, stderr="not logged in")
    )
    with pytest.raises(RuntimeError, match="not logged in"):
        provider.extract([], CapabilityProfile())


def test_claude_code_provider_raises_on_non_json_reply():
    import pytest

    calls: list = []
    provider = ClaudeCodeProvider(
        run=_cli_run_stub("Sorry, I cannot help with that.", calls)
    )
    with pytest.raises(ValueError, match="no JSON object"):
        provider.extract([], CapabilityProfile())
