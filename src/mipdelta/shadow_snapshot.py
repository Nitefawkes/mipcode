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


def prefix(call):
    """Only literal prefixes with no inherited injection or hidden schema."""
    value = ""
    for kw in call.keywords:
        if kw.arg in (None, "dependencies", "include_in_schema"):
            return None
        if kw.arg == "prefix":
            if not isinstance(kw.value, ast.Constant) or not isinstance(kw.value.value, str):
                return None
            value = kw.value.value
            if value and (not value.startswith("/") or value.endswith("/")):
                return None
    return value


def routes(tree):
    """Expand one level of module-local, ordered include_router calls."""
    imports, packages, owners = {}, set(), {}
    pending, mounted = [], set()
    for node in tree.body:
        if isinstance(node, (ast.ImportFrom, ast.Import)):
            for alias in node.names:
                name = alias.asname or alias.name.split(".")[0]
                owners.pop(name, None)
                packages.discard(name)
                imports.pop(name, None)
                if isinstance(node, ast.ImportFrom) and node.module == "fastapi" and not node.level:
                    imports[name] = alias.name
                if isinstance(node, ast.Import) and alias.name == "fastapi":
                    packages.add(name)
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            call = node.value
            creator = call.func if isinstance(call, ast.Call) else None
            kind = imports.get(creator.id) if isinstance(creator, ast.Name) else None
            if (isinstance(creator, ast.Attribute) and isinstance(creator.value, ast.Name)
                    and creator.value.id in packages):
                kind = creator.attr
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if not isinstance(target, ast.Name):
                    continue
                name = target.id
                if kind in {"FastAPI", "APIRouter"}:
                    pre = prefix(call) if not call.args else None
                    owners[name] = (kind, pre, [], node)
                elif name in owners:
                    owners[name] = (None, None, [], node)
                packages.discard(name)
                imports.pop(name, None)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            call = node.value
            fn = call.func
            if not (isinstance(fn, ast.Attribute) and fn.attr == "include_router"
                    and isinstance(fn.value, ast.Name) and len(call.args) == 1
                    and isinstance(call.args[0], ast.Name)):
                continue
            app = owners.get(fn.value.id)
            router = owners.get(call.args[0].id)
            if not router or router[0] != "APIRouter":
                continue
            pre = prefix(call)
            for dec, method, path, handler in router[2]:
                if not app or app[:2] != ("FastAPI", "") or pre is None:
                    yield None, None, handler
                else:
                    yield app[3], method + " " + pre + path, handler
                mounted.add(dec)
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for dec in node.decorator_list:
            if (not isinstance(dec, ast.Call) or not isinstance(dec.func, ast.Attribute)
                    or dec.func.attr not in api_contract.HTTP or not isinstance(dec.func.value, ast.Name)
                    or dec.func.value.id not in owners):
                continue
            kind, pre, handlers, owner = owners[dec.func.value.id]
            if (pre is None or len(dec.args) != 1 or not isinstance(dec.args[0], ast.Constant)
                    or not isinstance(dec.args[0].value, str) or not dec.args[0].value.startswith("/")
                    or any(k.arg in ("dependencies", "include_in_schema", None) for k in dec.keywords)):
                yield None, None, node
                continue
            method, path = dec.func.attr.upper(), pre + dec.args[0].value
            if kind == "APIRouter":
                handlers.append((dec, method, path, node))
                pending.append((dec, node))
            else:
                yield owner, method + " " + path, node
    for dec, node in pending:
        if dec not in mounted:
            yield None, None, node


def parameters(node):
    args = node.args
    names = args.args + args.kwonlyargs
    defaults = [None] * (len(args.args) - len(args.defaults)) + args.defaults + args.kw_defaults
    return zip(names, defaults)


def path_types(node, captures):
    """An unrelated body is harmless. A dependency could itself bind an absent name."""
    args = node.args
    if args.posonlyargs or args.vararg or args.kwarg:
        return None
    result = {}
    indirect = False
    for arg, default in parameters(node):
        annotation = arg.annotation
        opaque = default is not None and not isinstance(default, ast.Constant)
        if arg.arg not in captures:
            indirect |= opaque or isinstance(annotation, ast.Subscript)
            continue
        if opaque:
            return None
        if annotation is None:
            result[arg.arg] = None
        elif isinstance(annotation, ast.Name) and annotation.id in WIRE:
            result[arg.arg] = WIRE[annotation.id]
        else:
            return None
    if indirect and set(captures) - result.keys():
        return None
    return result


def scalar_fields(node, captures):
    args = node.args
    if args.posonlyargs or args.vararg or args.kwarg:
        return None
    fields = {}
    for arg, default in parameters(node):
        if (not isinstance(arg.annotation, ast.Name) or arg.annotation.id not in WIRE
                or (default is not None and not isinstance(default, ast.Constant))):
            return None
        prefix = "path/" if arg.arg in captures else "query/"
        fields[prefix + arg.arg] = {"type": WIRE[arg.annotation.id], "required": default is None}
    return fields


def api_snapshot(trees, document=None):
    """Path checks and whole-operation schema checks have separate denominators."""
    ops, unsupported = api_contract.contract_operations(document) if document is not None else ({}, {})
    observed = [(path, owner, operation, node) for path, tree in trees.items()
                for owner, operation, node in routes(tree)]
    frequency = Counter((owner, op) for _, owner, op, _ in observed)
    document_frequency = Counter(op for _, _, op, _ in observed)
    findings = []
    counts = Counter()
    for path, owner, operation, node in observed:
        if operation is None or frequency[owner, operation] > 1:
            counts["unsupported"] += 1
            continue
        captures = api_contract.PATH_PARAMETER.findall(operation)
        if (any(not part.isidentifier() for part in captures) or len(set(captures)) != len(captures)
                or operation.count("{") != len(captures) or operation.count("}") != len(captures)):
            counts["unsupported"] += 1
            continue
        binding = {"file": path, "l2": node.name, "lines": [node.lineno, node.end_lineno]}
        bound = path_types(node, captures) if captures else {}
        if bound is None:
            counts["unsupported"] += 1
            continue
        if captures:
            counts["path_checks"] += 1
            for part in captures:
                if part not in bound:
                    findings.append(api_contract.finding(
                        "path_binding", operation, binding, f"Static handler has no path parameter {part}"))
        fields = scalar_fields(node, captures)
        if document is None:
            if not captures and fields is None:
                counts["unsupported"] += 1
            continue
        if document_frequency[operation] > 1 or operation not in ops or ops[operation]["gaps"]:
            counts["unsupported"] += 1
            continue
        expected = ops[operation]["fields"]
        if fields is not None:
            counts["contract_checks"] += 1
            findings.extend(api_contract.field_findings(operation, binding, expected, fields))
            continue
        counts["unsupported"] += 1
        for name, wire in bound.items():
            key = "path/" + name
            if wire and key in expected:
                counts["path_type_checks"] += 1
                if expected[key]["type"] != wire:
                    msg = f"{key}: contract {expected[key]['type']}, registered {wire}"
                    findings.append(api_contract.finding("type", operation, binding, msg))
    if document is not None:
        counts["unmatched_operations"] = len(set(ops) - document_frequency.keys()) + len(unsupported)
    hits = [Finding(**{**f, "resolution_source": "static_ast"}) for f in findings]
    return hits, dict(counts)


SNAPSHOT_DETECTORS = {"api_contract": api_snapshot}
