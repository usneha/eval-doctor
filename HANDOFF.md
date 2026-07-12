# Eval Doctor — Handoff

_Last updated: 2026-07-09 (end of session)_

## What this is

CLI that scans an AI-system repo, infers capabilities, compares them against a built-in
40-dimension eval taxonomy, and reports what the builder is **not** evaluating.
"A linter for AI evals." Full product vision: `# Eval Doctor — Project Brief.md`.

## Status

`eval-doctor audit`, `eval-doctor interview`, and `eval-doctor show-taxonomy` work
end-to-end. **87 tests, all green.** Local commits on the mono-repo `main`,
intentionally **not pushed to the mono-repo origin** (the public repo is the
standalone split, see Publish plan):

```
(HEAD)  batch-audit fixes: notebook cap, Vercel AI SDK TS patterns, prose eval files; v0.1.1
d7688f0 OSS hygiene from shikhu: ruff, uv.lock, release workflow, dependabot, CONTRIBUTING
33f95b9 capability gating (shikhu counterexample) + mcp/fastmcp table entries
2b51d30 full unknown-dep parsing for pyproject.toml + package.json
20b9b94 scanner false-positive fixes: prose, manifests-only deps, data dirs
196ddf5 README documents the claude CLI subscription path
521781c ClaudeCode subscription provider, clamps via enrich_profile
e737292 risk interview (Phase 2)
4fcfff8 web_grounding capability, notebook parsing, profile rationale   (P2)
04bfb22 no-AI-repo guard, honest analysis reporting, OSS launch files   (P1)
4d93ec6 repo-specific findings, LLM coverage judge, unknown-import ev.  (P0)
18b12be MVP
```

The entire fix list from the 2026-07-01 design review ("coverage checklist selector,
not the promised evaluation architect") is done except two P2 items that still lack a
failing counterexample (see Open items).

## Core design decisions (do not regress these)

1. **Open-source-first: the deterministic path is the product, not a fallback.**
   Target is public GitHub/PyPI release. `pip install eval-doctor && eval-doctor audit`
   must work with zero API keys. Never make the LLM required.
2. **LLM is an optional enrichment layer** behind the two-method `LLMProvider` protocol
   in `eval_doctor/llm.py`: `extract` (capability profile from evidence) and
   `judge_coverage` (covered/weak/missing + rationale from eval file contents).
   Providers: Anthropic (`claude-opus-4-8`, `messages.parse`), OpenAI
   (`gpt-4o-mini`, `chat.completions.parse`), and ClaudeCode (`claude -p
   --output-format json` subprocess — a Claude subscription, zero keys); more are
   intended as contributor PRs. Selection: Anthropic credentials win
   (`ANTHROPIC_API_KEY` or `ANTHROPIC_AUTH_TOKEN` — the SDK honors both), then
   `OPENAI_API_KEY`, then — **only when `--llm` is passed explicitly** — an
   installed `claude` CLI, else static-only. The CLI is opt-in because having
   Claude Code installed is not intent to spend subscription usage on every
   audit (a key, by contrast, states intent); an auto-selected CLI also made
   zero-key test runs invoke the real binary. The CLI provider has no
   server-enforced structured output — JSON is requested by prompt and
   pydantic-validated; failures degrade like any provider error.
   LLM failures degrade to static with a warning, never crash.
3. **Evidence snippets, never the whole repo**, go to the LLM (80 items max, 240-char
   snippets; eval file contents for the judge capped at 48k chars).
4. **Scanner ground truth beats LLM claims** (enforced by `enrich_profile` in
   `llm.py`, which wraps `provider.extract` + `_finalize` at the call site — a
   contributed provider cannot forget the clamps): the model
   cannot add or drop `eval_files_detected`, and a retrieval/rag claim is stripped
   when the scanner saw web search but zero corpus signals (see LLM lessons).
   `cli.py` must always go through `enrich_profile`, never `provider.extract`.
5. **The coverage judge never sees the static verdict** — showing it anchored the
   judge completely (0 flips across 52 dims live; 15 sound flips once removed).
   Comment in `_coverage_message` explains; a test pins the omission.
6. **Risk interview answers only ever raise severity** — it can't talk anyone out of
   safety evals. "Internal prototype" elevates nothing rather than downgrading.
7. **Accuracy changes need a real counterexample first.** Every detection rule that
   exists was driven by a real repo failure; don't add speculative ones.
8. **Confidence numbers are banned.** The uncalibrated % was removed everywhere
   (display and JSON); reports say "N signals across M files" instead.

## Architecture

```
cli.py (typer)
  scanner.py ──► capability_extractor.py ──► coverage_engine.py ──► report_generator.py
  (deterministic)  (static rules + optional     (expected vs          (rich console +
                    llm.py enrichment)           observed dims,        .md + .json)
                                                 + judge merge,
                                                 + risk elevation)
  taxonomy.py  = the product intelligence (40 EvalDimension entries)
  interview.py = Phase 2 risk interview (deterministic question bank -> RiskProfile)
  schemas.py   = pydantic models shared by all stages
```

Audit outputs: console summary, `eval_doctor_report.md`, `eval_doctor_findings.json`.
Interview output: `eval_doctor_risk.json`. All refuse to overwrite without `--force`.
Audit auto-loads `eval_doctor_risk.json` from `--output-dir` (or `--risk PATH`).

## Detection heuristics worth knowing before changing anything

- **Signals** (`scanner.py`): imports (prefix-aware, so `langchain_core` → langchain),
  code patterns, dependency names in manifests and line-parsed `requirements*.txt`,
  filenames. Evidence capped at 5 per signal. Three exclusions, all driven by
  ai-learning-coach false positives (it read as rag + tool_calling from files that
  *describe* other repos' capabilities): (1) prose files (`.md`/`.txt`) never feed
  pattern signals; (2) dependency names only count in `MANIFEST_FILENAMES`
  (pyproject/package.json/etc.), not arbitrary config/JSON — its learner-evidence
  records quote "chromadb"/"langchain"; (3) files under `data/`/`datasets/` dirs feed
  no signals at all, though eval-file classification still applies (golden datasets
  legitimately live under data/). Unmatched third-party imports/deps become
  generic `unknown_import` evidence (stdlib + repo-local excluded, max 30, appended
  after matched evidence) so frameworks missing from the tables stay visible to the
  LLM path. Full unknown-dep parsing covers requirements*.txt, pyproject.toml
  (PEP 621 + poetry tables, via tomllib/tomli), and package.json (deps +
  devDependencies; npm scopes normalize into the prefix rule, so `@langchain/core`
  → framework:langchain). Lock files / setup.cfg / environment.yml stay
  known-table-only — parsing lock files would flood unknown_import with transitive
  deps. Malformed manifests fall back to the known-table substring check.
- **Capability gating** (`capability_extractor.py`, driven by shikhu — a quiz CLI
  that profiled as a tool_calling_agent + SQL agent with 17 misapplied dims): only
  real tool-wiring patterns (`@tool`, `tools=[`, `bind_tools`, ...) make
  `tool_calling`; `http_tool` alone never does (requests.post is usually the app
  calling its LLM provider or an ordinary API — the model call itself, not a tool
  the model invokes). `sql` signals become a sql capability only when tool_calling
  is real (wired as a tool); standalone sqlite/SQL is app storage. The standalone
  `sql_agent` system type inference is gone for the same reason. LLM-SDK/framework
  signals with no other system type fall back to `llm_pipeline`, so such repos get
  the General-risk dims instead of "nothing to audit". `mcp`/`fastmcp` map to
  `framework:mcp` (stack visibility only, no capability leap — an MCP *server*
  repo doesn't do agent-side tool selection).
- **`web_search` vs retrieval**: duckduckgo/tavily/serpapi/etc. imports and class-name
  patterns map to a `web_grounding` capability. 7 grounding dims (faithfulness,
  citations, empty results, stale, conflicting, completeness, overflow) apply to it;
  corpus mechanics (recall/precision/chunking/reranking) do not. This made static mode
  catch faithfulness on market-research-agent — previously an `--llm`-only win.
- **SQL text**: `SQL_QUERY_RE` = case-sensitive `SELECT...FROM` on one line, code files
  only. Lowercase SQL is deliberately missed (sql *import* signals are the primary
  detector) because prose and rule/data files kept triggering it — ai-learning-coach
  got 7 spurious SQL dims (3 critical) that hijacked the top recommendation.
- **Notebooks**: `.ipynb` files have code-cell source extracted (`_notebook_source`),
  so import detection works; markdown cells are dropped (removes a prose false-positive
  source); unparseable notebooks fall back to raw text.
- **Eval-file classification** (`_is_eval_file`): eval-dir names, "eval" in filename,
  or test files with ≥2 LLM-eval content hints. Files under `output/`, `results/`,
  `runs/`, etc. are excluded — keyword-matching generated answer text in result dumps
  produced false coverage (found via course-rag).
- **Coverage status** (`coverage_engine.py`): keyword matching normalized (`_`/`-` →
  space, so ragas `context_recall` matches "context recall"). Covered = ≥2 distinct
  keywords, OR one keyword in ≥2 eval files, OR one keyword ≥3 occurrences. Weak =
  exactly 1 hit. Each rule exists because of a real repo.
- **Tracing credit**: `observability:*` signals upgrade `latency_regression` /
  `cost_regression` missing → weak (never covered). The judge cannot revoke this floor
  (it only sees eval files). With zero eval files but tracing-credit weak findings,
  overall is "low", not "none".
- **No-AI guard**: no system_type and no capability tags → "nothing to audit /
  interview", exit 0, no files written. Runs after LLM enrichment so custom systems
  the LLM recognizes still get audited.
- **Gap anchoring**: weak/missing findings carry `related_code` (max 3 paths+snippets)
  mapped from the dimension's tags via `_TAG_SIGNALS` / `evidence_for_tags`; dims with
  `applies_when: [any]` get none.

## Risk interview (Phase 2)

Deterministic like the scanner: `QUESTION_BANK` keyed by capability tags — same repo,
same questions, zero keys. Questions are anchored to the repo's own evidence ("I
noticed your agent calls tools. (app/agent.py)"). Answers map to dimension ids;
`audit` bumps those dimensions one severity level (`_SEVERITY_BUMP`, capped at
critical) and marks them (`^` in console, "elevated by risk interview" in markdown).
A test pins every question-bank option to real taxonomy dimension ids.

## LLM layer: lessons from live runs (all on 2026-07-02)

- **Judge anchoring** (core design decision #5): with the static verdict in the
  prompt, 0/52 flips; without it, 9 flips on ai-learning-coach + 6 on course-rag, in
  both directions and sound — keyword-coincidence "covered" (ux_clarity via
  'style'/'tone' strings) demoted; tool_error_handling promoted citing the actual
  test name.
- **Judge leniency is untuned**: it counted "writes retrieved chunks alongside
  answers" (logging, not testing) as chunk_relevance coverage on course-rag. Has a
  concrete example to tune against; nothing done yet.
- **Web search → rag confusion is only ~50% prompt-fixable**: 1 of 2 identical runs
  ignored the prompt rule, hence the deterministic `_finalize` clamp (decision #4).
- **`CapabilityProfile.rationale` narrates the model's own mistakes** — the bad run
  candidly wrote "I added the 'rag' system type ... based on evidence of web search
  integration", which is what motivated the clamp. Cheap and diagnostic; keep it.
- Minor profile quirks seen: `tool_calling_agent` in system_type without a
  `tool_calling` capability (so no tool dims got selected); "Chroma, ragas" listed
  as tools.

## How to run

```bash
# venv already exists (uv, Python 3.12 — system python3 is a broken 3.9 binary)
.venv/bin/python -m pytest -q                      # 69 tests
.venv/bin/eval-doctor audit --repo <path> [--llm/--no-llm] [--risk <json>] [--force]
.venv/bin/eval-doctor interview --repo <path>      # writes eval_doctor_risk.json
.venv/bin/eval-doctor show-taxonomy

# LLM mode via API keys: keys live in .env (gitignored). Source it for a run:
bash -c 'set -a; source .env; set +a; .venv/bin/eval-doctor audit --repo <path> --llm'
# LLM mode via Claude subscription (no keys): just pass --llm with Claude Code
# installed — the claude CLI is picked up when no API key/auth token is set.
# Gotcha: don't pipe the CLI into `head` — SIGPIPE kills it before reports are written.
```

## Verification results

| Repo | Detection (static) | Notable |
|---|---|---|
| `tests/fixtures/sample_rag_agent` | rag + tool_calling_agent | source of `examples/sample_report.md`; interview e2e verified here |
| `../ai-learning-coach` | rag (residual, see Open items) | drove the SQL prose fix, the judge-anchoring discovery, and the prose/manifest/data-dir exclusions (which removed its false tool_calling + memory) |
| `../market-research-agent` | llm_pipeline + web_grounding | drove the web_grounding split and the `_finalize` clamp; faithfulness now a static-mode finding. Its old tool_calling_agent label was the http_tool leap (requests to the Gamma export API; `web_search.invoke()` is procedural in graph.py, the model never picks tools) — corrected by the capability gating |
| 13-repo public batch (2026-07-11) | see below | first wide test bed: gpt-researcher, graphrag, vanna, smolagents, pydantic-ai, chat-langchain, crewAI-examples, rag-from-scratch, vercel/ai-chatbot, chatbot-ui, Chainlit cookbook, ragas, flask (non-AI control). No crashes, <1s each, flask correctly hit the no-AI guard, vanna (true text-to-SQL) kept sql via real tool wiring. Drove 3 fixes: notebook size cap (rag-from-scratch's 0.7-1.5MB notebooks all skipped → "nothing to audit"), Vercel AI SDK TS patterns (`import { tool }`, `inputSchema:` — ai-chatbot's wiring was invisible), prose never an eval file (pydantic-ai's docs/evals/*.md were 21 fake eval files) |
| `../shikhu` | llm_pipeline, stack mcp + anthropic | drove the capability gating (app-storage sqlite + LLM-provider requests.post had produced tool_calling_agent + SQL agent, 17 misapplied dims) and the mcp/fastmcp table entries; top recommendation is now prompt injection/safety, which is right for a tool that feeds arbitrary code files into prompts |
| `../course-rag` | rag, eval-heavy (ragas) | drove underscore-normalization, repeated-metric, output-artifact fixes; judge rationales verified here |

## Open items

- **P2, needs counterexample**: presence → capability leaps — the sql/http half is
  fixed (2026-07-09, shikhu counterexample; see Capability gating above), but the
  retrieval half remains: one "retriever" hit sets `retrieval: true` ⇒ 11 RAG dims;
  consider ≥2 independent signals. And "retri-EVAL" substring (`run_retrieval.py` as
  eval file) — the only real example so far is one where current behavior was
  *correct* (course-rag), and word-boundary matching would regress it; don't fix
  blindly.
- **Judge leniency** (example above) — tune the judge prompt's "covered" bar.
- ~~Manifest parsing gap~~ — closed 2026-07-09: pyproject/package.json now get full
  unknown-dep parsing (see Detection heuristics).
- **String literals in code feed pattern signals**: ai-learning-coach still profiles
  as `rag` because its *own source* contains taxonomy strings — `"rag.embeddings"` /
  `"rag.reranking"` in `assessor.py` and tests, `"vector_store", "chroma_db"` in its
  scanner. Second counterexample (batch audit): graphrag's `tool_calling` comes from
  litellm doc URLs in comments and typed API-wrapper fields (`tool_choice: str |
  dict | None`) in its vendored LLM client — type declarations and URLs, not agent
  wiring. Clean fix is string-literal/comment awareness (AST territory, deliberately
  deferred) or the ≥2-independent-signals idea above; note ai-learning-coach's
  embedding/reranking each have ≥3 hits, so a naive threshold won't clear it.
- **Seed-list follow-ups** (from the design discussion — keep this rationale):
  hand-maintained signal tables are the right *floor*, not a smell (every successful
  linter is a maintained rule list; tables buy determinism, zero cost, privacy; churn
  is contained by the package-name → capability → dimension layering, and "add
  framework X" is ideal first-PR bait). Future: externalize tables to a YAML data
  file for contributor PRs (possibly a local `signals.yaml` override for proprietary
  frameworks); consider opt-in logging of LLM-discovered capabilities as table
  candidates; **keep deferring AST/tree-sitter** (per-language cost, hard-to-reason
  false positives).

### Brief phases not yet built

**Candidate eval generation** (`generate`, Phase 3 — first phase where the LLM is the
natural primary path), **coverage diff** (`diff`, Phase 4), **CI/PR mode** (Phase 5).

## Publish plan

- Repo lives inside the `agentic-ai-sneha` mono-repo; launch is a **standalone public
  repo** (subtree split, done — see below) + PyPI packaging.
- **Published to GitHub 2026-07-10: https://github.com/usneha/eval-doctor** (public,
  created via the API with the keychain git credential — no gh CLI on this machine).
  First CI run on main green (lint + 3.10–3.13 matrix). Dependabot opened
  version-bump PRs within minutes; their CI passes — merge at leisure.
  **v0.1.0 on PyPI 2026-07-11** via the tag-push release workflow (Trusted
  Publishing worked first try; Sneha registered the pending publisher). Verified by
  clean-room `pip install eval-doctor` + audit of the sample fixture, zero keys.
  Future releases: land commits in the mono-repo (version bump included) →
  `git subtree split --prefix=eval-doctor -b eval-doctor-split` → in the standalone
  repo `git fetch <mono> eval-doctor-split && git merge FETCH_HEAD` (**merge, not
  rebase** — origin/main is public, never force-push; the HANDOFF.md delete/modify
  conflict resolves with `git rm`) → push → tag `vX.Y.Z` → push tag.
- Publish prep history (completed 2026-07-09):
  - Standalone repo ready at `~/claude-workspace/eval-doctor` (subtree split via
    the mono-repo's `eval-doctor-split` branch; re-split + `git pull` to refresh it
    if more eval-doctor commits land here first — **already needed**: the capability
    gating + mcp commits postdate the split).
  - Gotcha: `uv pip install` in the standalone repo without
    `--python .venv/bin/python` resolves to *this* venv via `VIRTUAL_ENV` and
    repoints its editable install at the standalone copy — the `eval-doctor`
    console script then silently runs stale code while pytest (source tree)
    stays current. Reinstall `-e '.[dev]'` here to restore.
  - HANDOFF.md + project brief removed at its HEAD (kept in history — verified no
    secrets anywhere in history, `.env` never committed).
  - Verified there: fresh venv → 76 passed / 2 skipped (SDK extras absent — the
    zero-key path), `uv build` sdist+wheel, wheel installed into a clean venv and
    `eval-doctor audit` ran end-to-end on the sample fixture.
  - PyPI name `eval-doctor` confirmed free (2026-07-09).
  - Remaining outward steps (need Sneha): create the GitHub repo (`gh` CLI is not
    installed — github.com/new + push, or `brew install gh`); PyPI token for upload.
    Recommended order: GitHub first, let the 3.10–3.13 CI matrix run, then PyPI.
- Already in place: MIT `LICENSE` (Sneha Upadhyayula), `.github/workflows/ci.yml`
  (zero-key pytest, Python 3.10–3.13; the 3.10 floor matters —
  `sys.stdlib_module_names`; plus a lint job: `uv lock --check`, ruff check +
  format), version single-sourced from pyproject via package metadata,
  public-audience README, current `examples/sample_report.md`.
- OSS hygiene adopted from shikhu (2026-07-09, arjun's quiz CLI is the reference
  implementation): ruff lint+format (config in pyproject; `B008` ignored — typer
  idiom; one-time reformat applied), committed `uv.lock`,
  `.github/workflows/release.yml` — pushing a `vX.Y.Z` tag runs tests, builds,
  publishes to **PyPI via Trusted Publishing (OIDC, no token stored)**, and cuts a
  GitHub Release with generated notes — `.github/dependabot.yml` (uv + actions
  ecosystems), `CONTRIBUTING.md` (encodes the counterexample-first rule and the
  signal-table first-PR path publicly), `tests/test_packaging.py` (`--version`
  matches metadata, help lists commands).
- Because of Trusted Publishing, **no PyPI API token is needed**: after creating
  the GitHub repo, register it once as a *pending publisher* on pypi.org
  (project name `eval-doctor`, workflow `release.yml`), then `git tag v0.1.0 &&
  git push --tags` does the rest.
- `.gitignore` already excludes `.env`, `.venv`, caches, and generated reports.
