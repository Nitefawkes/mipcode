"""Static whole-snapshot opt-ins. Never import, execute or introspect target code."""
from __future__ import annotations

import ast
from collections import Counter

from . import api_contract
from .model import Finding

WIRE = {"int": "integer", "str": "string", "bool": "boolean", "float": "number"}
API_RULES = frozenset("api_" + suffix for suffix in (
    "path_binding", "wire_name", "parameter_missing", "parameter_extra", "required", "type"
))


def routes(tree):
    """Recognize explicit, module-level FastAPI constructors and literal paths."""
    constructors = {alias.asname or alias.name: alias.name for node in tree.body
                    if isinstance(node, ast.ImportFrom) and node.module == "fastapi"
                    for alias in node.names if alias.name in {"FastAPI", "APIRouter"}}
    packages = {alias.asname or alias.name for node in tree.body if isinstance(node, ast.Import)
                for alias in node.names if alias.name == "fastapi"}
    owners = {}
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            creator = node.value.func if isinstance(node.value, ast.Call) else None
            kind = constructors.get(creator.id) if isinstance(creator, ast.Name) else None
            if (isinstance(creator, ast.Attribute) and isinstance(creator.value, ast.Name)
                    and creator.value.id in packages and creator.attr in {"FastAPI", "APIRouter"}):
                kind = creator.attr
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if not isinstance(target, ast.Name):
                    continue
                # Router declarations alone cannot establish effective prefix or dependencies.
                if kind or target.id in owners:
                    owners[target.id] = kind == "FastAPI" and not node.value.args and not any(
                        k.arg in ("prefix", "dependencies", None) for k in node.value.keywords
                    )
                constructors.pop(target.id, None)
                packages.discard(target.id)
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for dec in node.decorator_list:
            if (not isinstance(dec, ast.Call) or not isinstance(dec.func, ast.Attribute)
                    or dec.func.attr not in api_contract.HTTP or not isinstance(dec.func.value, ast.Name)
                    or dec.func.value.id not in owners):
                continue
            if (not owners[dec.func.value.id] or len(dec.args) != 1 or not isinstance(dec.args[0], ast.Constant)
                    or not isinstance(dec.args[0].value, str)
                    or any(k.arg in ("dependencies", "include_in_schema", None) for k in dec.keywords)):
                yield None, node
                continue
            yield dec.func.attr.upper() + " " + dec.args[0].value, node


def scalar_fields(node, captures):
    args = node.args
    if args.posonlyargs or args.vararg or args.kwarg:
        return None
    names = args.args + args.kwonlyargs
    defaults = [None] * (len(args.args) - len(args.defaults)) + args.defaults + args.kw_defaults
    fields = {}
    for arg, default in zip(names, defaults):
        if (not isinstance(arg.annotation, ast.Name) or arg.annotation.id not in WIRE
                or (default is not None and not isinstance(default, ast.Constant))):
            return None
        prefix = "path/" if arg.arg in captures else "query/"
        fields[prefix + arg.arg] = {"type": WIRE[arg.annotation.id], "required": default is None}
    return fields


def api_snapshot(trees, document=None):
    """Static path binding plus exact-operation scalar comparison with optional OpenAPI."""
    ops, unsupported = api_contract.contract_operations(document) if document is not None else ({}, {})
    observed = [(path, operation, node) for path, tree in trees.items()
                for operation, node in routes(tree)]
    frequency = Counter(operation for _, operation, _ in observed)
    findings = []
    counts = Counter()
    for path, operation, node in observed:
        if operation is None or frequency[operation] > 1:
            counts["unsupported"] += 1
            continue
        captures = api_contract.PATH_PARAMETER.findall(operation)
        fields = scalar_fields(node, captures)
        if fields is None or any(not part.isidentifier() for part in captures):
            counts["unsupported"] += 1
            continue
        binding = {"file": path, "l2": node.name, "lines": [node.lineno, node.end_lineno]}
        if captures:
            counts["path_checks"] += 1
        for part in captures:
            if "path/" + part not in fields:
                findings.append(api_contract.finding(
                    "path_binding", operation, binding, f"Static handler has no scalar path parameter {part}"))
        if document is not None:
            if operation not in ops or ops[operation]["gaps"]:
                counts["unsupported"] += 1
                continue
            counts["contract_checks"] += 1
            findings.extend(api_contract.field_findings(operation, binding, ops[operation]["fields"], fields))
    if document is not None:
        counts["unmatched_operations"] = len(set(ops) - frequency.keys()) + len(unsupported)
    hits = [Finding(**{**f, "resolution_source": "static_ast"}) for f in findings]
    return hits, dict(counts)


# Qualification is per family. Unqualified experimental participants stay outside src.
SNAPSHOT_DETECTORS = {"api_contract": api_snapshot}

