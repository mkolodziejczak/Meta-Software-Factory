"""Safe predicate evaluation for ``when`` / ``until`` / ``over`` expressions.

A harness author writes things like::

    when:  "not state.is_greenfield"
    until: "not artifacts.fix_plan.exists"
    over:  "artifacts.tasks"

These are evaluated against a small, read-only namespace with a whitelist of
AST node types. ``eval()`` on author-controlled text would be fine for a local
tool — until a harness spec is shared, or an agent is allowed to write one. The
whitelist keeps an expression an expression: names, attributes, subscripts,
comparisons, boolean logic, literals, and a handful of pure helper functions.
No calls to anything else, no imports, no attribute access on dunder names.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any

_ALLOWED_NODES: tuple[type[ast.AST], ...] = (
    ast.Expression,
    ast.BoolOp,
    ast.UnaryOp,
    ast.BinOp,
    ast.Compare,
    ast.Name,
    ast.Load,
    ast.Attribute,
    ast.Subscript,
    ast.Constant,
    ast.List,
    ast.Tuple,
    ast.Dict,
    ast.Call,
    ast.And,
    ast.Or,
    ast.Not,
    ast.Eq,
    ast.NotEq,
    ast.Lt,
    ast.LtE,
    ast.Gt,
    ast.GtE,
    ast.In,
    ast.NotIn,
    ast.Is,
    ast.IsNot,
    ast.Add,
    ast.Sub,
    ast.Mult,
    ast.Div,
    ast.Mod,
    ast.USub,
    ast.IfExp,
    ast.Slice,
)

_ALLOWED_FUNCS: dict[str, Any] = {
    "len": len,
    "int": int,
    "str": str,
    "bool": bool,
    "float": float,
    "min": min,
    "max": max,
    "any": any,
    "all": all,
    "sorted": sorted,
}


class ExprError(ValueError):
    """The expression is malformed or uses something outside the whitelist."""


class ArtifactRef:
    """``artifacts.<id>`` — path, existence, and parsed content on demand.

    ``artifacts.fix_plan.exists`` is the Builder's "reviewer produced no plan ==
    build passed" signal, expressed as data instead of a special case.
    """

    def __init__(self, path: str | None) -> None:
        self.path = path

    @property
    def exists(self) -> bool:
        return bool(self.path) and Path(self.path).exists()

    @property
    def empty(self) -> bool:
        if not self.exists:
            return True
        try:
            return Path(self.path).stat().st_size == 0  # type: ignore[arg-type]
        except OSError:
            return True

    @property
    def json(self) -> Any:
        if not self.exists:
            return None
        try:
            return json.loads(Path(self.path).read_text(encoding="utf-8"))  # type: ignore[arg-type]
        except (OSError, json.JSONDecodeError):
            return None

    @property
    def text(self) -> str:
        if not self.exists:
            return ""
        try:
            return Path(self.path).read_text(encoding="utf-8", errors="replace")  # type: ignore[arg-type]
        except OSError:
            return ""

    def __bool__(self) -> bool:
        return self.exists

    def __repr__(self) -> str:
        return f"ArtifactRef({self.path!r})"


class Namespace:
    """Attribute access over a dict, with a default for unknown names.

    Missing attributes resolve to ``None`` rather than raising so a predicate
    written before a var exists reads as false instead of crashing the run.
    """

    def __init__(self, data: dict[str, Any], *, default: Any = None) -> None:
        self._data = data
        self._default = default

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        if name in self._data:
            return self._data[name]
        return self._default() if callable(self._default) else self._default

    def __getitem__(self, key: str) -> Any:
        return self._data.get(key)

    def __contains__(self, key: str) -> bool:
        return key in self._data

    def __repr__(self) -> str:
        return f"Namespace({self._data!r})"


def _check(node: ast.AST) -> None:
    for child in ast.walk(node):
        if not isinstance(child, _ALLOWED_NODES):
            raise ExprError(f"disallowed syntax: {type(child).__name__}")
        if isinstance(child, ast.Attribute) and child.attr.startswith("_"):
            raise ExprError(f"disallowed attribute: {child.attr}")
        if isinstance(child, ast.Call):
            if not isinstance(child.func, ast.Name) or child.func.id not in _ALLOWED_FUNCS:
                raise ExprError("only whitelisted helper functions may be called")


def evaluate(expression: str, context: dict[str, Any]) -> Any:
    """Evaluate ``expression`` against ``context``. Empty → ``True``."""
    text = (expression or "").strip()
    if not text:
        return True
    # Allow `{{ expr }}` templating syntax for authors who think in that idiom.
    if text.startswith("{{") and text.endswith("}}"):
        text = text[2:-2].strip()
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError as exc:
        raise ExprError(f"cannot parse {expression!r}: {exc.msg}") from exc
    _check(tree)
    env = {**_ALLOWED_FUNCS, **context, "__builtins__": {}}
    try:
        return eval(compile(tree, "<expr>", "eval"), env)  # noqa: S307 — AST whitelisted above
    except Exception as exc:  # noqa: BLE001
        raise ExprError(f"evaluating {expression!r}: {exc!r}") from exc


def truthy(expression: str, context: dict[str, Any]) -> bool:
    return bool(evaluate(expression, context))
