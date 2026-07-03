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


def test_capability_tags_include_flags():
    profile = extract_static(scan_repo(FIXTURE))
    tags = capability_tags(profile)
    assert {"retrieval", "tool_calling", "sql"} <= tags
    assert "memory" not in tags
