from pathlib import Path

from eval_doctor.scanner import scan_repo

FIXTURE = Path(__file__).parent / "fixtures" / "sample_rag_agent"


def test_detects_retrieval_signals():
    result = scan_repo(FIXTURE)
    assert "vector_db:chroma" in result.signals
    assert "embedding" in result.signals
    assert "chunking" in result.signals
    assert "retrieval" in result.signals


def test_detects_tool_and_sql_signals():
    result = scan_repo(FIXTURE)
    assert "tool_calling" in result.signals
    assert "sql" in result.signals
    assert "framework:langchain" in result.signals
    assert "prompt_template" in result.signals


def test_detects_eval_files_with_contents():
    result = scan_repo(FIXTURE)
    assert result.eval_files == ["evals/test_faithfulness.py"]
    content = result.eval_file_contents["evals/test_faithfulness.py"]
    assert "faithfulness" in content.lower()


def test_evidence_is_bounded_and_has_paths():
    result = scan_repo(FIXTURE)
    assert result.files_scanned >= 4
    for ev in result.evidence:
        assert ev.path
        assert ev.signal in result.signals
    per_signal = {}
    for ev in result.evidence:
        per_signal[ev.signal] = per_signal.get(ev.signal, 0) + 1
    assert all(count <= 5 for count in per_signal.values())


def test_detects_dependencies_in_requirements_txt():
    result = scan_repo(FIXTURE)
    assert "observability:langsmith" in result.signals
    req_evidence = [e for e in result.evidence if e.path == "requirements.txt"]
    signals = {e.signal for e in req_evidence}
    assert "framework:langchain" in signals
    assert "vector_db:chroma" in signals


def test_output_artifacts_are_not_eval_files():
    from eval_doctor.scanner import _is_eval_file

    assert not _is_eval_file(
        "output/rag_eval.json", '{"answer": "use good formatting"}'
    )
    assert not _is_eval_file("results/eval_run_2.json", "{}")
    assert _is_eval_file("evals/test_faithfulness.py", "")


def test_notebook_code_cells_are_parsed(tmp_path):
    import json

    nb = {
        "cells": [
            {"cell_type": "markdown", "source": ["# uses a retriever, honest"]},
            {
                "cell_type": "code",
                "source": ["import chromadb\n", "client = chromadb.Client()\n"],
            },
        ]
    }
    (tmp_path / "rag_demo.ipynb").write_text(json.dumps(nb))
    result = scan_repo(tmp_path)
    # Import detection now works inside notebooks...
    assert "vector_db:chroma" in result.signals
    # ...and markdown-cell prose does not feed pattern matching.
    assert "retrieval" not in result.signals


def test_broken_notebook_falls_back_to_raw_text(tmp_path):
    (tmp_path / "broken.ipynb").write_text("not json { import chromadb")
    result = scan_repo(tmp_path)  # must not crash
    assert result.files_scanned == 1


def test_web_search_signals(tmp_path):
    (tmp_path / "graph.py").write_text(
        "from langchain_community.tools import DuckDuckGoSearchRun\n"
    )
    (tmp_path / "other.py").write_text("import tavily\n")
    result = scan_repo(tmp_path)
    assert "web_search" in result.signals
    kinds = {e.kind for e in result.evidence if e.signal == "web_search"}
    assert kinds == {"pattern", "import"}  # class-name pattern + direct import


def test_unknown_imports_become_generic_evidence(tmp_path):
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "main.py").write_text(
        "import os\nimport pydantic_ai\nfrom app import helpers\n"
    )
    (tmp_path / "app" / "helpers.py").write_text("")
    (tmp_path / "requirements.txt").write_text("smolagents>=1.0\n")

    result = scan_repo(tmp_path)
    unknown = {e.snippet for e in result.evidence if e.signal == "unknown_import"}
    assert "import pydantic_ai" in unknown  # not in the signal tables
    assert "dependency: smolagents" in unknown  # unmatched manifest dep
    assert "import os" not in unknown  # stdlib
    assert "import app" not in unknown  # repo-local module
    assert "unknown_import" in result.signals


def test_known_imports_are_not_duplicated_as_unknown():
    result = scan_repo(FIXTURE)
    unknown = [e for e in result.evidence if e.signal == "unknown_import"]
    known_signals = {e.signal for e in result.evidence}
    assert "framework:langchain" in known_signals
    assert all("langchain" not in e.snippet for e in unknown)


def test_sql_text_requires_select_from_in_code(tmp_path):
    # Real counterexamples from ai-learning-coach: prose and detection-rule
    # data files must not read as SQL usage.
    (tmp_path / "ARCHITECTURE.md").write_text(
        "The agent must select resources from those results before calling this tool."
    )
    (tmp_path / "signals.yaml").write_text('- pattern: "select .* from users"\n')
    (tmp_path / "notes.py").write_text(
        '# we select the best option\nmsg = "coach must select from the eligible set"\n'
    )
    result = scan_repo(tmp_path)
    assert "sql_query_text" not in result.signals


def test_sql_text_detected_in_code():
    result = scan_repo(FIXTURE)  # agent.py holds a real SELECT ... FROM string
    assert "sql_query_text" in result.signals
    ev = next(e for e in result.evidence if e.signal == "sql_query_text")
    assert ev.path == "app/agent.py"
    assert "SELECT" in ev.snippet


def test_prose_docs_do_not_feed_pattern_signals(tmp_path):
    # ai-learning-coach counterexample: ARCHITECTURE.md and competency-model
    # docs describe capabilities of *other* repos, statically reading as a
    # rag + tool_calling stack.
    (tmp_path / "ARCHITECTURE.md").write_text(
        'Tools use "input_schema" and tools=[...]; retrieval uses a retriever and a rerank step.'
    )
    (tmp_path / "app.py").write_text("retriever = index.as_retriever()\n")
    result = scan_repo(tmp_path)
    assert "retrieval" in result.signals
    assert {e.path for e in result.evidence if e.signal == "retrieval"} == {"app.py"}
    assert "tool_calling" not in result.signals
    assert "reranking" not in result.signals


def test_dependency_names_only_count_in_manifests(tmp_path):
    # ai-learning-coach counterexample: learner-evidence JSON records quote
    # "chromadb"/"langchain" while describing assessed repos.
    (tmp_path / "record.json").write_text('{"deps": ["chromadb", "langchain"]}')
    assert "vector_db:chroma" not in scan_repo(tmp_path).signals
    (tmp_path / "package.json").write_text('{"dependencies": {"langchain": "^0.2"}}')
    result = scan_repo(tmp_path)
    assert "framework:langchain" in result.signals
    assert "vector_db:chroma" not in result.signals  # still only in record.json


def test_data_dir_files_do_not_feed_signals(tmp_path):
    learners = tmp_path / "data" / "learners"
    learners.mkdir(parents=True)
    (learners / "evidence.json").write_text(
        '{"snippet": "import chromadb", "note": "wires the vector_store into a retriever"}'
    )
    (learners / "dump.py").write_text("import chromadb\nretriever = x.as_retriever()\n")
    result = scan_repo(tmp_path)
    assert "vector_db:chroma" not in result.signals
    assert "retrieval" not in result.signals
    assert "unknown_import" not in result.signals


def test_pyproject_deps_fully_parsed(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        "[project]\n"
        'dependencies = ["langchain>=0.2", "some-novel-framework[extra]>=1.0"]\n'
        "[project.optional-dependencies]\n"
        'dev = ["chromadb"]\n'
    )
    result = scan_repo(tmp_path)
    assert "framework:langchain" in result.signals
    assert "vector_db:chroma" in result.signals  # optional-dependencies count
    unknown = {e.snippet for e in result.evidence if e.signal == "unknown_import"}
    assert "dependency: some-novel-framework[extra]>=1.0" in unknown


def test_pyproject_poetry_deps_parsed(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        "[tool.poetry.dependencies]\n"
        'python = "^3.10"\n'
        'chromadb = "^0.5"\n'
        'novel-lib = "^1.0"\n'
    )
    result = scan_repo(tmp_path)
    assert "vector_db:chroma" in result.signals
    unknown = {e.snippet for e in result.evidence if e.signal == "unknown_import"}
    assert "dependency: novel-lib" in unknown
    assert not any("python" in s for s in unknown)  # interpreter pin, not a dep


def test_package_json_deps_fully_parsed(tmp_path):
    (tmp_path / "package.json").write_text(
        '{"dependencies": {"@langchain/core": "^0.3", "left-pad": "^1.0"},'
        ' "devDependencies": {"braintrust": "^0.0.1"}}'
    )
    result = scan_repo(tmp_path)
    assert "framework:langchain" in result.signals  # @langchain/core via prefix rule
    assert "eval_framework:braintrust" in result.signals  # devDependencies count
    unknown = {e.snippet for e in result.evidence if e.signal == "unknown_import"}
    assert "dependency: left-pad" in unknown


def test_lock_files_stay_known_table_only(tmp_path):
    # Parsing lock files would flood unknown_import with transitive deps.
    (tmp_path / "package-lock.json").write_text(
        '{"packages": {"node_modules/chromadb": {}, "node_modules/left-pad": {}},'
        ' "dependencies": {"chromadb": {}, "left-pad": {}}}'
    )
    result = scan_repo(tmp_path)
    assert "vector_db:chroma" in result.signals
    assert "unknown_import" not in result.signals


def test_malformed_pyproject_falls_back_to_known_tables(tmp_path):
    (tmp_path / "pyproject.toml").write_text('dependencies = ["chromadb" broken toml\n')
    result = scan_repo(tmp_path)
    assert "vector_db:chroma" in result.signals
    assert "unknown_import" not in result.signals


def test_large_notebooks_still_scanned(tmp_path):
    # rag-from-scratch counterexample: teaching notebooks are 0.7-1.5MB of
    # mostly output cells; the flat 512KB cap skipped them all, so a famous
    # RAG repo audited as "nothing to audit".
    import json

    nb = {
        "cells": [
            {"cell_type": "code", "source": ["import chromadb\n"]},
            {
                "cell_type": "code",
                "outputs": [{"data": {"image/png": "x" * 800_000}}],
                "source": [],
            },
        ]
    }
    (tmp_path / "lesson.ipynb").write_text(json.dumps(nb))
    assert (tmp_path / "lesson.ipynb").stat().st_size > 512_000
    result = scan_repo(tmp_path)
    assert "vector_db:chroma" in result.signals


def test_vercel_ai_sdk_tool_wiring_detected(tmp_path):
    # ai-chatbot counterexample: TypeScript AI SDK tool wiring was invisible
    # to the Python-biased patterns.
    (tmp_path / "get-weather.ts").write_text(
        'import { tool } from "ai";\n'
        "export const getWeather = tool({\n"
        "  inputSchema: z.object({ city: z.string() }),\n"
        "});\n"
    )
    result = scan_repo(tmp_path)
    assert "tool_calling" in result.signals


def test_prose_files_are_never_eval_files(tmp_path):
    # pydantic-ai counterexample: docs/evals/*.md (documentation about evals)
    # classified as eval files, and doc prose naming metrics fakes coverage.
    docs = tmp_path / "docs" / "evals"
    docs.mkdir(parents=True)
    (docs / "overview.md").write_text(
        "We measure context recall and context precision."
    )
    (docs / "golden.json").write_text('[{"input": "q", "expected": "a"}]')
    result = scan_repo(tmp_path)
    assert result.eval_files == ["docs/evals/golden.json"]  # data yes, prose no


def test_mcp_imports_recognized(tmp_path):
    # shikhu counterexample: mcp/fastmcp landed in unknown_import noise.
    (tmp_path / "server.py").write_text("from fastmcp import FastMCP\n")
    (tmp_path / "pyproject.toml").write_text(
        '[project]\ndependencies = ["mcp[cli]>=1.0"]\n'
    )
    result = scan_repo(tmp_path)
    assert "framework:mcp" in result.signals
    assert "unknown_import" not in result.signals


def test_eval_files_still_detected_under_data(tmp_path):
    golden = tmp_path / "data" / "evals"
    golden.mkdir(parents=True)
    (golden / "golden_eval.json").write_text('[{"input": "q", "expected": "a"}]')
    result = scan_repo(tmp_path)
    assert "data/evals/golden_eval.json" in result.eval_files


def test_missing_repo_raises():
    import pytest

    with pytest.raises(FileNotFoundError):
        scan_repo(FIXTURE / "does_not_exist")
