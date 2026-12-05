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


def _first_syntax_error(node) -> tuple[str, int] | None:
    stack = [node]
    while stack:
        cur = stack.pop()
        if cur.type == "ERROR" or cur.is_missing:
            line = cur.start_point[0] + 1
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
        err = _first_syntax_error(tree.root_node)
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
            for member in decl_list.named_children:
                if member.type == "function_signature_item":
                    mnode = member.child_by_field_name("name")
                    if mnode is not None:
                        required.add(_node_text(data, mnode))
                elif member.type == "function_item":
                    mnode = member.child_by_field_name("name")
                    if mnode is not None:
                        mname = _node_text(data, mnode)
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
                )
            )

    findings: list[Finding] = []
    for path, data, root_node in parsed_trees:
        for node in _walk_non_test(data, root_node):
            if node.type != "impl_item":
                continue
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
            if not spec.default_methods or len(spec.default_methods) > 12:
                continue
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
                    start_line=node.start_point[0] + 1,
                    end_line=node.end_point[0] + 1,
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
