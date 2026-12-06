"""Optional tree-sitter Rust AST auditor for trait-delegation omissions."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from .anchor import strip_rust_comments_and_strings
from .delta import rank_findings
from .model import Finding
from .value_surface import tag_findings


class RustAstUnavailableError(RuntimeError):
    """Raised when optional tree-sitter Rust AST dependencies are missing."""


_TRIVIAL_DEFAULT_METHODS = frozenset(
    {
        "fmt",
        "clone",
        "default",
        "eq",
        "ne",
        "hash",
        "drop",
        "deref",
        "deref_mut",
        "from",
        "into",
        "as_ref",
        "as_mut",
        "try_from",
        "try_into",
        "partial_cmp",
        "cmp",
        "serialize",
        "deserialize",
    }
)


@dataclass(frozen=True)
class _TraitSpec:
    name: str
    required_methods: frozenset[str]
    default_methods: frozenset[str]
    input_defaults: Mapping[str, frozenset[str]]


def _line_number(source_bytes: bytes, byte_offset: int) -> int:
    return source_bytes.count(b"\n", 0, max(0, byte_offset)) + 1


def _get_rust_parser():
    try:
        import tree_sitter
        import tree_sitter_rust
    except ImportError as exc:
        raise RustAstUnavailableError(
            "Optional Rust AST parsing requires `tree-sitter` and `tree-sitter-rust`. "
            "Install optional AST dependencies: `pip install coherion-mipcode[ast]`."
        ) from exc
    return tree_sitter.Parser(tree_sitter.Language(tree_sitter_rust.language()))


def _node_text(source_bytes: bytes, node) -> str:
    return source_bytes[node.start_byte : node.end_byte].decode("utf-8", errors="replace")


def _base_type_ident(source_bytes: bytes, node) -> str | None:
    if node is None:
        return None
    kind = node.type
    if kind in ("type_identifier", "identifier"):
        return _node_text(source_bytes, node)
    if kind == "generic_type":
        return _base_type_ident(source_bytes, node.child_by_field_name("type"))
    if kind == "scoped_type_identifier":
        return _base_type_ident(source_bytes, node.child_by_field_name("name"))
    for child in node.named_children:
        if child.type in ("type_identifier", "generic_type", "scoped_type_identifier"):
            res = _base_type_ident(source_bytes, child)
            if res:
                return res
    return None


def _is_cfg_test_attr(source_bytes: bytes, node) -> bool:
    return node.type == "attribute_item" and "cfg" in _node_text(source_bytes, node) and "test" in _node_text(source_bytes, node)


def _walk_non_test(source_bytes: bytes, root_node):
    """Yield AST nodes outside `#[cfg(test)]` modules or test functions."""
    stack = [root_node]
    while stack:
        node = stack.pop()
        children = node.children
        skip_next = False
        ordered = []
        pending_test_attr = False
        for child in children:
            if _is_cfg_test_attr(source_bytes, child):
                pending_test_attr = True
                continue
            if pending_test_attr and child.type in ("mod_item", "function_item", "impl_item"):
                pending_test_attr = False
                skip_next = True
            if skip_next:
                skip_next = False
                continue
            pending_test_attr = False
            ordered.append(child)
        yield node
        for child in reversed(ordered):
            stack.append(child)


def _first_syntax_error(source_bytes: bytes, node) -> tuple[str, int] | None:
    stack = [node]
    while stack:
        cur = stack.pop()
        if cur.type == "ERROR" or cur.is_missing:
            line = _line_number(source_bytes, cur.start_byte)
            reason = "missing syntax token" if cur.is_missing else "syntax error"
            return reason, line
        for child in reversed(cur.children):
            stack.append(child)
    return None


def _fn_has_self_receiver(fn_node) -> bool:
    """Return True if the Rust function signature takes a `self` receiver parameter."""
    params = fn_node.child_by_field_name("parameters")
    if params is None:
        return False
    for param in params.named_children:
        if param.type == "self_parameter":
            return True
        pat = param.child_by_field_name("pattern")
        if pat is not None and pat.type == "self":
            return True
    return False


def _default_method_uses_self(source_bytes: bytes, fn_node) -> bool:
    """Return True if a trait default method body invokes/forwards via `self` or `Self::`."""
    body = fn_node.child_by_field_name("body")
    if body is None:
        return False
    stack = [body]
    while stack:
        cur = stack.pop()
        if cur.type == "self":
            return True
        if cur.type in ("scoped_identifier", "scoped_type_identifier"):
            path_node = cur.child_by_field_name("path")
            if path_node is not None and _node_text(source_bytes, path_node) == "Self":
                return True
        for child in reversed(cur.children):
            stack.append(child)
    return False


def _method_delegates(source_bytes: bytes, fn_node, method_name: str, trait_name: str) -> bool:
    body = fn_node.child_by_field_name("body")
    if body is None:
        return False
    stack = [body]
    while stack:
        cur = stack.pop()
        if cur.type == "call_expression":
            callee = cur.child_by_field_name("function")
            if callee is not None:
                if callee.type == "field_expression":
                    field = callee.child_by_field_name("field")
                    if field is not None and _node_text(source_bytes, field) == method_name:
                        return True
                elif callee.type == "scoped_identifier":
                    name_node = callee.child_by_field_name("name")
                    if name_node is not None and _node_text(source_bytes, name_node) == method_name:
                        return True
        elif cur.type == "scoped_identifier":
            path_node = cur.child_by_field_name("path")
            name_node = cur.child_by_field_name("name")
            if (
                path_node is not None
                and name_node is not None
                and _node_text(source_bytes, path_node) == trait_name
                and _node_text(source_bytes, name_node) == method_name
            ):
                return True
        for child in reversed(cur.children):
            stack.append(child)
    return False


def _field(node, key: str) -> str:
    if node is None:
        return ""
    child = node.child_by_field_name(key)
    return child.text.decode("utf-8", errors="replace") if child is not None else ""


def _inside(node):
    """Visit named nodes in a body without following nested item definitions."""
    if node is None:
        return
    yield node
    for child in node.named_children:
        if child.type not in {"function_item", "impl_item", "trait_item", "mod_item", "macro_definition"}:
            yield from _inside(child)


def _method_call(node):
    if node is None or node.type != "call_expression":
        return None
    callee = node.child_by_field_name("function")
    return callee if callee is not None and callee.type == "field_expression" else None


def _builder_chain(node) -> bool:
    setters: list[str] = []
    while node is not None and node.type == "call_expression":
        method = _method_call(node)
        if method is None:
            callee = node.child_by_field_name("function")
            fluent = any(s.startswith(("with_", "set_")) for s in setters) or ("build" in setters and len(setters) > 1)
            return bool(
                fluent
                and callee is not None
                and callee.type == "scoped_identifier"
                and _field(callee, "name") in {"new", "default", "builder"}
            )
        setters.append(_field(method, "field"))
        node = method.child_by_field_name("value")
    return False


def _ast_finding(rule: str, path: str, symbol: str, source_bytes: bytes, node, message: str) -> Finding:
    return Finding(
        detector=rule,
        symbol=symbol,
        path=path,
        start_line=_line_number(source_bytes, node.start_byte),
        end_line=_line_number(source_bytes, node.end_byte),
        confidence="medium",
        evidence=(message,),
        resolution_source="tree_sitter_ast",
    )


def _unused_parameters(method, nodes):
    params = method.child_by_field_name("parameters")
    if params is None:
        return
    used = {n.text for n in nodes if n.type == "identifier"}
    for param in params.named_children:
        if param.type == "parameter":
            pattern = param.child_by_field_name("pattern")
            if pattern is not None and pattern.type == "identifier" and pattern.text not in used:
                yield param


def _input_default(method) -> frozenset[str]:
    """A branching default derives a decision from self but discards a caller input."""
    body = method.child_by_field_name("body")
    if body is None:
        return frozenset()
    nodes = list(_inside(body))
    if not any(n.type in {"match_expression", "if_expression"} for n in nodes):
        return frozenset()
    if not any(_unused_parameters(method, nodes)):
        return frozenset()
    return frozenset(
        _field(call, "field")
        for n in nodes
        if (call := _method_call(n)) is not None and _field(call, "value") == "self"
    )


def _loop_cases(loop):
    """Identify plain enum dispatch over the key of an option collection."""
    iterator = loop.child_by_field_name("value")
    call = _method_call(iterator)
    if call is None or _field(call, "field") not in {"iter", "into_iter"}:
        return
    collection = call.child_by_field_name("value")
    if collection is None or collection.type != "field_expression":
        return
    pattern = loop.child_by_field_name("pattern")
    body = loop.child_by_field_name("body")
    if pattern is None or body is None:
        return
    names = [n.text for n in _inside(pattern) if n.type == "identifier"]
    if not names:
        return
    for match in _inside(body):
        if match.type != "match_expression":
            continue
        match_val = match.child_by_field_name("value")
        match_body = match.child_by_field_name("body")
        if match_val is None or match_body is None or match_val.text != names[0]:
            continue
        groups: dict[tuple[str, str], set[str]] = {}
        passthrough = False
        for arm in match_body.named_children:
            if arm.type != "match_arm":
                continue
            pat = arm.child_by_field_name("pattern")
            value = arm.child_by_field_name("value")
            if pat is None or value is None:
                continue
            if pat.text == b"_":
                parent = match.parent
                left = parent.child_by_field_name("left") if parent is not None else None
                passthrough = bool(
                    parent is not None
                    and parent.type == "assignment_expression"
                    and value.type == "identifier"
                    and left is not None
                    and left.text == value.text
                )
                continue
            if pat.child_by_field_name("condition") is not None or not pat.named_children:
                continue
            variant = pat.named_children[0]
            if variant.type == "tuple_struct_pattern":
                variant = variant.child_by_field_name("type")
            if variant is not None and variant.type == "scoped_identifier":
                uses_value = any(n.type == "identifier" and n.text in names[1:] for n in _inside(value))
                if uses_value:
                    groups.setdefault((_field(variant, "path"), _field(variant, "name")), set())
        # Separate outer loop: collect variants per enum path
        enum_cases: dict[str, set[str]] = {}
        for enum_path, vname in groups:
            enum_cases.setdefault(enum_path, set()).add(vname)
        for enum_path, cases in enum_cases.items():
            yield (_field(collection, "field"), enum_path), cases, passthrough, match


def _impl_options(path: str, source_bytes: bytes, impl):
    body = impl.child_by_field_name("body")
    if body is None:
        return
    wrapper = _field(impl, "type")
    loops = []
    for method in body.named_children:
        if method.type != "function_item":
            continue
        mbody = method.child_by_field_name("body")
        if mbody is None:
            continue
        symbol = f"{wrapper}::{_field(method, 'name')}"
        nodes = list(_inside(mbody))
        if any(_builder_chain(n) for n in nodes):
            for param in _unused_parameters(method, nodes):
                typ = param.child_by_field_name("type")
                if typ is not None and any(
                    n.type == "type_identifier" and n.text.endswith((b"Options", b"Config", b"Settings"))
                    for n in _inside(typ)
                ):
                    yield _ast_finding(
                        "rust_unused_builder_option",
                        path,
                        symbol,
                        source_bytes,
                        param,
                        f"Builder constructed without reading parameter {_field(param, 'pattern')} of type {typ.text.decode('utf-8', errors='replace')}",
                    )
        for loop in (n for n in nodes if n.type == "for_expression"):
            for key, variants, catchall, match in _loop_cases(loop):
                loops.append((symbol, key, variants, catchall, match))
    for symbol, key, seen, catchall, match in loops:
        if not catchall or len(seen) < 2:
            continue
        peers = [
            (other, variants)
            for other, peer_key, variants, _, _ in loops
            if other != symbol and peer_key == key and seen < variants
        ]
        for variant in sorted(set().union(*(variants - seen for _, variants in peers))):
            witness = next(other for other, variants in peers if variant in variants)
            yield _ast_finding(
                "rust_option_match_omission",
                path,
                symbol,
                source_bytes,
                match,
                f"{key[1]}::{variant} is forwarded by {witness} on .{key[0]}; here the wildcard returns the unchanged builder",
            )


def audit_rust_workspace_with_diagnostics(
    files: Mapping[str, str],
) -> tuple[list[Finding], dict[str, str]]:
    """Audit Rust workspace files via tree-sitter for missing trait delegation overrides."""
    parser = _get_rust_parser()
    parse_errors: dict[str, str] = {}
    parsed_trees: list[tuple[str, bytes, object]] = []
    traits_by_name: dict[str, list[_TraitSpec]] = {}

    for path in sorted(files):
        norm = path.replace("\\", "/")
        if "/tests/" in f"/{norm}/" or norm.endswith("_test.rs") or norm.endswith("_tests.rs"):
            continue
        text = files[path]
        data = text.encode("utf-8")
        tree = parser.parse(data)
        err = _first_syntax_error(data, tree.root_node)
        if err is not None:
            parse_errors[path] = f"{err[0]} at line {err[1]}"
            continue
        parsed_trees.append((path, data, tree.root_node))
        for node in _walk_non_test(data, tree.root_node):
            if node.type != "trait_item":
                continue
            name_node = node.child_by_field_name("name")
            decl_list = node.child_by_field_name("body")
            if name_node is None or decl_list is None:
                continue
            tname = _node_text(data, name_node)
            required: set[str] = set()
            defaults: set[str] = set()
            input_defaults: dict[str, frozenset[str]] = {}
            for member in decl_list.named_children:
                if member.type == "function_signature_item":
                    mnode = member.child_by_field_name("name")
                    if mnode is not None:
                        required.add(_node_text(data, mnode))
                elif member.type == "function_item":
                    mnode = member.child_by_field_name("name")
                    if mnode is not None:
                        mname = _node_text(data, mnode)
                        if _fn_has_self_receiver(member) and (accessors := _input_default(member)):
                            input_defaults[mname] = accessors
                        if (
                            mname not in _TRIVIAL_DEFAULT_METHODS
                            and _fn_has_self_receiver(member)
                            and not _default_method_uses_self(data, member)
                        ):
                            defaults.add(mname)
            traits_by_name.setdefault(tname, []).append(
                _TraitSpec(
                    name=tname,
                    required_methods=frozenset(required),
                    default_methods=frozenset(defaults),
                    input_defaults=input_defaults,
                )
            )

    findings: list[Finding] = []
    for path, data, root_node in parsed_trees:
        for node in _walk_non_test(data, root_node):
            if node.type != "impl_item":
                continue
            findings.extend(_impl_options(path, data, node))
            trait_node = node.child_by_field_name("trait")
            type_node = node.child_by_field_name("type")
            decl_list = node.child_by_field_name("body")
            if trait_node is None or type_node is None or decl_list is None:
                continue
            trait_name = _base_type_ident(data, trait_node)
            wrapper_name = _base_type_ident(data, type_node)
            if not trait_name or not wrapper_name:
                continue
            candidates = traits_by_name.get(trait_name, [])
            if len(candidates) != 1:
                continue
            spec = candidates[0]
            implemented: set[str] = set()
            delegating: set[str] = set()
            for member in decl_list.named_children:
                if member.type != "function_item":
                    continue
                mnode = member.child_by_field_name("name")
                if mnode is None:
                    continue
                mname = _node_text(data, mnode)
                implemented.add(mname)
                if _method_delegates(data, member, mname, trait_name):
                    delegating.add(mname)
            for name, accessors in sorted(spec.input_defaults.items()):
                if name not in implemented and len(delegating) >= 2 and accessors & delegating:
                    findings.append(
                        _ast_finding(
                            "rust_default_input_delegation",
                            path,
                            wrapper_name,
                            data,
                            node,
                            f"Missing {name}: the inherited default ignores a call input and branches on a delegated accessor ({', '.join(sorted(accessors & delegating))})",
                        )
                    )
            if not spec.default_methods or len(spec.default_methods) > 12:
                continue
            missing_defaults = sorted(spec.default_methods - implemented)
            if not missing_defaults or len(delegating) < 2:
                continue
            delegating_defaults = delegating & spec.default_methods
            if not delegating_defaults and len(delegating) < 3:
                continue
            findings.append(
                Finding(
                    detector="rust_trait_delegation_omission",
                    symbol=f"{wrapper_name} ({trait_name})",
                    path=path,
                    start_line=_line_number(data, node.start_byte),
                    end_line=_line_number(data, node.end_byte),
                    confidence="high",
                    evidence=(
                        f"`impl {trait_name} for {wrapper_name}` delegates {len(delegating)} method(s) "
                        f"but omits default method(s): {', '.join(missing_defaults)}",
                    ),
                    resolution_source="tree_sitter_ast",
                )
            )

    masked = {p: strip_rust_comments_and_strings(files[p]) for p, _, _ in parsed_trees}
    return list(rank_findings(tag_findings(findings, masked))), parse_errors


def audit_rust_workspace(files: Mapping[str, str]) -> list[Finding]:
    """Audit Rust workspace files via optional tree-sitter-rust AST."""
    findings, _ = audit_rust_workspace_with_diagnostics(files)
    return findings
