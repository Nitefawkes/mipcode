"""Offline OpenAPI/query-path comparison for an explicitly supplied FastAPI application."""
from __future__ import annotations

import argparse
import ast
import hashlib
import importlib
import inspect
import json
import re
import subprocess
import sys
import tempfile
from collections import defaultdict
from dataclasses import asdict
from pathlib import Path

from .model import Finding

HTTP = {"get", "put", "post", "delete", "options", "head", "patch", "trace"}
PATH_PARAMETER = re.compile(r"\{([^}/]+)\}")

_HIGH_CONFIDENCE_RULES = frozenset({"api_path_binding", "api_route_missing", "api_required"})
_LOW_CONFIDENCE_RULES = frozenset({"api_route_extra", "api_path_template_name"})


class ApiContractUnavailableError(RuntimeError):
    """Raised when optional FastAPI/Pydantic dependencies are missing."""


class Unsupported(ValueError):
    pass


def _require_fastapi():
    try:
        from fastapi.dependencies.utils import get_flat_dependant
        from fastapi.routing import APIRoute
        from pydantic import BaseModel, TypeAdapter
        from starlette.routing import Mount
    except ImportError as exc:
        raise ApiContractUnavailableError(
            "FastAPI contract inspection requires optional dependencies (`pip install coherion-mipcode[api]`)."
        ) from exc
    return get_flat_dependant, APIRoute, BaseModel, TypeAdapter, Mount


def _load_spec_document(spec_path: Path):
    raw = spec_path.read_bytes()
    try:
        import yaml
    except ImportError:
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception as exc:
            raise ApiContractUnavailableError(
                "Parsing YAML OpenAPI specs requires PyYAML (`pip install coherion-mipcode[api]`)."
            ) from exc
    return yaml.safe_load(raw)


def resolve(schema, document):
    seen = set()
    while "$ref" in schema:
        pointer = schema["$ref"]
        if not pointer.startswith("#/") or pointer in seen:
            raise Unsupported(f"External or circular reference {pointer}")
        if set(schema) - {"$ref", "description", "summary", "title", "default", "examples", "deprecated"}:
            raise Unsupported(f"Reference with schema overrides {pointer}")
        seen.add(pointer)
        schema = document
        for chunk in pointer[2:].split("/"):
            try:
                schema = schema[chunk.replace("~1", "/").replace("~0", "~")]
            except (KeyError, TypeError) as exc:
                raise Unsupported(f"Unresolved reference {pointer}") from exc
    return schema


def wire_type(schema, document, depth=0):
    """Comparable non-null wire domain. Omission is measured by the required flag."""
    if depth > 48:
        raise Unsupported("Recursive or deeply nested parameter schema")
    schema = resolve(schema, document)
    if "allOf" in schema:
        if len(schema["allOf"]) != 1 or set(schema) & {"type", "enum", "const", "anyOf", "oneOf"}:
            raise Unsupported("Composite allOf")
        return wire_type(schema["allOf"][0], document, depth + 1)
    variants = schema.get("anyOf", schema.get("oneOf"))
    kind = schema.get("type")
    if isinstance(kind, list):
        variants = [dict(schema, type=t) for t in kind]
    if variants is not None:
        parts = sorted({wire_type(s, document, depth + 1) for s in variants} - {"null"})
        if not parts:
            return "null"
        return "|".join(parts)
    if "const" in schema or "enum" in schema:
        values = schema["enum"] if "enum" in schema else [schema["const"]]
        return "enum[" + ",".join(sorted({json.dumps(v, ensure_ascii=True) for v in values if v is not None})) + "]"
    if kind == "array":
        return "array[" + wire_type(schema.get("items", {}), document, depth + 1) + "]"
    if kind in {"number", "integer", "boolean", "string", "null"}:
        return kind
    raise Unsupported("Unmodelled parameter domain " + str(kind))


def contract_operations(document):
    operations, unsupported = {}, {}
    for path, path_item in document.get("paths", {}).items():
        try:
            path_item = resolve(path_item, document)
        except Unsupported as exc:
            unsupported[path] = str(exc)
            continue
        for method, op in path_item.items():
            if method not in HTTP:
                continue
            key = method.upper() + " " + path
            fields, gaps = {}, []
            for params in [path_item.get("parameters", []), op.get("parameters", [])]:
                level = set()
                for entry in params:
                    try:
                        p = resolve(entry, document)
                        if p["in"] not in {"query", "path"}:
                            continue
                        wire = p["in"] + "/" + p["name"]
                        if wire in level:
                            raise Unsupported("Duplicate parameter " + wire)
                        level.add(wire)
                        fields[wire] = {
                            "required": p.get("required", False),
                            "type": wire_type(p.get("schema", {}), document),
                        }
                    except (Unsupported, KeyError) as exc:
                        gaps.append(str(exc))
            operations[key] = {"fields": fields, "gaps": sorted(set(gaps))}
    return operations, unsupported


def runtime_fields(route):
    get_flat_dependant, _, BaseModel, TypeAdapter, _ = _require_fastapi()
    try:
        dependant = route.dependant
        flat = get_flat_dependant(dependant, skip_repeats=True)
        param_groups = (("query", flat.query_params), ("path", flat.path_params))
        other_inputs = {
            attr: len(getattr(flat, attr, []))
            for attr in ("header_params", "cookie_params", "body_params", "security_requirements")
        }
    except (AttributeError, TypeError):
        return {}, ["Unsupported FastAPI dependant metadata"], {}

    fields, gaps = {}, []
    for location, params in param_groups:
        entries = []
        for p in params:
            try:
                field_info = p.field_info
                if not getattr(field_info, "include_in_schema", True):
                    continue
                annotation = field_info.annotation
            except AttributeError:
                gaps.append(f"Unsupported FastAPI {location} parameter metadata")
                continue
            if inspect.isclass(annotation) and issubclass(annotation, BaseModel):
                if len(params) != 1:
                    gaps.append("Model mixed with other " + location + " parameters")
                    continue
                for name, model_field in annotation.model_fields.items():
                    if not getattr(model_field, "include_in_schema", True):
                        continue
                    if model_field.validation_alias is not None and not isinstance(model_field.validation_alias, str):
                        gaps.append("Composite validation alias for " + name)
                        continue
                    entries.append((model_field.alias or name, model_field.is_required(), model_field.annotation))
            else:
                try:
                    entries.append((p.alias, p.required, annotation))
                except AttributeError:
                    gaps.append(f"Unsupported FastAPI {location} parameter metadata")
        for name, required, annotation in entries:
            key = location + "/" + name
            try:
                schema = TypeAdapter(annotation).json_schema()
                field = {"required": bool(required), "type": wire_type(schema, schema)}
                if key in fields and fields[key] != field:
                    raise Unsupported("Conflicting dependency field " + key)
                fields[key] = field
            except (ValueError, TypeError, NotImplementedError) as exc:
                gaps.append(key + ": " + str(exc).split("\n")[0])
    return fields, sorted(set(gaps)), other_inputs


def walk_routes(routes, prefix="", lineage=()):
    _, APIRoute, _, _, Mount = _require_fastapi()
    for route in routes:
        if isinstance(route, APIRoute):
            yield prefix + route.path_format, route, None
        elif isinstance(route, Mount):
            path = prefix + route.path_format.removesuffix("/{path}")
            if id(route.app) in lineage:
                yield path, None, "recursive mount"
            elif not route.routes:
                yield path, None, "opaque or non-API mount"
            else:
                yield from walk_routes(route.routes, path, (*lineage, id(route.app)))


class SourceIndex:
    def __init__(self, root, index):
        self.root = root.resolve()
        self.modules = index["l1_blueprints"]
        self.files = {}

    def bind(self, endpoint):
        try:
            fn = inspect.unwrap(endpoint)
            file = Path(inspect.getsourcefile(fn)).resolve()
            rel = file.relative_to(self.root).as_posix()
            first = fn.__code__.co_firstlineno
        except (TypeError, AttributeError, ValueError):
            return {"error": "Endpoint has no Python definition inside the indexed root"}
        module_id = "mod://" + rel
        module = self.modules.get(module_id)
        if module is None:
            return {"file": rel, "error": "Missing L1 module"}
        if rel not in self.files:
            data = file.read_bytes()
            definitions = defaultdict(list)
            for n in ast.walk(ast.parse(data)):
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    start = min([n.lineno, *(d.lineno for d in n.decorator_list)])
                    definitions[(n.name, start)].append([n.lineno, n.end_lineno])
            self.files[rel] = hashlib.sha256(data).hexdigest(), definitions
        digest, defs = self.files[rel]
        entry = {"file": rel, "l1": module_id, "source_sha256": digest}
        if module["sha256"] != digest:
            return {**entry, "error": "L1 source digest mismatch"}
        spans = defs.get((fn.__name__, first), [])
        if len(spans) != 1:
            return {**entry, "error": "Ambiguous source definition"}
        symbol = "sym://" + rel + "#" + fn.__qualname__
        for candidate in (symbol, symbol + "@" + str(spans[0][0])):
            mechanics = module["l2_mechanics"].get(candidate, {})
            if mechanics.get("lines") == spans[0]:
                return {**entry, "l2": candidate, "lines": spans[0]}
        return {**entry, "lines": spans[0], "error": "No matching L2 function and source span"}


def _confidence_for(detector: str) -> str:
    if detector in _HIGH_CONFIDENCE_RULES:
        return "high"
    if detector in _LOW_CONFIDENCE_RULES:
        return "low"
    return "medium"


def finding(rule, key, binding, message, source="fastapi_registration"):
    detector = "api_" + rule
    lines = binding.get("lines", [0, 0])
    return asdict(
        Finding(
            detector,
            binding.get("l2", key),
            binding.get("file", "<contract>"),
            *lines,
            _confidence_for(detector),
            (key, message),
            resolution_source=source,
        )
    )


def field_findings(key, binding, expected, actual):
    old, new = set(expected) - set(actual), set(actual) - set(expected)
    findings = []
    for loc in ("query/", "path/"):
        missing = sorted(k for k in old if k.startswith(loc))
        extra = sorted(k for k in new if k.startswith(loc))
        if len(missing) == len(extra) == 1 and expected[missing[0]] == actual[extra[0]]:
            findings.append(finding("wire_name", key, binding, f"Possible rename {missing[0]} -> {extra[0]}"))
        else:
            findings.extend(finding("parameter_missing", key, binding, k) for k in missing)
            findings.extend(finding("parameter_extra", key, binding, k) for k in extra)
    for wire in sorted(expected.keys() & actual.keys()):
        for facet in ("required", "type"):
            if expected[wire][facet] != actual[wire][facet]:
                msg = f"{wire}: contract {expected[wire][facet]}, registered {actual[wire][facet]}"
                findings.append(finding(facet, key, binding, msg))
    return findings


def align_operations(contract, registrations):
    """Exact match first, then unambiguous HTTP-equivalent templates by position."""
    pairs = {key: key for key in contract.keys() & registrations.keys()}
    expected, actual = defaultdict(list), defaultdict(list)
    for key in contract.keys() - pairs.keys():
        expected[PATH_PARAMETER.sub("{}", key)].append(key)
    for key in registrations.keys() - pairs.keys():
        actual[PATH_PARAMETER.sub("{}", key)].append(key)
    ambiguous = set()
    for shape in expected.keys() & actual.keys():
        if len(expected[shape]) == len(actual[shape]) == 1:
            pairs[expected[shape][0]] = actual[shape][0]
        else:
            ambiguous.update(expected[shape] + actual[shape])
    return pairs, ambiguous


def compare(app, document, root, index):
    _require_fastapi()
    contract, unknown_paths = contract_operations(document)
    source = SourceIndex(root, index)
    registrations = defaultdict(list)
    mounts = []
    for path, route, problem in walk_routes(app.routes, lineage=(id(app),)):
        if problem:
            mounts.append({"path": path, "reason": problem})
            continue
        binding = source.bind(route.endpoint)
        fields, gaps, other_inputs = runtime_fields(route)
        if set(PATH_PARAMETER.findall(path)) - set(PATH_PARAMETER.findall(route.path_format)):
            gaps.append("Path parameters supplied by enclosing ASGI mount")
        if not route.methods:
            gaps.append("Route has no HTTP methods")
        dep_count = len(getattr(getattr(route, "dependant", None), "dependencies", ()))
        for method in sorted(route.methods or ["?"]):
            registrations[method + " " + path].append(
                {
                    "binding": binding,
                    "fields": fields,
                    "gaps": gaps,
                    "include_in_schema": route.include_in_schema,
                    "dependencies": dep_count,
                    "in_mounted_app": path != route.path_format,
                    "outside_parameter_scope": other_inputs,
                }
            )
    findings, unscored = [], {}
    pairs, ambiguous = align_operations(contract, registrations)
    operations = contract.keys() | (registrations.keys() - set(pairs.values()))
    for key in sorted(operations):
        runtime_key = pairs.get(key, key)
        path = key.split(" ", 1)[1]
        routes = registrations.get(runtime_key, [])
        if len(routes) > 1 or key in ambiguous:
            unscored[key] = ["Ambiguous duplicate runtime registration"]
            continue
        if path in unknown_paths or any(path == m["path"] or path.startswith(m["path"] + "/") for m in mounts):
            unscored[key] = ["Unresolved path item or opaque mount"]
            continue
        if not routes:
            pointer = "#/paths/" + path.replace("~", "~0").replace("/", "~1") + "/" + key.split(" ", 1)[0].lower()
            findings.append(finding("route_missing", key, {}, "Documented operation has no registration at " + pointer))
            continue
        route = routes[0]
        if not route["include_in_schema"]:
            unscored[key] = ["Route is excluded from the parent schema"]
            continue
        if key not in contract:
            if route["in_mounted_app"]:
                unscored[key] = ["Mounted app publishes its own schema; joint contract scope unconfirmed"]
                continue
            findings.append(finding("route_extra", key, route["binding"], "Registered operation absent from contract"))
            continue
        gaps = route["gaps"] + contract[key]["gaps"]
        if gaps:
            unscored[key] = gaps
            continue
        runtime_fields_map = dict(route["fields"])
        tokens = PATH_PARAMETER.findall(runtime_key)
        for expected_name, token in zip(PATH_PARAMETER.findall(key), tokens):
            alias = "path/" + expected_name
            registered = "path/" + token
            if registered not in runtime_fields_map:
                findings.append(
                    finding(
                        "path_binding",
                        key,
                        route["binding"],
                        f"Runtime template captures {token}; validated path names are "
                        + ", ".join(k[5:] for k in sorted(runtime_fields_map) if k.startswith("path/")),
                    )
                )
            elif token != expected_name:
                findings.append(
                    finding(
                        "path_template_name",
                        key,
                        route["binding"],
                        f"Same URL shape; contract names {expected_name}, runtime names {token}",
                    )
                )
                runtime_fields_map[alias] = runtime_fields_map.pop(registered)
        findings.extend(field_findings(key, route["binding"], contract[key]["fields"], runtime_fields_map))
    return {
        "registrations": dict(sorted(registrations.items())),
        "contract_operations": sorted(contract),
        "aligned_operations": dict(sorted(pairs.items())),
        "operation_union": sorted(operations),
        "findings": findings,
        "unscored": unscored,
        "unsupported_paths": unknown_paths,
        "opaque_mounts": mounts,
    }


def evaluate_forwarding(report, probe):
    """Classify a declared identity-forwarding boundary from an omitted control and two supplied values."""
    key, wire = probe["operation"], probe["wire"]
    routes = report["registrations"].get(report["aligned_operations"].get(key, key), [])
    rows = probe["observations"]
    unknown = {"outcome": "unknown", "finding": None}
    if len(routes) != 1 or "l2" not in routes[0]["binding"] or wire not in routes[0]["fields"] or key in report["unscored"]:
        return unknown
    if not all(200 <= r["status"] < 300 and len(r["sink_values"]) == 1 for r in rows):
        return unknown
    controls = [r for r in rows if "supplied" not in r]
    supplied = [r for r in rows if "supplied" in r]
    if len(controls) != 1 or controls[0]["sink_values"] != [probe["expected_default"]]:
        return unknown
    distinct = {json.dumps(r["supplied"], sort_keys=True) for r in supplied}
    if len(distinct) < 2 or any(r["supplied"] == probe["expected_default"] for r in supplied):
        return unknown
    if all(r["sink_values"] == [r["supplied"]] for r in supplied):
        return {"outcome": "forwarded", "finding": None}
    if all(r["sink_values"] == controls[0]["sink_values"] for r in supplied):
        message = f"{wire} stayed at its omitted-control value at {probe['sink']} for {len(distinct)} distinct supplied values"
        return {
            "outcome": "dropped",
            "finding": finding("dropped_parameter", key, routes[0]["binding"], message, source="observed_asgi_sink"),
        }
    return unknown


def build_index(root, builder=None):
    with tempfile.TemporaryDirectory() as temp:
        out = Path(temp) / "result.json"
        if builder is None:
            from semantic_lod.compiler import build_mip_container

            return build_mip_container(
                str(root),
                output_file=str(out),
                use_tree_sitter=False,
                include_nested_python=True,
            )
        subprocess.run(
            [str(builder), str(root), "--mip", "--python-nested", "--no-tree-sitter", "--output=" + str(out)],
            check=True,
            stdout=sys.stderr,
        )
        return json.loads(out.read_bytes())


# ---------------------------------------------------------------------------
# Track R3: Zero-Boot Static OpenAPI-vs-Python Route Comparator
# ---------------------------------------------------------------------------

_FASTAPI_DECORATOR_METHODS = frozenset({"get", "post", "put", "delete", "patch", "options", "head", "trace"})
_IGNORED_HANDLER_PARAM_TYPES = frozenset(
    {"Request", "Response", "BackgroundTasks", "WebSocket", "HTTPConnection"}
)


def load_openapi_document(spec_path: Path) -> dict:
    """Load an OpenAPI JSON or YAML document without booting FastAPI."""
    raw = spec_path.read_bytes()
    if spec_path.suffix.lower() == ".json":
        doc = json.loads(raw.decode("utf-8"))
    else:
        doc = _load_spec_document(spec_path)
    if not isinstance(doc, dict) or not isinstance(doc.get("paths"), dict):
        raise Unsupported(f"Not a valid OpenAPI document (missing 'paths' object): {spec_path}")
    return doc


def _ast_annotation_name(node: ast.AST | None) -> str | None:
    if node is None:
        return None
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Subscript):
        base = _ast_annotation_name(node.value)
        if base == "Annotated" and isinstance(node.slice, ast.Tuple) and node.slice.elts:
            return _ast_annotation_name(node.slice.elts[0])
        if base == "Optional":
            return _ast_annotation_name(node.slice)
        return base
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        left = _ast_annotation_name(node.left)
        right = _ast_annotation_name(node.right)
        parts = [p for p in (left, right) if p and p != "None"]
        return parts[0] if len(parts) == 1 else None
    return None


def _ast_is_depends_or_ignored_default(default_node: ast.AST | None) -> tuple[bool, str | None]:
    if not isinstance(default_node, ast.Call):
        return False, None
    fn_name = _ast_annotation_name(default_node.func)
    if fn_name in {"Depends", "Security", "Body", "Form", "File", "Header", "Cookie"}:
        return True, None
    if fn_name in {"Query", "Path"}:
        alias: str | None = None
        for kw in default_node.keywords:
            if kw.arg == "alias" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                alias = kw.value.value
                break
        return False, alias
    return False, None


def _ast_default_is_required(default_node: ast.AST | None) -> bool:
    if default_node is None:
        return True
    if isinstance(default_node, ast.Constant) and default_node.value is Ellipsis:
        return True
    if isinstance(default_node, ast.Call):
        fn_name = _ast_annotation_name(default_node.func)
        if fn_name in {"Query", "Path"}:
            if not default_node.args:
                return not any(kw.arg == "default" for kw in default_node.keywords)
            return isinstance(default_node.args[0], ast.Constant) and default_node.args[0].value is Ellipsis
    return False


def _join_route_prefix(prefix: str, path: str) -> str:
    p = (prefix or "").rstrip("/")
    s = (path or "").strip()
    if not s:
        return p or "/"
    if not s.startswith("/"):
        s = "/" + s
    joined = (p + s) if p else s
    if len(joined) > 1:
        joined = joined.rstrip("/")
    return joined


def _extract_handler_params(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> dict:
    args = fn.args
    pos_args = list(args.posonlyargs) + list(args.args)
    pos_defaults = [None] * (len(pos_args) - len(args.defaults)) + list(args.defaults)
    kw_args = list(args.kwonlyargs)
    kw_defaults = list(args.kw_defaults)

    params: dict[str, dict] = {}
    has_opaque_container = args.kwarg is not None
    for idx, (arg, default) in enumerate(zip(pos_args + kw_args, pos_defaults + kw_defaults)):
        name = arg.arg
        if idx == 0 and name in {"self", "cls"}:
            continue
        ann = _ast_annotation_name(arg.annotation)
        if ann in _IGNORED_HANDLER_PARAM_TYPES:
            if ann in {"Request", "HTTPConnection"}:
                has_opaque_container = True
            continue
        is_non_query_dep, alias = _ast_is_depends_or_ignored_default(default)
        if is_non_query_dep:
            has_opaque_container = True
            continue
        wire_name = alias or name
        py_type = {"str": "string", "int": "integer", "float": "number", "bool": "boolean"}.get(ann or "", None)
        params[wire_name] = {
            "python_name": name,
            "required": _ast_default_is_required(default),
            "type": py_type,
        }
    return {"params": params, "has_opaque_container": has_opaque_container}


def extract_python_route_handlers(py_files: dict[str, str]) -> dict:
    """Statically extract FastAPI/APIRouter/Flask route decorators using stdlib AST (zero app boot)."""
    router_prefixes: dict[tuple[str, str], str] = {}
    included_prefixes: dict[str, str] = {}
    opaque_prefixes: list[dict] = []
    routes: list[dict] = []

    trees: dict[str, ast.Module] = {}
    for path, src in sorted(py_files.items()):
        try:
            trees[path] = ast.parse(src, filename=path)
        except SyntaxError:
            continue

    for path, tree in trees.items():
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                target = node.targets[0].id
                if isinstance(node.value, ast.Call) and _ast_annotation_name(node.value.func) == "APIRouter":
                    prefix_val = ""
                    is_opaque = False
                    for kw in node.value.keywords:
                        if kw.arg == "prefix":
                            if isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                                prefix_val = kw.value.value
                            else:
                                is_opaque = True
                                opaque_prefixes.append(
                                    {"file": path, "line": node.lineno, "router": target, "reason": "non-literal APIRouter prefix"}
                                )
                    if not is_opaque:
                        router_prefixes[(path, target)] = prefix_val
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "include_router":
                if node.args:
                    rname = _ast_annotation_name(node.args[0])
                    if rname:
                        for kw in node.keywords:
                            if kw.arg == "prefix":
                                if isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                                    included_prefixes[rname] = kw.value.value
                                else:
                                    opaque_prefixes.append(
                                        {"file": path, "line": node.lineno, "router": rname, "reason": "non-literal include_router prefix"}
                                    )

    for path, tree in trees.items():
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for dec in node.decorator_list:
                if not isinstance(dec, ast.Call) or not isinstance(dec.func, ast.Attribute):
                    continue
                attr = dec.func.attr.lower()
                if attr not in _FASTAPI_DECORATOR_METHODS and attr != "route":
                    continue
                if not dec.args or not isinstance(dec.args[0], ast.Constant) or not isinstance(dec.args[0].value, str):
                    continue
                sub_path = dec.args[0].value
                router_var = _ast_annotation_name(dec.func.value) or ""
                if attr == "route":
                    methods = ["GET"]
                    for kw in dec.keywords:
                        if kw.arg == "methods" and isinstance(kw.value, (ast.List, ast.Tuple, ast.Set)):
                            lits = [
                                elt.value.upper()
                                for elt in kw.value.elts
                                if isinstance(elt, ast.Constant) and isinstance(elt.value, str)
                            ]
                            if lits:
                                methods = lits
                else:
                    methods = [attr.upper()]

                include_in_schema = True
                for kw in dec.keywords:
                    if kw.arg == "include_in_schema" and isinstance(kw.value, ast.Constant) and kw.value.value is False:
                        include_in_schema = False

                local_prefix = router_prefixes.get((path, router_var), "")
                mount_prefix = included_prefixes.get(router_var, "")
                full_path = _join_route_prefix(_join_route_prefix(mount_prefix, local_prefix), sub_path)
                sig_info = _extract_handler_params(node)
                for m in methods:
                    routes.append(
                        {
                            "key": f"{m} {full_path}",
                            "method": m,
                            "path": full_path,
                            "local_path": _join_route_prefix(local_prefix, sub_path),
                            "router": router_var,
                            "file": path,
                            "symbol": node.name,
                            "lines": [node.lineno, node.end_lineno or node.lineno],
                            "include_in_schema": include_in_schema,
                            "params": sig_info["params"],
                            "has_opaque_container": sig_info["has_opaque_container"],
                        }
                    )
    return {"routes": routes, "opaque_prefixes": opaque_prefixes}


def _static_finding(detector_suffix: str, key: str, route: dict, message: str) -> dict:
    detector = "api_" + detector_suffix
    lines = route.get("lines") or [1, 1]
    return asdict(
        Finding(
            detector=detector,
            symbol=route.get("symbol") or key,
            path=route.get("file") or "<contract>",
            start_line=int(lines[0]),
            end_line=int(lines[1]),
            confidence=_confidence_for(detector),
            evidence=(key, message),
            resolution_source="openapi_static_ast",
        )
    )


def compare_openapi_to_python_sources(
    document: dict,
    py_files: dict[str, str],
    *,
    allow_partial_route_matching: bool = True,
) -> dict:
    """Zero-boot comparison between an OpenAPI document and static Python route handlers."""
    contract, unknown_paths = contract_operations(document)
    extracted = extract_python_route_handlers(py_files)
    static_routes = [r for r in extracted["routes"] if r["include_in_schema"]]
    opaque_prefixes = extracted["opaque_prefixes"]

    registrations: dict[str, list[dict]] = defaultdict(list)
    for r in static_routes:
        registrations[r["key"]].append(r)

    pairs, ambiguous = align_operations(contract, registrations)
    if allow_partial_route_matching:
        for c_key in sorted(contract.keys() - pairs.keys()):
            if c_key in ambiguous:
                continue
            c_method, c_path = c_key.split(" ", 1)
            c_norm = PATH_PARAMETER.sub("{}", c_path)
            matches: list[dict] = []
            for r in static_routes:
                if r["method"] != c_method:
                    continue
                r_norm = PATH_PARAMETER.sub("{}", r["local_path"])
                if r_norm != "/" and (c_norm == r_norm or c_norm.endswith(r_norm)):
                    matches.append(r)
            if len(matches) == 1:
                pairs[c_key] = matches[0]["key"]

    findings: list[dict] = []
    unscored: dict[str, list[str]] = {}
    unmatched: list[str] = []

    for c_key in sorted(contract):
        c_path = c_key.split(" ", 1)[1]
        if c_path in unknown_paths:
            unscored[c_key] = [f"Unsupported OpenAPI path: {unknown_paths[c_path]}"]
            continue
        if c_key in ambiguous:
            unscored[c_key] = ["Ambiguous route match"]
            continue
        r_key = pairs.get(c_key)
        if not r_key:
            unmatched.append(c_key)
            if not allow_partial_route_matching and not opaque_prefixes:
                findings.append(
                    _static_finding(
                        "route_missing",
                        c_key,
                        {},
                        "Documented OpenAPI operation has no static Python route handler",
                    )
                )
            continue
        cands = registrations.get(r_key, [])
        if len(cands) != 1:
            unscored[c_key] = ["Ambiguous duplicate static route registration"]
            continue
        route = cands[0]
        c_fields = contract[c_key]["fields"]
        c_gaps = contract[c_key]["gaps"]
        if c_gaps:
            unscored[c_key] = c_gaps
            continue
        params = route["params"]
        if route["has_opaque_container"]:
            unscored[c_key] = ["Handler uses **kwargs, Request, or Depends/Body container; parameter checks abstained"]
            continue

        for wire, spec in sorted(c_fields.items()):
            if wire.startswith("path/"):
                pname = wire[5:]
                if pname not in params:
                    findings.append(
                        _static_finding(
                            "path_binding",
                            c_key,
                            route,
                            f"Contract path parameter '{pname}' is missing from handler signature '{route['symbol']}'",
                        )
                    )
            elif wire.startswith("query/"):
                qname = wire[6:]
                if qname not in params:
                    if spec["required"]:
                        findings.append(
                            _static_finding(
                                "parameter_missing",
                                c_key,
                                route,
                                f"Required contract query parameter '{qname}' missing from handler '{route['symbol']}'",
                            )
                        )
                elif bool(spec["required"]) != bool(params[qname]["required"]):
                    findings.append(
                        _static_finding(
                            "required",
                            c_key,
                            route,
                            f"{wire}: contract required={bool(spec['required'])}, handler required={bool(params[qname]['required'])}",
                        )
                    )

    return {
        "contract_operations": sorted(contract),
        "static_routes": len(static_routes),
        "aligned_operations": dict(sorted(pairs.items())),
        "unmatched_contract_operations": unmatched,
        "opaque_prefixes": opaque_prefixes,
        "unsupported_paths": unknown_paths,
        "unscored": unscored,
        "findings": findings,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--app", required=True, help="Installed/importable module:app")
    p.add_argument("--root", type=Path, required=True, help="Root of the Python files to index")
    p.add_argument("--spec", type=Path, required=True)
    p.add_argument("--builder", default=None)
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--observations", type=Path, help="JSON list of explicit per-sink forwarding probes")
    args = p.parse_args()
    root = args.root.resolve()
    sys.path.insert(0, str(root))
    module, attr = args.app.split(":", 1)
    app = getattr(importlib.import_module(module), attr)
    document = _load_spec_document(args.spec)
    result = compare(app, document, root, build_index(root, args.builder))
    if args.observations:
        result["forwarding"] = [
            evaluate_forwarding(result, probe) for probe in json.loads(args.observations.read_bytes())
        ]
        result["findings"].extend(r["finding"] for r in result["forwarding"] if r["finding"])
    args.output.write_bytes((json.dumps(result, sort_keys=True, indent=2) + "\n").encode())


if __name__ == "__main__":
    main()
