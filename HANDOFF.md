# Eval Doctor — Handoff

_Last updated: 2026-07-02_

## What this is

CLI that scans an AI-system repo, infers capabilities, compares them against a built-in
40-dimension eval taxonomy, and reports what the builder is **not** evaluating.
"A linter for AI evals." Full product vision: `# Eval Doctor — Project Brief.md`.

## Status: MVP + risk interview (Phase 2); P0, P1, and actionable P2 fixes done (2026-07-02)

`eval-doctor audit`, `eval-doctor interview`, and `eval-doctor show-taxonomy` work
end-to-end. 63 tests, all green.
Verified against three real repos (see Verification below). Local commits on the
mono-repo `main`, intentionally **not pushed yet**.

## Core design decisions (do not regress these)

1. **Open-source-first: the deterministic path is the product, not a fallback.**
   Target is public GitHub/PyPI release. `pip install eval-doctor && eval-doctor audit`
   must work with zero API keys. Never make the LLM required.
2. **LLM is an optional enrichment layer** behind the one-method `LLMProvider` protocol
   in `eval_doctor/llm.py`. Two providers exist: Anthropic (`claude-opus-4-8`, via
   `messages.parse`) and OpenAI (`gpt-4o-mini`, via `chat.completions.parse`). Each is
   ~30 lines — additional providers are intended as contributor PRs. Provider selection:
   `ANTHROPIC_API_KEY` wins, then `OPENAI_API_KEY`, else static-only. LLM failures
   degrade to static with a warning, never crash.
3. **Evidence snippets, never the whole repo**, are what gets sent to the LLM
   (bounded: 80 items max, 240-char snippets).
4. **Scanner eval-file detection is ground truth** — the LLM cannot add or drop
   `eval_files_detected` (enforced in `_finalize`).

## Architecture

```
cli.py (typer)
  scanner.py ──► capability_extractor.py ──► coverage_engine.py ──► report_generator.py
  (deterministic)  (static rules + optional     (expected vs          (rich console +
                    llm.py enrichment)           observed dims)        .md + .json)
  taxonomy.py  = the product intelligence (40 EvalDimension entries)
  interview.py = Phase 2 risk interview (deterministic question bank -> RiskProfile)
  schemas.py   = pydantic models shared by all stages
```

### Risk interview design (2026-07-02)

Deterministic like the scanner: `QUESTION_BANK` in `interview.py` is keyed by
capability tags (`questions_for`), so the same repo always gets the same questions
and no API key is needed. Questions are anchored to the repo's own evidence paths
("I noticed your agent calls tools. (app/agent.py)"). Answers map to dimension ids;
`eval_doctor_risk.json` stores answers + `elevated_dimensions`. `audit` auto-loads
it from `--output-dir` (or `--risk PATH`) and bumps those dimensions one severity
level (`_SEVERITY_BUMP`, capped at critical), marking `risk_elevated` on findings
("^" in console, "elevated by risk interview" in markdown). **Answers only ever
raise severity** — the interview never argues a risk away, so it can't talk anyone
out of safety evals. This closes the deferred "severity is static" P2 item.

Outputs: console summary, `eval_doctor_report.md`, `eval_doctor_findings.json`
(refuses to overwrite without `--force`).

## Detection heuristics worth knowing before changing anything

- **Signals** (`scanner.py`): imports (prefix-aware, so `langchain_core` → langchain),
  code patterns, dependency names in config files **and `requirements*.txt`**
  (line-parsed), filenames. Evidence capped at 5 per signal.
- **Eval-file classification** (`_is_eval_file`): eval-dir names, "eval" in filename,
  or test files with ≥2 LLM-eval content hints. Files under `output/`, `results/`,
  `runs/`, etc. are **excluded** — keyword-matching generated answer text in result
  dumps produced false coverage (found via course-rag).
- **Coverage status** (`coverage_engine.py`): keyword matching is normalized
  (`_`/`-` → space, so ragas `context_recall` matches "context recall").
  Covered = ≥2 distinct keywords, OR one keyword in ≥2 eval files, OR one keyword
  ≥3 occurrences. Weak = exactly 1 hit. Each rule exists because of a real repo.
- **Tracing credit**: if `observability:*` signals exist (langsmith/langfuse),
  `latency_regression` and `cost_regression` upgrade missing → weak (never covered).
- **Overall rating**: severity-weighted; forced to "none" when no eval files exist.

## How to run

```bash
# venv already exists (uv, Python 3.12 — system python3 is a broken 3.9 binary)
.venv/bin/python -m pytest -q                      # 32 tests
.venv/bin/eval-doctor audit --repo <path> [--llm/--no-llm] [--force]
.venv/bin/eval-doctor show-taxonomy

# LLM mode: keys live in .env (gitignored). Source it for a run:
bash -c 'set -a; source .env; set +a; .venv/bin/eval-doctor audit --repo <path> --llm'
```

## Verification results (static mode unless noted)

| Repo | Detection | Notable |
|---|---|---|
| `tests/fixtures/sample_rag_agent` | rag + tool_calling_agent | faithfulness/completeness covered; `examples/sample_report.md` generated from this |
| `../ai-learning-coach` | rag + tool_calling + **memory** | memory-contamination gaps surfaced; several dims weak not missing |
| `../market-research-agent` | tool_calling_agent (46%) → **+rag, 80% with `--llm`** | LLM recognized web-search grounding ⇒ faithfulness became the top gap — matches the repo's own "do not hallucinate" prompt |
| `../course-rag` | rag, eval-heavy (ragas) | drove the underscore-normalization, repeated-metric, and output-artifact fixes |

## Implementation critique (2026-07-01) — fix list for next session

Verdict from the design review: the MVP is a solid **coverage checklist selector**,
but the brief promised an **evaluation architect**. Dimension *selection* is
repo-specific; everything downstream (recommendations, severity, evidence) is
boilerplate. Ranked by leverage:

### P0 — DONE (2026-07-02)

1. **Wire capability evidence into findings — done.** `CoverageFinding.related_code`
   (max 3 entries) anchors each weak/missing gap to the repo's own code via a
   tag→signal map (`_TAG_SIGNALS` in `capability_extractor.py`, `evidence_for_tags`).
   Shown in the markdown report as "Relevant code in this repo". Dims with
   `applies_when: [any]` get none (no specific signal substantiates them).
2. **LLM coverage judgment — done.** `LLMProvider` now has a second method,
   `judge_coverage(eval_file_contents, findings) -> list[CoverageJudgment]`
   (both providers implement it; eval contents bounded to 48k chars). Runs after
   `analyze_coverage` when a provider exists AND eval files were found;
   `apply_coverage_judgments` in `coverage_engine.py` merges verdicts (LLM overrides
   keyword status, sets `rationale` + `judged_by="llm"`, drops unknown dimension ids,
   recomputes overall + next step). Degrades to keyword coverage on failure.
   Live-verified on course-rag and ai-learning-coach (2026-07-02). First attempt
   showed the judge **anchored on the "static verdict: X" line** in the prompt
   (0 flips across 52 dims); the prompt now deliberately omits the static verdict
   (comment in `_coverage_message` explains) and the re-run produced 9 flips on
   ai-learning-coach and 6 on course-rag, in both directions — e.g. keyword-
   coincidence "covered" (ux_clarity via 'style'/'tone', reranking via 'chunking'
   mentions) correctly demoted, and tool_error_handling promoted to covered citing
   the actual test name. Two merge guardrails in `apply_coverage_judgments`:
   unknown dimension ids dropped, and a judge "missing" cannot revoke the
   observability weak-credit floor (the judge only sees eval files, so it can't
   know about tracing). Judge leniency is untuned — e.g. it counted "writes
   retrieved chunks alongside answers" as chunk_relevance coverage on course-rag.
   Quirk seen on course-rag: LLM profile added `tool_calling_agent` to system_type
   without a `tool_calling` capability (so no tool dims got selected), and listed
   "Chroma, ragas" as tools.
3. **Unknown imports decoupled from signal tables — done.** Unmatched third-party
   imports + requirements deps become `unknown_import` evidence (stdlib and
   repo-local modules excluded, max 30, appended after matched evidence so the
   80-item LLM budget favors known signals). Capability prompt tells the model to
   use them. Note: manifest deps in pyproject/package.json are still only checked
   against known tables (requirements*.txt is fully parsed).

### P1 — DONE (2026-07-02)

4. **No-AI-repo guard — done.** `analyze_coverage` returns an empty report
   ("No AI system detected - nothing to audit") when the profile has no
   system_type and no capability tags; the CLI prints the message and exits 0
   without writing report files. Guard runs after LLM enrichment, so a custom
   AI system the LLM recognizes still gets audited.
5. **OSS launch gaps — done.** MIT `LICENSE` added; `.github/workflows/ci.yml`
   (zero-key pytest, Python 3.10-3.13 matrix — 3.10 floor matters:
   `sys.stdlib_module_names` needs it); `__init__.py` now reads the version from
   package metadata (pyproject is the single source). Bonus: `--version` was
   silently broken (callback never fired without a subcommand) — fixed with an
   eager option callback + regression test.
6. **Confidence removed, not reframed — done.** The `confidence` field is gone
   from `CapabilityProfile` entirely (display AND JSON — an uncalibrated number
   in the findings file misleads the same way the % did), along with the static
   formula and the LLM prompt rule. Reports show
   "N signals across M files" via `AuditReport.files_scanned` instead.
   `examples/sample_report.md` regenerated (also picks up P0 related-code).

### P2 — accuracy refinements (each needs a real counterexample first; 4 of 6 done)

- **Presence -> capability leaps**: one occurrence of "retriever" anywhere sets
  `retrieval: true` => 11 RAG dims at "75% confidence." Consider requiring >=2
  independent signals for a system-type claim.
- **`retrieval` vs `web_grounding` — FIXED (2026-07-02).** New `web_search`
  signals (duckduckgo/tavily/serpapi/etc. imports + class-name patterns) map to a
  `web_grounding` capability; 7 grounding dims (faithfulness, citations, empty
  results, stale, conflicting, completeness, overflow) apply to it, corpus
  mechanics (recall/precision/chunking/reranking) do not. Static now catches
  faithfulness on market-research-agent without `--llm` (was the flagship `--llm`
  win; now the free tier gets it). The LLM prompt rule against calling web search
  "retrieval" is only ~50% effective live (1 of 2 runs ignored it), so
  `_finalize` deterministically strips an LLM retrieval/rag claim when the
  scanner saw web search but zero corpus signals.
- **"retri-EVAL" substring**: `run_retrieval.py` classified as eval file (correct in
  course-rag, could false-positive elsewhere). Word-boundary matching — still needs
  a real false-positive counterexample; note word-boundary would *regress*
  course-rag, so don't do it blindly.
- **`.ipynb` — FIXED (2026-07-02).** Scanner extracts code-cell source
  (`_notebook_source`), so import detection works in notebooks; markdown cells
  are dropped (kills a prose-pattern false-positive source too); unparseable
  notebooks fall back to raw text.
- **Prose-triggered `sql_query_text` — FIXED (2026-07-02).** Real counterexample
  from ai-learning-coach `--llm`: "select resources" in ARCHITECTURE.md, SQL-pattern
  descriptions in a detection-rule YAML, and "must select from the planner's set"
  in a test string produced `sql_query_text` evidence; the LLM trusted it, set
  `sql=True`, and 7 spurious SQL dims (3 critical) hijacked the top recommendation.
  Fix: `SQL_QUERY_RE` — case-sensitive `SELECT...FROM` on one line, code files
  only (lowercase SQL is deliberately missed; the sql import signals are the
  primary detector), plus a capability-prompt rule that prose/rule files
  mentioning SQL are not SQL usage. Verified: gone on both real repos, fixture's
  real query still detected.
- **Tracing-credit vs "none" — FIXED (2026-07-02).** With zero eval files but
  weak tracing-credit findings, overall is now "low" instead of "none".
- **Profile rationale — FIXED (2026-07-02).** `CapabilityProfile.rationale`
  (1-2 sentences from the LLM) is surfaced in console + markdown. Live it
  proved doubly useful: it candidly narrates the model's own mistakes ("I added
  the 'rag' system type ... based on evidence of web search integration" — the
  exact run that motivated the `_finalize` clamp above).
- Severity is static per dimension; risk-adjusting it is Phase 2's job (risk
  interview) — don't hack it in before then.

### Design decision from the seed-list discussion (keep this rationale)

Hand-maintained signal tables are the right *floor*, not a design smell — every
successful linter (ESLint, ruff, semgrep) is a maintained rule list, and the tables
buy determinism (same repo -> same findings, needed for CI mode), zero cost, and
privacy. Churn is contained by the layering: package names (churns fast) ->
capabilities (stable) -> dimensions (stable); only the thin name layer needs upkeep,
and "add framework X to the table" is ideal first-PR bait. Therefore:
**keep the tables** for the zero-key path, **do P0 #3** so the LLM path isn't gated
by them, externalize tables to a YAML data file for contributor PRs (possibly with a
local `signals.yaml` override for proprietary frameworks), consider opt-in logging of
LLM-discovered capabilities as table candidates, and **defer AST/tree-sitter
structural detection** (per-language cost, hard-to-reason false positives — the brief
already deferred it).

### Brief phases not yet built

**Candidate eval generation** (`generate`, Phase 3), **coverage diff** (`diff`,
Phase 4), CI/PR mode (Phase 5). The risk interview (Phase 2) shipped 2026-07-02.

## Publish plan

- Repo currently lives inside the `agentic-ai-sneha` mono-repo; the launch plan is a
  **standalone public repo** (fresh `git init` or subtree split) + PyPI packaging.
- `.gitignore` already excludes `.env`, `.venv`, caches, and generated reports.
- README is written for the public audience; `examples/sample_report.md` is current.
