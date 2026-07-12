"""Deterministic repo scanner.

Walks a repo, detects AI-system signals from imports / code patterns /
filenames, and collects bounded evidence snippets. The evidence doubles as
the payload for optional LLM enrichment - the whole repo is never sent
anywhere.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Literal

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10: tomli is a declared dependency
    import tomli as tomllib

from .schemas import Evidence, ScanResult

SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    "env",
    ".env",
    ".tox",
    ".mypy_cache",
    ".ruff_cache",
    ".pytest_cache",
    "dist",
    "build",
    ".next",
    ".cache",
    "site-packages",
    ".idea",
    ".vscode",
}

CODE_EXTENSIONS = {".py", ".ts", ".tsx", ".js", ".jsx", ".ipynb"}
CONFIG_EXTENSIONS = {".yaml", ".yml", ".json", ".toml", ".cfg", ".ini"}
# Prose describes capabilities, it doesn't implement them: pattern matches in
# docs produced a false rag/tool_calling profile (ai-learning-coach's
# ARCHITECTURE.md and competency-model docs describe capabilities of *other*
# repos). Same principle as the SQL code-files-only rule.
PROSE_EXTENSIONS = {".md", ".txt"}
TEXT_EXTENSIONS = (
    CODE_EXTENSIONS
    | CONFIG_EXTENSIONS
    | PROSE_EXTENSIONS
    | {".jinja", ".jinja2", ".prompt"}
)

MAX_FILE_BYTES = 512_000
# Notebooks get a bigger cap: their JSON is dominated by output cells (base64
# images etc.) that _notebook_source strips anyway. rag-from-scratch's teaching
# notebooks are 0.7-1.5MB each and were all silently skipped, auditing a
# famous RAG repo as "nothing to audit".
MAX_NOTEBOOK_BYTES = 5_000_000
MAX_SNIPPET_CHARS = 240
MAX_EVIDENCE_PER_SIGNAL = 5
MAX_EVAL_FILE_CHARS = 20_000
MAX_UNKNOWN_IMPORTS = 30

# Import-name -> signal. Matched against `import x` / `from x import` in code,
# and against dependency names in config files (pyproject, package.json, ...).
IMPORT_SIGNALS: dict[str, str] = {
    "langchain": "framework:langchain",
    "langgraph": "framework:langgraph",
    "crewai": "framework:crewai",
    "llama_index": "framework:llamaindex",
    "llamaindex": "framework:llamaindex",
    "autogen": "framework:autogen",
    "dspy": "framework:dspy",
    "haystack": "framework:haystack",
    "semantic_kernel": "framework:semantic_kernel",
    "mcp": "framework:mcp",
    "fastmcp": "framework:mcp",
    "openai": "sdk:openai",
    "anthropic": "sdk:anthropic",
    "chromadb": "vector_db:chroma",
    "pinecone": "vector_db:pinecone",
    "qdrant_client": "vector_db:qdrant",
    "weaviate": "vector_db:weaviate",
    "faiss": "vector_db:faiss",
    "pgvector": "vector_db:pgvector",
    "lancedb": "vector_db:lancedb",
    "sentence_transformers": "embedding",
    "cohere": "reranking_or_embedding:cohere",
    "sqlalchemy": "sql",
    "psycopg2": "sql",
    "psycopg": "sql",
    "sqlite3": "sql",
    "duckdb": "sql",
    "pymysql": "sql",
    "playwright": "browser",
    "selenium": "browser",
    "duckduckgo_search": "web_search",
    "ddgs": "web_search",
    "tavily": "web_search",
    "serpapi": "web_search",
    "googlesearch": "web_search",
    "exa_py": "web_search",
    "mem0": "memory",
    "zep_python": "memory",
    "ragas": "eval_framework:ragas",
    "deepeval": "eval_framework:deepeval",
    "promptfoo": "eval_framework:promptfoo",
    "braintrust": "eval_framework:braintrust",
    "trulens": "eval_framework:trulens",
    "langsmith": "observability:langsmith",
    "phoenix": "observability:phoenix",
    "langfuse": "observability:langfuse",
}

# Lowercase substring -> signal. Matched against code/config/prompt content.
PATTERN_SIGNALS: dict[str, str] = {
    "@tool": "tool_calling",
    "input_schema": "tool_calling",
    "tool_choice": "tool_calling",
    "function_call": "tool_calling",
    "tools=[": "tool_calling",
    "tools = [": "tool_calling",
    "bind_tools": "tool_calling",
    "structuredtool": "tool_calling",
    # Vercel AI SDK (TypeScript): tool() helper + camelCase inputSchema.
    # ai-chatbot's real tool wiring was invisible to the Python-biased
    # patterns; it only detected via a string-literal coincidence.
    "import { tool }": "tool_calling",
    "inputschema:": "tool_calling",
    "retriever": "retrieval",
    "similarity_search": "retrieval",
    "vector_store": "retrieval",
    "vectorstore": "retrieval",
    "as_retriever": "retrieval",
    "embedding": "embedding",
    "embed_query": "embedding",
    "embed_documents": "embedding",
    "rerank": "reranking",
    "chunk_size": "chunking",
    "text_splitter": "chunking",
    "textsplitter": "chunking",
    "query_rewrit": "query_rewriting",
    "multi_query": "query_rewriting",
    "hyde": "query_rewriting",
    "system_prompt": "prompt_template",
    "systemprompt": "prompt_template",
    "prompt_template": "prompt_template",
    "prompttemplate": "prompt_template",
    "chat_prompt": "prompt_template",
    "conversationbuffermemory": "memory",
    "conversation_memory": "memory",
    "chat_history": "memory",
    "memory_store": "memory",
    "requests.get": "http_tool",
    "requests.post": "http_tool",
    "httpx.": "http_tool",
    "duckduckgosearch": "web_search",
    "tavilysearch": "web_search",
    "web_search": "web_search",
    "langchain_tracing_v2": "observability:langsmith",
    "langsmith": "observability:langsmith",
    "langfuse": "observability:langfuse",
}

REQUIREMENTS_FILE_RE = re.compile(r"^requirements[-\w.]*\.txt$")
REQUIREMENT_LINE_RE = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")

# Dependency names only count in dependency manifests. Matching them in
# arbitrary config/data files produced false capabilities: ai-learning-coach
# stores learner-evidence JSON records containing "chromadb"/"langchain"
# strings that describe *assessed* repos, not this repo's stack.
# pyproject.toml and package.json get full dependency parsing (unknown deps
# feed unknown_import evidence, like requirements*.txt); the rest are checked
# against the known tables only - lock files would flood unknown_import with
# transitive deps that don't state intent.
MANIFEST_FILENAMES = {
    "pyproject.toml",
    "package.json",
    "package-lock.json",
    "setup.cfg",
    "environment.yml",
    "environment.yaml",
}

# SQL query text: uppercase SELECT...FROM on one line, only in code files.
# Lowercase/prose matches ("select resources from those results" in docs,
# "must select from the planner's set" in a test string) and rule/data files
# describing SQL produced false sql capabilities (found via ai-learning-coach);
# the sql import signals remain the primary detector.
SQL_QUERY_RE = re.compile(r"\bSELECT\b[^;\n]{0,200}?\bFROM\b")

EVAL_DIR_NAMES = {"evals", "eval", "evaluations", "evaluation"}
# Generated artifacts, not eval definitions - keyword-matching model output
# text inside result dumps produces false coverage.
OUTPUT_DIR_NAMES = {"output", "outputs", "results", "artifacts", "runs", "logs"}
# Files under data directories are inputs/records, not implementation - they
# never feed capability signals (eval-file detection still applies: golden
# datasets legitimately live under data/). Counterexample: ai-learning-coach's
# data/ holds taxonomy YAML full of signal-pattern strings and JSON records of
# *assessed* repos, which read statically as a rag + tool_calling stack.
DATA_DIR_NAMES = {"data", "datasets"}
TEST_FILE_RE = re.compile(r"(^test_.*|.*_test)\.(py|ts|js)$")
IMPORT_RE = re.compile(r"^\s*(?:from|import)\s+([A-Za-z_][A-Za-z0-9_]*)", re.MULTILINE)

# Keywords that mark a test file as LLM-eval-related (vs ordinary unit tests).
EVAL_CONTENT_HINTS = [
    "faithfulness",
    "hallucination",
    "llm",
    "prompt",
    "completion",
    "rag",
    "retrieval",
    "agent",
    "eval",
    "judge",
    "golden",
    "assertion on model",
]


def _import_signal(module: str) -> str | None:
    """Match a module name against IMPORT_SIGNALS, tolerating suffixed
    packages like langchain_core / llama_index_core."""
    if module in IMPORT_SIGNALS:
        return IMPORT_SIGNALS[module]
    for key, signal in IMPORT_SIGNALS.items():
        if module.startswith(key + "_"):
            return signal
    return None


def _iter_files(repo: Path) -> list[Path]:
    files = []
    for path in sorted(repo.rglob("*")):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if not path.is_file() or path.suffix.lower() not in TEXT_EXTENSIONS:
            continue
        cap = MAX_NOTEBOOK_BYTES if path.suffix.lower() == ".ipynb" else MAX_FILE_BYTES
        try:
            if path.stat().st_size > cap:
                continue
        except OSError:
            continue
        files.append(path)
    return files


def _snippet(text: str, index: int) -> str:
    line_start = text.rfind("\n", 0, index) + 1
    line_end = text.find("\n", index)
    if line_end == -1:
        line_end = len(text)
    return text[line_start:line_end].strip()[:MAX_SNIPPET_CHARS]


def _notebook_source(raw: str) -> str:
    """Code-cell source of a Jupyter notebook, so import detection works on
    real code instead of the raw JSON wrapper. Markdown cells are dropped
    (prose there would only feed pattern false positives). Falls back to the
    raw text if the notebook doesn't parse."""
    try:
        cells = json.loads(raw)["cells"]
        sources = []
        for cell in cells:
            if cell.get("cell_type") != "code":
                continue
            src = cell.get("source", "")
            sources.append("".join(src) if isinstance(src, list) else src)
        return "\n".join(sources)
    except (json.JSONDecodeError, TypeError, KeyError):
        return raw


def _pyproject_deps(content: str) -> list[str] | None:
    """Dependency specifier strings from a pyproject.toml (PEP 621 and poetry
    tables), or None if it doesn't parse - the caller falls back to the
    known-table substring check."""
    try:
        data = tomllib.loads(content)
        project = data.get("project", {})
        specs = list(project.get("dependencies", []))
        for extra in project.get("optional-dependencies", {}).values():
            specs.extend(extra)
        poetry = data.get("tool", {}).get("poetry", {})
        tables = [poetry.get("dependencies", {}), poetry.get("dev-dependencies", {})]
        tables.extend(
            g.get("dependencies", {}) for g in poetry.get("group", {}).values()
        )
        for table in tables:
            specs.extend(name for name in table if name.lower() != "python")
    except (tomllib.TOMLDecodeError, TypeError, AttributeError):
        return None
    return [s for s in specs if isinstance(s, str)]


def _package_json_deps(content: str) -> list[str] | None:
    """Dependency names from a package.json, or None if it doesn't parse."""
    try:
        data = json.loads(content)
        deps = list(data.get("dependencies", {})) + list(
            data.get("devDependencies", {})
        )
    except (json.JSONDecodeError, TypeError, AttributeError):
        return None
    return [d for d in deps if isinstance(d, str)]


def _is_eval_file(rel_path: str, content: str) -> bool:
    # Prose is never an eval file, even inside an evals/ dir: pydantic-ai's
    # docs/evals/*.md (documentation about evals) classified as 144 eval
    # files, and doc text mentioning metric names would fake coverage.
    if Path(rel_path).suffix.lower() in PROSE_EXTENSIONS:
        return False
    parts = Path(rel_path).parts
    if any(p.lower() in OUTPUT_DIR_NAMES for p in parts[:-1]):
        return False
    if any(p.lower() in EVAL_DIR_NAMES for p in parts[:-1]):
        return True
    name = Path(rel_path).name.lower()
    if "eval" in name and Path(rel_path).suffix in CODE_EXTENSIONS | {
        ".yaml",
        ".yml",
        ".json",
    }:
        return True
    if TEST_FILE_RE.match(name):
        lower = content.lower()
        return sum(hint in lower for hint in EVAL_CONTENT_HINTS) >= 2
    return False


def scan_repo(
    repo_path: str | Path, evals_path: str | Path | None = None
) -> ScanResult:
    """Scan a repo and return detected signals, evidence, and eval files."""
    repo = Path(repo_path).resolve()
    if not repo.is_dir():
        raise FileNotFoundError(f"Not a directory: {repo}")

    result = ScanResult(repo_path=str(repo))
    signal_counts: dict[str, int] = {}

    def add_evidence(
        signal: str,
        path: str,
        kind: Literal["import", "pattern", "filename"],
        snippet: str,
    ) -> None:
        if signal not in result.signals:
            result.signals.append(signal)
        count = signal_counts.get(signal, 0)
        if count < MAX_EVIDENCE_PER_SIGNAL:
            result.evidence.append(
                Evidence(path=path, kind=kind, signal=signal, snippet=snippet)
            )
            signal_counts[signal] = count + 1

    files = _iter_files(repo)
    if evals_path is not None:
        evals_dir = Path(evals_path).resolve()
        if not evals_dir.is_dir():
            raise FileNotFoundError(f"Not a directory: {evals_dir}")
        extra = [f for f in _iter_files(evals_dir) if f not in files]
        files.extend(extra)

    # Module names that resolve to the repo itself (its packages/modules),
    # used to keep first-party imports out of unknown_import evidence.
    local_modules = {p.stem.lower() for p in files if p.suffix == ".py"}
    for path in files:
        try:
            rel_parts = path.relative_to(repo).parts
        except ValueError:
            rel_parts = (path.parent.name, path.name)
        for part in rel_parts[:-1]:
            local_modules.add(part.lower())
    # module name -> (rel path, snippet) for imports/deps no signal table knows.
    unknown_imports: dict[str, tuple[str, str]] = {}

    def note_unknown(module: str, path: str, snippet: str) -> None:
        module = module.lower()
        if module in sys.stdlib_module_names or module in local_modules:
            return
        unknown_imports.setdefault(module, (path, snippet))

    for path in files:
        try:
            content = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if path.suffix == ".ipynb":
            content = _notebook_source(content)
        result.files_scanned += 1
        try:
            rel = str(path.relative_to(repo))
        except ValueError:
            rel = str(path)
        lower = content.lower()
        # Data-dir files are records/inputs, never implementation: skip all
        # signal extraction, but still classify eval files below (golden
        # datasets legitimately live under data/).
        in_data_dir = any(p.lower() in DATA_DIR_NAMES for p in Path(rel).parts[:-1])

        if in_data_dir:
            pass
        elif path.suffix in CODE_EXTENSIONS:
            for module in IMPORT_RE.findall(content):
                signal = _import_signal(module.lower())
                if signal:
                    add_evidence(signal, rel, "import", f"import {module}")
                else:
                    note_unknown(module, rel, f"import {module}")
            sql_match = SQL_QUERY_RE.search(content)
            if sql_match:
                add_evidence(
                    "sql_query_text",
                    rel,
                    "pattern",
                    _snippet(content, sql_match.start()),
                )
        elif path.name.lower() in MANIFEST_FILENAMES:
            name = path.name.lower()
            if name == "pyproject.toml":
                deps = _pyproject_deps(content)
            elif name == "package.json":
                deps = _package_json_deps(content)
            else:
                deps = None
            if deps is None:
                for dep, signal in IMPORT_SIGNALS.items():
                    needle = dep.replace("_", "-")
                    if (
                        f'"{needle}"' in lower
                        or f"'{needle}'" in lower
                        or f'"{dep}"' in lower
                    ):
                        add_evidence(signal, rel, "pattern", f"dependency: {dep}")
            else:
                for raw in deps:
                    # npm scopes normalize into the prefix rule:
                    # @langchain/core -> langchain_core -> framework:langchain
                    match = REQUIREMENT_LINE_RE.match(raw.lstrip("@").replace("/", "-"))
                    if not match:
                        continue
                    dep = match.group(1).replace("-", "_").replace(".", "_")
                    signal = _import_signal(dep)
                    if signal:
                        add_evidence(signal, rel, "pattern", f"dependency: {raw}")
                    else:
                        note_unknown(dep, rel, f"dependency: {raw}")
        elif REQUIREMENTS_FILE_RE.match(path.name.lower()):
            for line in lower.splitlines():
                match = REQUIREMENT_LINE_RE.match(line)
                if not match:
                    continue
                dep = match.group(1).replace("-", "_").replace(".", "_")
                signal = _import_signal(dep)
                if signal:
                    add_evidence(
                        signal, rel, "pattern", f"dependency: {match.group(1)}"
                    )
                else:
                    note_unknown(dep, rel, f"dependency: {match.group(1)}")

        if not in_data_dir and path.suffix not in PROSE_EXTENSIONS:
            for needle, signal in PATTERN_SIGNALS.items():
                idx = lower.find(needle)
                if idx != -1:
                    add_evidence(signal, rel, "pattern", _snippet(content, idx))

        if _is_eval_file(rel, content):
            result.eval_files.append(rel)
            result.eval_file_contents[rel] = content[:MAX_EVAL_FILE_CHARS]
            add_evidence("existing_evals", rel, "filename", f"eval file: {rel}")

    # Imports/deps the signal tables don't know still go to the LLM as generic
    # evidence, so an unlisted framework degrades detection instead of hiding it.
    if unknown_imports:
        result.signals.append("unknown_import")
        for module in sorted(unknown_imports)[:MAX_UNKNOWN_IMPORTS]:
            ev_path, snippet = unknown_imports[module]
            kind = "import" if snippet.startswith("import ") else "pattern"
            result.evidence.append(
                Evidence(
                    path=ev_path, kind=kind, signal="unknown_import", snippet=snippet
                )
            )

    return result
