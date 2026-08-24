"""Decide whether an eval file has an assertion that can go red.

Coverage is read from keywords in eval files, so a file that names a dimension
but never checks it still counts as evidence for that dimension. This module is
the counterweight: it answers "if the system regressed here, would anything in
this file fail?" - the one thing a keyword can't tell you.

Python only. Any file this module cannot parse is reported as fine, because a
false "your eval is vacuous" is worse than a missed one.
"""

from __future__ import annotations

import ast

# Bare truthiness on one of these is `assert case["expected"]` - the golden
# case is there, nothing was scored.
_EXISTENCE_ATTRS = ("Name", "Attribute", "Subscript")

_SKIP_MARKERS = ("skip", "skipif", "xfail")


def _is_none(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and node.value is None


def _decorator_names(node: ast.AST) -> set[str]:
    names: set[str] = set()
    for dec in getattr(node, "decorator_list", []):
        for sub in ast.walk(dec):
            if isinstance(sub, ast.Attribute):
                names.add(sub.attr)
            elif isinstance(sub, ast.Name):
                names.add(sub.id)
    return names


def _existence_only(test: ast.expr) -> bool:
    """True when the assert checks that a value is there, not that it is right."""
    if type(test).__name__ in _EXISTENCE_ATTRS:
        return True
    if isinstance(test, ast.Call):
        func = test.func
        name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
        return name in {"len", "bool"}
    if isinstance(test, ast.Compare) and len(test.ops) == 1:
        op, right = test.ops[0], test.comparators[0]
        if isinstance(op, (ast.IsNot, ast.NotEq)) and _is_none(right):
            return True
        # A score, a count and a list length all satisfy `>= 0` forever. `> 0`
        # is deliberately absent: on a retrieval count it is a real
        # empty-retrieval check.
        if isinstance(op, ast.GtE) and isinstance(right, ast.Constant):
            return right.value == 0
    return False


def _assert_verdict(node: ast.Assert) -> str | None:
    """Reason this assert can never report a regression, or None if it can."""
    test = node.test
    if isinstance(test, ast.Constant):
        return "asserts a literal constant" if test.value else None
    if _existence_only(test):
        return "asserts only that a value exists, not that it is correct"
    return None


def _is_assertion_call(node: ast.Call) -> bool:
    """unittest `self.assertEqual(...)`, `pytest.fail(...)`, `fail(...)`."""
    func = node.func
    name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
    return name.startswith("assert") or name == "fail"


def assertion_gap(content: str) -> str | None:
    """Return why nothing in this eval file can go red, or None if something can.

    None also covers "cannot tell" - unparseable files and files using an
    assertion style this checker does not model are left alone.
    """
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return None

    for stmt in tree.body:
        if not isinstance(stmt, ast.Assign):
            continue
        if not any(
            isinstance(t, ast.Name) and t.id == "pytestmark" for t in stmt.targets
        ):
            continue
        marks = {s.attr for s in ast.walk(stmt.value) if isinstance(s, ast.Attribute)}
        if marks & set(_SKIP_MARKERS):
            return "every test in the file is skipped"

    # Eval scripts assert at module level as often as inside a test function,
    # so the walk covers the whole tree; only the skip decorators are scoped.
    skipped_nodes: set[int] = set()
    for func in ast.walk(tree):
        if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if _decorator_names(func) & set(_SKIP_MARKERS):
            skipped_nodes.update(id(n) for n in ast.walk(func))

    reasons: list[str] = []
    live_assertions = 0
    skipped_assertions = 0
    for node in ast.walk(tree):
        is_assertion = (
            isinstance(node, ast.Call)
            and _is_assertion_call(node)
            or isinstance(node, ast.Raise)
            and "AssertionError" in ast.dump(node)
        )
        if not is_assertion and not isinstance(node, ast.Assert):
            continue
        if id(node) in skipped_nodes:
            skipped_assertions += 1
            continue
        if isinstance(node, ast.Assert):
            reason = _assert_verdict(node)
            if reason is not None:
                reasons.append(reason)
                continue
        live_assertions += 1

    if live_assertions:
        return None
    if reasons:
        # Several weak asserts in one file: name the first shape, they are
        # almost always the same shape repeated over a golden-case loop.
        return reasons[0]
    if skipped_assertions:
        return "every test in the file is skipped"
    return "contains no assertion"


def assertion_gaps(eval_file_contents: dict[str, str]) -> dict[str, str]:
    """path -> reason, for every eval file that cannot report a regression."""
    gaps: dict[str, str] = {}
    for path, content in eval_file_contents.items():
        if not path.endswith(".py"):
            continue
        reason = assertion_gap(content)
        if reason:
            gaps[path] = reason
    return gaps
