from pathlib import Path

from eval_doctor.capability_extractor import capability_tags, extract_static
from eval_doctor.scanner import scan_repo
from eval_doctor.schemas import ScanResult

FIXTURE = Path(__file__).parent / "fixtures" / "sample_rag_agent"


def test_fixture_profile():
    profile = extract_static(scan_repo(FIXTURE))
    assert profile.retrieval
    assert profile.sql
    assert "rag" in profile.system_type
    assert "tool_calling_agent" in profile.system_type
    assert "retrieval" in profile.capabilities
    assert "tool_calling" in profile.capabilities
    assert "sql_tool" in profile.tools
    assert profile.eval_files_detected == ["evals/test_faithfulness.py"]
    assert profile.source == "static"


def test_empty_scan_gives_empty_profile():
    profile = extract_static(ScanResult(repo_path="/tmp/nothing"))
    assert profile.capabilities == []
    assert profile.system_type == []


def test_web_search_maps_to_web_grounding_not_retrieval():
    scan = ScanResult(repo_path="/tmp/x", signals=["web_search", "tool_calling"])
    profile = extract_static(scan)
    assert "web_grounding" in profile.capabilities
    assert "web_search_tool" in profile.tools
    assert not profile.retrieval
    assert "rag" not in profile.system_type
    assert "web_grounding" in capability_tags(profile)


def test_http_calls_alone_are_not_tool_calling():
    # shikhu counterexample: its requests.post calls the LLM provider (the
    # model call itself, not a tool the model invokes), yet it profiled as a
    # tool_calling_agent with 9 tool dims.
    scan = ScanResult(repo_path="/tmp/x", signals=["http_tool", "sdk:anthropic"])
    profile = extract_static(scan)
    assert "tool_calling" not in profile.capabilities
    assert "tool_calling_agent" not in profile.system_type
    assert profile.tools == []
    assert profile.system_type == ["llm_pipeline"]


def test_app_storage_sql_is_not_a_sql_capability():
    # shikhu counterexample: sqlite3 is its coverage.db app storage with
    # hand-written queries, yet 8 SQL-agent dims (4 critical) hijacked the
    # top recommendation.
    scan = ScanResult(
        repo_path="/tmp/x", signals=["sql", "sql_query_text", "sdk:anthropic"]
    )
    profile = extract_static(scan)
    assert not profile.sql
    assert "sql" not in capability_tags(profile)
    assert "sql_agent" not in profile.system_type
    assert profile.system_type == ["llm_pipeline"]


def test_sql_wired_as_tool_keeps_sql_capability():
    scan = ScanResult(repo_path="/tmp/x", signals=["sql", "tool_calling"])
    profile = extract_static(scan)
    assert profile.sql
    assert "sql_tool" in profile.tools
    assert "sql" in capability_tags(profile)
    assert "tool_calling_agent" in profile.system_type


def test_capability_tags_include_flags():
    profile = extract_static(scan_repo(FIXTURE))
    tags = capability_tags(profile)
    assert {"retrieval", "tool_calling", "sql"} <= tags
    assert "memory" not in tags
