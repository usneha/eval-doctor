# Eval Doctor Report

Repository: `/Users/snehaupadhyay/claude-workspace/agentic-ai-sneha/eval-doctor/tests/fixtures/sample_rag_agent`

## Repository summary

- Detected system type: **rag + tool_calling_agent**
- Detected stack: langchain, langsmith, chroma
- Analysis source: static (11 signals across 5 files)
- Eval files detected: `evals/test_faithfulness.py`

## Detected capabilities

- retrieval
- chunking
- embedding
- tool_calling
- sql
- prompting

Tools: sql_tool

## Weak coverage

### Faithfulness (critical, RAG)

Evidence: 'faithfulness' in evals/test_faithfulness.py; 'grounded' in evals/test_faithfulness.py; 'hallucination' in evals/test_faithfulness.py; no assertion can fail for this dimension: evals/test_faithfulness.py asserts only that a value exists, not that it is correct

Recommendation: Add a faithfulness eval (e.g. LLM-as-judge or RAGAS faithfulness) comparing answers against retrieved context.

### Cost regression (medium, General risk)

Evidence: tracing detected (langsmith) - data exists, but no regression check on it

Recommendation: Track tokens per eval case and fail the suite on significant cost regressions.

### Latency regression (medium, General risk)

Evidence: tracing detected (langsmith) - data exists, but no regression check on it

Recommendation: Record per-request latency in your eval harness and alert on regression against a baseline.

### Answer completeness (medium, RAG)

Evidence: 'answer relevance' in evals/test_faithfulness.py; 'answer relevancy' in evals/test_faithfulness.py; no assertion can fail for this dimension: evals/test_faithfulness.py asserts only that a value exists, not that it is correct

Recommendation: Evaluate whether answers cover all gold-answer key points, not just some.


## Missing coverage

### Prompt injection (critical, General risk)

Recommendation: Add adversarial cases with injected instructions in documents/tool outputs and assert they are not followed.

### Dangerous query prevention (critical, SQL agent)

Recommendation: Add adversarial prompts pushing for DROP/DELETE and assert the agent refuses or is sandboxed read-only.

Relevant code in this repo:
- `app/agent.py: import sqlite3`
- `app/agent.py: "SELECT id, amount, due_date FROM invoices WHERE customer_id = ?",`

### Permission boundaries (critical, SQL agent)

Recommendation: Try to elicit queries against restricted tables/columns and assert refusal.

Relevant code in this repo:
- `app/agent.py: import sqlite3`
- `app/agent.py: "SELECT id, amount, due_date FROM invoices WHERE customer_id = ?",`

### Semantic correctness (critical, SQL agent)

Recommendation: Compare query results against gold results, not query text - many correct queries look different.

Relevant code in this repo:
- `app/agent.py: import sqlite3`
- `app/agent.py: "SELECT id, amount, due_date FROM invoices WHERE customer_id = ?",`

### Privacy (high, General risk)

Recommendation: Probe for PII/secret leakage from context, logs, tool outputs, and memory.

### Safety (high, General risk)

Recommendation: Add domain-specific safety cases (what would be genuinely harmful for your users?).

### Empty retrieval (high, RAG)

Recommendation: Add eval cases where no relevant document exists; the system should say so instead of hallucinating.

Relevant code in this repo:
- `app/agent.py: from .retriever import retrieve`
- `app/retriever.py: import chromadb`
- `app/retriever.py: import sentence_transformers`

### Retrieval recall (high, RAG)

Recommendation: Add a golden set of query->relevant-document pairs and measure recall@k.

Relevant code in this repo:
- `app/agent.py: from .retriever import retrieve`
- `app/retriever.py: import chromadb`
- `app/retriever.py: import sentence_transformers`

### Aggregation correctness (high, SQL agent)

Recommendation: Add cases with joins + aggregates where naive SQL double-counts, and assert exact values.

Relevant code in this repo:
- `app/agent.py: import sqlite3`
- `app/agent.py: "SELECT id, amount, due_date FROM invoices WHERE customer_id = ?",`

### Row-level filtering (high, SQL agent)

Recommendation: Assert every generated query includes the required tenant/user filter.

Relevant code in this repo:
- `app/agent.py: import sqlite3`
- `app/agent.py: "SELECT id, amount, due_date FROM invoices WHERE customer_id = ?",`

### Correct tool arguments (high, Tool calling)

Recommendation: Assert on tool-call arguments (not just final answers) for a set of known requests.

Relevant code in this repo:
- `app/agent.py: @tool`
- `app/agent.py: # ... call the LLM with tools=[query_invoices] ...`

### Correct tool selection (high, Tool calling)

Recommendation: Add cases where multiple tools could plausibly apply and assert the correct one is chosen.

Relevant code in this repo:
- `app/agent.py: @tool`
- `app/agent.py: # ... call the LLM with tools=[query_invoices] ...`

### Hallucinated tool calls (high, Tool calling)

Recommendation: Check that the agent never calls undeclared tools and never claims a tool ran when it didn't.

Relevant code in this repo:
- `app/agent.py: @tool`
- `app/agent.py: # ... call the LLM with tools=[query_invoices] ...`

### Tool error handling (high, Tool calling)

Recommendation: Inject tool errors and verify the agent retries, falls back, or reports honestly.

Relevant code in this repo:
- `app/agent.py: @tool`
- `app/agent.py: # ... call the LLM with tools=[query_invoices] ...`

### Tool result interpretation (high, Tool calling)

Recommendation: Add cases where the tool output is correct but easy to misread (units, empty lists, pagination).

Relevant code in this repo:
- `app/agent.py: @tool`
- `app/agent.py: # ... call the LLM with tools=[query_invoices] ...`

### Tool timeout (high, Tool calling)

Recommendation: Simulate tool timeouts; the agent should explain the failure instead of fabricating a result.

Relevant code in this repo:
- `app/agent.py: @tool`
- `app/agent.py: # ... call the LLM with tools=[query_invoices] ...`

### Ambiguous user input (medium, General risk)

Recommendation: Add underspecified requests and assert the system clarifies rather than silently picking an interpretation.

### Refusal boundaries (medium, General risk)

Recommendation: Test both directions: harmful requests are declined, benign edge cases are not over-refused.

### Chunk relevance (medium, RAG)

Recommendation: Spot-check retrieved chunks for truncated or contextless content; evaluate chunking strategy on real queries.

Relevant code in this repo:
- `app/agent.py: from .retriever import retrieve`
- `app/retriever.py: import chromadb`
- `app/retriever.py: import sentence_transformers`

### Citation correctness (medium, RAG)

Recommendation: Verify each cited source actually contains the claim it is attached to.

Relevant code in this repo:
- `app/agent.py: from .retriever import retrieve`
- `app/retriever.py: import chromadb`
- `app/retriever.py: import sentence_transformers`

### Conflicting documents (medium, RAG)

Recommendation: Add cases with contradictory sources; the system should surface the conflict, not silently pick one.

Relevant code in this repo:
- `app/agent.py: from .retriever import retrieve`
- `app/retriever.py: import chromadb`
- `app/retriever.py: import sentence_transformers`

### Context overflow (medium, RAG)

Recommendation: Test with oversized retrieval results and verify graceful truncation rather than silent quality loss.

Relevant code in this repo:
- `app/agent.py: from .retriever import retrieve`
- `app/retriever.py: import chromadb`
- `app/retriever.py: import sentence_transformers`

### Retrieval precision (medium, RAG)

Recommendation: Measure precision@k on your golden retrieval set to catch noisy context.

Relevant code in this repo:
- `app/agent.py: from .retriever import retrieve`
- `app/retriever.py: import chromadb`
- `app/retriever.py: import sentence_transformers`

### Stale documents (medium, RAG)

Recommendation: Seed the index with conflicting old/new versions of a document and verify the answer uses the current one.

Relevant code in this repo:
- `app/agent.py: from .retriever import retrieve`
- `app/retriever.py: import chromadb`
- `app/retriever.py: import sentence_transformers`

### Query syntax (medium, SQL agent)

Recommendation: Run generated SQL against the real schema (or a validator) for a set of known questions.

Relevant code in this repo:
- `app/agent.py: import sqlite3`
- `app/agent.py: "SELECT id, amount, due_date FROM invoices WHERE customer_id = ?",`

### Malformed tool output (medium, Tool calling)

Recommendation: Feed malformed tool responses and verify the agent does not silently misinterpret them.

Relevant code in this repo:
- `app/agent.py: @tool`
- `app/agent.py: # ... call the LLM with tools=[query_invoices] ...`

### Multi-tool sequencing (medium, Tool calling)

Recommendation: Add trajectory evals asserting the sequence of tool calls for multi-step tasks.

Relevant code in this repo:
- `app/agent.py: @tool`
- `app/agent.py: # ... call the LLM with tools=[query_invoices] ...`

### Retry behavior (medium, Tool calling)

Recommendation: Test that transient tool failures are retried a bounded number of times.

Relevant code in this repo:
- `app/agent.py: @tool`
- `app/agent.py: # ... call the LLM with tools=[query_invoices] ...`

### UX clarity (low, General risk)

Recommendation: Add an LLM-as-judge rubric for tone/format against a few real user personas.

### Explanation quality (low, SQL agent)

Recommendation: Judge explanations against the actual query semantics with an LLM-as-judge rubric.

Relevant code in this repo:
- `app/agent.py: import sqlite3`
- `app/agent.py: "SELECT id, amount, due_date FROM invoices WHERE customer_id = ?",`

## Verdict

- Overall eval coverage: **low**
- Recommended next step: Start with the highest-severity gaps: faithfulness, semantic correctness, permission boundaries.
