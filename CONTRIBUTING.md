# Contributing to Eval Doctor

Thanks for helping! Two project principles shape every contribution:

1. **The deterministic path is the product.** `eval-doctor audit` must work with
   zero API keys. The LLM layer is optional enrichment — never make it required.
2. **Accuracy changes need a real counterexample.** Every detection rule in this
   codebase exists because a real repo produced a wrong result. A PR that changes
   detection behavior must say which repo (or minimal reproduction) was
   misdetected, what the wrong output was, and include a test pinning the fix.
   Speculative rules — "this might false-positive someday" — are politely declined.

## Dev setup

```bash
uv sync --extra dev          # or: pip install -e ".[dev]"
uv run pytest -q             # full suite, no API keys needed
uv run ruff check eval_doctor tests
uv run ruff format eval_doctor tests
```

CI runs the same three commands plus `uv lock --check`, on Python 3.10–3.13.

## Good first PR: add a framework to the signal tables

The scanner's hand-maintained tables in `eval_doctor/scanner.py` are the
detection floor — `IMPORT_SIGNALS` (package/import name → signal) and
`PATTERN_SIGNALS` (code substring → signal). If your framework or vector DB
isn't recognized (it shows up as `unknown_import` in the report), add it:

1. Add the import/dependency name to the table with the right signal.
2. Add a test in `tests/test_scanner.py` showing a minimal file that now
   detects (see existing tests for the pattern).
3. In the PR description, link a real repo (yours is fine) where the framework
   appears — that's the counterexample rule at work.

## Adding an LLM provider

Implement the two-method `LLMProvider` protocol in `eval_doctor/llm.py`
(`extract` and `judge_coverage`). Rules that keep providers honest:

- Callers go through `enrich_profile`, which enforces the scanner-ground-truth
  clamps — your provider doesn't need to (and can't) opt out.
- Provider failures must degrade to static analysis with a warning, never crash.
- Never send repo contents beyond the evidence snippets you're given.

## Taxonomy changes

New eval dimensions in `eval_doctor/taxonomy.py` need: severity, category,
`applies_when` tags, and detection keywords. Explain in the PR what real system
gap the dimension catches. Note: the risk interview maps answers to dimension
ids, and a test pins every question-bank option to a real dimension id — run
the suite after renaming anything.

## Style

Ruff owns lint and formatting (config in `pyproject.toml`); write comments only
for constraints the code can't show — this codebase's comments mostly record
*which real repo* motivated a rule, and that convention is worth keeping.
