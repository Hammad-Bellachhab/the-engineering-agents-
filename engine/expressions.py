"""n8n-style ``{{ expression }}`` evaluation over a restricted Python subset.

Syntax mirrors n8n where practical:

    {{ $json.customer.email }}          current item's payload
    {{ $node("Fetch").status }}         first item another node produced
    {{ $items("Fetch") }}               every item another node produced (list of payloads)
    {{ $env.HOME }}                     environment variables
    {{ $now }} / {{ $today }}           ISO timestamp / date
    {{ $workflow.name }} {{ $run.id }}  workflow / run metadata
    {{ $itemIndex }}                    index of the current item (per-item params)

A parameter that is *entirely* one expression keeps the evaluated value's type;
a parameter mixing text and expressions interpolates each result into the string.

Safety: the expression is parsed with ``ast`` and every node type is checked
against a whitelist before evaluation with empty builtins. No imports, no
lambdas, no comprehensions, no dunder access, and calls only to a small set of
pure helpers. This is a correctness guard against foot-guns, not a security
boundary — workflow files are trusted repo artifacts (same trust model as n8n's
Code node).
"""
import ast
import re

from engine.errors import ExpressionError

EXPR_RE = re.compile(r"\{\{(.*?)\}\}", re.S)
# `$json` is not a valid Python identifier; rewrite `$name` -> `_name` before parsing.
DOLLAR_RE = re.compile(r"\$(?=[A-Za-z_])")

_ALLOWED_NODES = (
    ast.Expression, ast.Constant, ast.Name, ast.Load,
    ast.Attribute, ast.Subscript, ast.Slice, ast.Tuple, ast.List, ast.Dict,
    ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.IfExp, ast.Call,
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow,
    ast.USub, ast.UAdd, ast.Not, ast.And, ast.Or,
    ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE,
    ast.In, ast.NotIn, ast.Is, ast.IsNot,
)

_ALLOWED_FUNCS = {
    "len", "str", "int", "float", "bool", "round", "abs",
    "min", "max", "sum", "sorted", "enumerate", "range", "zip",
    "_node", "_items", "_jmespath",  # engine-provided helpers ($node, $items)
}

_SAFE_BUILTINS = {
    "len": len, "str": str, "int": int, "float": float, "bool": bool,
    "round": round, "abs": abs, "min": min, "max": max, "sum": sum,
    "sorted": sorted, "enumerate": enumerate, "range": range, "zip": zip,
}


class DotDict(dict):
    """dict that also answers attribute access, so `$json.user.name` works."""

    def __getattr__(self, key):
        try:
            return wrap(self[key])
        except KeyError:
            raise AttributeError(key)


def wrap(value):
    if isinstance(value, DotDict):
        return value
    if isinstance(value, dict):
        return DotDict(value)
    if isinstance(value, list):
        return [wrap(v) for v in value]
    return value


def _check(tree, source):
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED_NODES):
            raise ExpressionError(f"disallowed syntax {type(node).__name__!r} in expression: {source}")
        if isinstance(node, ast.Attribute) and node.attr.startswith("_"):
            raise ExpressionError(f"disallowed attribute {node.attr!r} in expression: {source}")
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name):
                if func.id not in _ALLOWED_FUNCS:
                    raise ExpressionError(f"disallowed function {func.id!r} in expression: {source}")
            elif isinstance(func, ast.Attribute):
                if func.attr.startswith("_"):
                    raise ExpressionError(f"disallowed method {func.attr!r} in expression: {source}")
            else:
                raise ExpressionError(f"disallowed call form in expression: {source}")


def evaluate_expression(source, context):
    """Evaluate one bare expression (no braces) against the given context."""
    rewritten = DOLLAR_RE.sub("_", source).strip()
    if not rewritten:
        return None
    try:
        tree = ast.parse(rewritten, mode="eval")
    except SyntaxError as exc:
        raise ExpressionError(f"cannot parse expression {source.strip()!r}: {exc}") from exc
    _check(tree, source.strip())
    scope = {"__builtins__": {}}
    scope.update(_SAFE_BUILTINS)
    scope.update({k: wrap(v) for k, v in context.items()})
    try:
        return eval(compile(tree, "<expression>", "eval"), scope)  # noqa: S307 — AST-whitelisted
    except ExpressionError:
        raise
    except Exception as exc:
        raise ExpressionError(f"expression {source.strip()!r} raised {type(exc).__name__}: {exc}") from exc


def resolve(value, context):
    """Resolve a parameter value: strings get {{ }} treatment, containers recurse."""
    if isinstance(value, str):
        stripped = value.strip()
        if stripped.startswith("{{") and stripped.endswith("}}") and stripped.count("{{") == 1:
            return evaluate_expression(stripped[2:-2], context)
        return EXPR_RE.sub(lambda m: _stringify(evaluate_expression(m.group(1), context)), value)
    if isinstance(value, dict):
        return {k: resolve(v, context) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve(v, context) for v in value]
    return value


def _stringify(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)
