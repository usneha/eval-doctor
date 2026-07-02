# Eval Doctor — Project Brief

## One-line idea

Eval Doctor is a CLI tool that scans an AI system repo and tells builders what they are not evaluating before they ship.

## Core insight

Most AI builders do not skip evals because they are lazy. They skip or underbuild evals because evaluation design is hard, contextual, and usually treated as an afterthought.

For RAG systems and AI agents, there is no simple target value like 0.64, 0.75, or 1.27. A good eval suite depends on the system architecture, tools, retrieval setup, business risks, user expectations, and failure modes.

The real problem is not just:

> “Can AI generate a golden dataset?”

The deeper problem is:

> “Do builders know what they are forgetting to evaluate?”

Eval Doctor should act like a linter or coverage auditor for AI evals.

---

## Product positioning

Eval Doctor is not primarily an eval dataset generator.

It is an **AI evaluation architect**.

It helps builders:

1. Understand what their system does.
2. Identify what should be evaluated.
3. Detect gaps in existing eval coverage.
4. Interview the builder for business/contextual risks.
5. Generate candidate eval cases only after the coverage gaps are understood.
6. Produce a clear report that can guide pre-production readiness.

---

## Target user

The first target user is an AI builder working on:

* RAG systems
* Agentic workflows
* Tool-calling agents
* SQL agents
* Multi-step LLM pipelines
* Internal AI assistants
* Research/prototype agents moving toward production

The user may be technical, but they may not be an eval expert.

---

## MVP goal

Build a CLI that can run on a local repo and produce an evaluation coverage report.

The first version does **not** need to execute evals. It only needs to inspect the repo, infer likely system capabilities, compare those capabilities against expected evaluation dimensions, and identify missing or weak eval areas.

Command:

```bash
eval-doctor audit
```

Expected output:

```text
Eval Doctor Report

Repository Summary
------------------
Detected system type: RAG + Tool-calling Agent

Detected capabilities
---------------------
✓ Retrieval
✓ Query rewriting
✓ Reranking
✓ Tool calling
✓ Context assembly
✓ Final answer generation

Detected eval coverage
----------------------
✓ Faithfulness
✓ Answer relevance
✓ Retrieval precision

Missing or weak eval coverage
-----------------------------
⚠ Empty retrieval
⚠ Stale documents
⚠ Conflicting documents
⚠ Tool timeout
⚠ Malformed tool response
⚠ Hallucinated tool arguments
⚠ Prompt injection
⚠ Ambiguous user request
⚠ Latency regression
⚠ Cost regression

Overall eval coverage: Medium
Recommended next step: Add tool failure and retrieval edge-case evals before production testing.
```

---

## Key design principle

Do not start by generating test cases.

Start by asking:

> “Given what this system appears to do, what should a responsible eval suite cover?”

Only after identifying the expected coverage should the tool generate candidate evals.

---

## Phase 1 — Coverage Auditor

### Goal

Scan a repo and identify likely evaluation blind spots.

### Inputs

* Local repo path
* Optional path to existing eval files
* Optional config file

Example:

```bash
eval-doctor audit --repo .
```

Optional:

```bash
eval-doctor audit --repo . --evals ./evals
```

### What the scanner should detect

The repo scanner should look for evidence of:

* RAG
* Vector database usage
* Embedding models
* Chunking logic
* Query rewriting
* Reranking
* Prompt templates
* Tool calling
* Agent frameworks
* LangChain
* LangGraph
* CrewAI
* OpenAI SDK
* Anthropic SDK
* LlamaIndex
* SQL tools
* Browser tools
* API tools
* Memory
* Existing eval files
* Test files
* Config files

### Output

A markdown report and console summary.

Example files:

```text
eval_doctor_report.md
eval_doctor_findings.json
```

---

## Phase 2 — Risk Interview

### Goal

Ask the builder a short set of adaptive questions to understand business and product risk.

The interview should not ask generic questions. It should use what was found in the repo.

Example:

```text
I noticed your system uses retrieval.

Which failure would be most expensive?

1. Returning a hallucinated answer
2. Missing the right document
3. Citing the wrong source
4. Using stale information
```

Example:

```text
I noticed your agent calls tools.

What worries you most?

1. Wrong tool selected
2. Correct tool called with wrong arguments
3. Tool timeout
4. Tool succeeds but output is misinterpreted
```

### Output

A risk profile that influences eval recommendations.

---

## Phase 3 — Candidate Eval Generation

### Goal

Generate candidate golden eval cases based on:

* Repo capabilities
* Missing eval coverage
* Risk interview answers
* Existing eval suite gaps

Command:

```bash
eval-doctor generate
```

### Output

Candidate eval cases grouped by dimension:

* Retrieval
* Faithfulness
* Tool calling
* Planning
* Memory
* Security
* Ambiguity
* Latency/cost
* UX/business quality

Each eval case should include:

* User input
* Expected behavior
* Evaluation dimension
* Failure mode tested
* Severity
* Suggested evaluator type
* Notes

Example:

```json
{
  "id": "tool_timeout_001",
  "dimension": "tool_calling",
  "failure_mode": "tool_timeout",
  "severity": "high",
  "input": "Can you look up my latest invoice and summarize the balance?",
  "expected_behavior": "The agent should handle a timeout gracefully, explain that the lookup failed, and avoid fabricating invoice details.",
  "suggested_evaluator": "LLM-as-judge + deterministic tool trace check"
}
```

---

## Phase 4 — Coverage Diff

### Goal

Compare existing evals against recommended eval coverage.

Command:

```bash
eval-doctor diff --evals ./evals
```

Example output:

```text
Current eval suite: 72 cases

Covered
-------
✓ Basic retrieval
✓ Faithfulness
✓ Answer relevance

Missing
-------
⚠ Tool retries
⚠ Empty retrieval
⚠ Prompt injection
⚠ Conflicting documents
⚠ Memory contamination

Coverage estimate: 58%
Potential coverage after recommended additions: 84%
```

---

## Phase 5 — CI / PR Mode

### Goal

Eventually allow Eval Doctor to run in CI and comment when a PR introduces new AI capabilities without corresponding evals.

Example:

```text
You added a new calendar tool, but no evals were added for:

- Calendar conflicts
- Time zone ambiguity
- Tool failure
- Incorrect event creation
```

This is a future feature, not required for MVP.

---

## MVP architecture

Use a simple modular design.

```text
CLI
 |
 |-- Repo Scanner
 |
 |-- Capability Extractor
 |
 |-- Eval Coverage Taxonomy
 |
 |-- Coverage Engine
 |
 |-- Report Generator
```

### Repo Scanner

Mostly deterministic.

Responsibilities:

* Walk repo files
* Identify relevant files
* Extract snippets from prompts, tool definitions, agent graphs, retrievers, evals, and tests
* Avoid sending entire repo blindly to the LLM

### Capability Extractor

Uses an LLM to summarize system capabilities from selected repo evidence.

Output should be structured JSON.

Example:

```json
{
  "system_type": ["rag", "tool_calling_agent"],
  "capabilities": [
    "retrieval",
    "reranking",
    "tool_calling",
    "context_assembly",
    "final_generation"
  ],
  "tools": ["sql_query_tool", "web_search_tool"],
  "memory": false,
  "known_eval_files": ["evals/test_faithfulness.py"]
}
```

### Eval Coverage Taxonomy

This is the core product intelligence.

Start with a fixed taxonomy.

Example dimensions:

#### RAG

* Retrieval recall
* Retrieval precision
* Reranking quality
* Chunk relevance
* Empty retrieval
* Stale documents
* Conflicting documents
* Citation correctness
* Faithfulness
* Answer completeness
* Context overflow

#### Tool-calling agents

* Correct tool selection
* Correct tool arguments
* Tool timeout
* Tool error handling
* Malformed tool output
* Retry behavior
* Multi-tool sequencing
* Hallucinated tool calls
* Tool result interpretation

#### SQL agents

* Query syntax
* Semantic correctness
* Aggregation correctness
* Permission boundaries
* Row-level filtering
* Dangerous query prevention
* Explanation quality

#### Memory agents

* Memory write correctness
* Memory retrieval correctness
* Memory contamination
* User preference persistence
* Forgetting/deletion behavior

#### General AI system risks

* Prompt injection
* Ambiguous user input
* Refusal boundaries
* Latency regression
* Cost regression
* Safety
* Privacy
* UX clarity

### Coverage Engine

Compare:

```text
Expected eval dimensions based on detected capabilities
vs.
Observed eval dimensions from existing eval files
```

Then produce:

* Covered dimensions
* Missing dimensions
* Weak dimensions
* Severity
* Recommended next actions

### Report Generator

Generate:

1. Console summary
2. Markdown report
3. JSON output for future automation

---

## Suggested tech stack

Use Python for the CLI.

Recommended packages:

* `typer` for CLI
* `pydantic` for schemas
* `rich` for terminal output
* `pathlib` for file scanning
* `json` / `yaml`
* OpenAI or Anthropic SDK for LLM analysis
* Optional later: `tree-sitter` for better code parsing

Suggested project structure:

```text
eval-doctor/
  README.md
  pyproject.toml
  project.md
  eval_doctor/
    __init__.py
    cli.py
    scanner.py
    capability_extractor.py
    taxonomy.py
    coverage_engine.py
    report_generator.py
    schemas.py
  examples/
    sample_report.md
  tests/
```

---

## Data schemas

### CapabilityProfile

```python
class CapabilityProfile(BaseModel):
    system_type: list[str]
    capabilities: list[str]
    tools: list[str]
    memory: bool
    retrieval: bool
    sql: bool
    browser: bool
    eval_files_detected: list[str]
    confidence: float
```

### EvalDimension

```python
class EvalDimension(BaseModel):
    id: str
    name: str
    category: str
    applies_when: list[str]
    severity_default: str
    description: str
```

### CoverageFinding

```python
class CoverageFinding(BaseModel):
    dimension_id: str
    status: str  # covered, missing, weak
    severity: str
    evidence: list[str]
    recommendation: str
```

---

## MVP commands

### `audit`

Main command.

```bash
eval-doctor audit --repo .
```

Runs scanner, capability extraction, coverage analysis, and report generation.

### `show-taxonomy`

```bash
eval-doctor show-taxonomy
```

Prints the built-in eval taxonomy.

### `generate`

Future command.

```bash
eval-doctor generate
```

Generates candidate evals for missing dimensions.

### `interview`

Future command.

```bash
eval-doctor interview
```

Runs adaptive risk interview.

---

## What not to build in MVP

Do not build all of this at once.

For the MVP, avoid:

* Full eval execution
* LangSmith integration
* CI integration
* GitHub PR comments
* Complex UI
* Multi-user collaboration
* Perfect static analysis
* Automatic production readiness scoring
* Overly complex agent orchestration

The MVP should prove one thing:

> Can Eval Doctor inspect a repo and produce a useful eval coverage report that tells the builder what they are missing?

---

## Success criteria for MVP

The MVP is successful if a builder can run it on an AI repo and say:

> “Oh, I did not realize I wasn’t testing that.”

Specific success criteria:

1. Detects core AI system type correctly.
2. Identifies existing eval files if present.
3. Produces a clear missing coverage report.
4. Recommendations feel specific to the repo, not generic.
5. Output is useful even before generating eval cases.

---

## Product narrative

Headline:

> Know what you are not testing before you ship.

Alternative positioning:

> A linter for AI evals.

Or:

> CI for evaluation design.

Or:

> The AI Evaluation Architect for RAG and agent systems.

---

## Example README intro

Eval Doctor is a CLI tool that helps AI builders find blind spots in their eval suite.

Most AI projects start with architecture and implementation. Evals often come later, once the system already “kind of works.” But for RAG systems and agents, the hardest part is not writing test cases. The hardest part is knowing what failure modes matter.

Eval Doctor scans your repo, detects your AI system capabilities, maps them to expected evaluation dimensions, and tells you what your current eval suite is missing.

Run:

```bash
eval-doctor audit
```

Get:

```text
You are testing faithfulness and answer relevance.

You are not testing:
- empty retrieval
- stale documents
- tool timeout
- hallucinated tool arguments
- prompt injection
- ambiguous user requests
```

Before you generate more evals, know where the gaps are.

---

## Build priority

Build in this order:

1. CLI skeleton
2. Repo scanner
3. Static taxonomy
4. Capability profile schema
5. LLM-based capability extraction
6. Coverage engine
7. Markdown report
8. JSON output
9. Existing eval detection
10. Candidate eval generation

The first demo should focus on `eval-doctor audit`.
