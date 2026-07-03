from unittest.mock import MagicMock

from eval_doctor.llm import AnthropicProvider, get_default_provider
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

    evidence = [Evidence(path="app/retriever.py", kind="import", signal="vector_db:chroma")]
    result = provider.extract(evidence, static)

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
    llm_profile = CapabilityProfile(system_type=["rag"], capabilities=["retrieval"], retrieval=True)
    client = MagicMock()
    completion = MagicMock()
    completion.choices = [MagicMock()]
    completion.choices[0].message.parsed = llm_profile
    client.chat.completions.parse.return_value = completion

    provider = OpenAIProvider(client=client)
    result = provider.extract([], static)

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
    result = AnthropicProvider(client=_mock_client(llm_profile)).extract([], static)
    assert not result.retrieval
    assert "rag" not in result.system_type
    assert "retrieval" not in result.capabilities
    assert "web_grounding" in result.capabilities


def test_finalize_keeps_retrieval_when_static_saw_corpus_signals():
    static = CapabilityProfile(retrieval=True, capabilities=["retrieval", "web_grounding"])
    llm_profile = CapabilityProfile(
        system_type=["rag"], capabilities=["retrieval", "web_grounding"], retrieval=True
    )
    result = AnthropicProvider(client=_mock_client(llm_profile)).extract([], static)
    assert result.retrieval
    assert "rag" in result.system_type


def test_anthropic_provider_judges_coverage():
    from eval_doctor.schemas import CoverageJudgment, CoverageJudgments

    judgments = CoverageJudgments(
        judgments=[
            CoverageJudgment(
                dimension_id="faithfulness", status="covered", rationale="ragas metric computed"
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


def test_default_provider_none_without_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert get_default_provider() is None


def test_default_provider_prefers_openai_when_only_openai_key(monkeypatch):
    import pytest

    pytest.importorskip("openai")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    provider = get_default_provider()
    assert provider is not None and provider.name == "openai"
