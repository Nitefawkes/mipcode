"""Conservative same-module Anchor signer/relation evidence."""
from __future__ import annotations

import re

from .auth_evidence import (
    AuthorizationEvidence, body_statements, compact, identifiers, name, named, node_text, site, syntax,
)


def modules(root):
    yield root
    for mod in named(root, "mod_item"):
        body = mod.child_by_field_name("body")
        if body is not None:
            yield from modules(body)


def attributes(node):
    prior = node.prev_named_sibling
    while prior is not None and prior.type in {"attribute_item", "line_comment", "block_comment"}:
        if prior.type == "attribute_item":
            yield prior
        prior = prior.prev_named_sibling


def terms(attr):
    # Split at outer commas only. An equality inside a nested expression cannot
    # be reinterpreted as a distinct account constraint.
    match = re.fullmatch(r"#\[account\((.*)\)\]", compact(attr), re.DOTALL)
    if not match:
        return []
    parts, start, depth = [], 0, 0
    for index, char in enumerate(match[1]):
        if char in "\"'":  # unsupported literal syntax
            return []
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
        elif char == "," and depth == 0:
            parts.append(match[1][start:index])
            start = index + 1
    return parts + [match[1][start:]]


def parameters(fn):
    return named(fn.child_by_field_name("parameters"), "parameter")


def analyze(path, source, symbol, account, role):
    identifiers(symbol, account, role)
    result = AuthorizationEvidence(path, symbol, role, account=account)
    root = syntax("anchor", source)
    if root.has_error:
        return result.unresolved("Rust source has syntax errors")
    matches = [(scope, st) for scope in modules(root) for st in named(scope, "struct_item") if name(st) == symbol]
    if len(matches) != 1:
        return result.unresolved("account struct missing or ambiguous")
    scope, st = matches[0]
    if not any(re.fullmatch(r"#\[derive\((?:\w+,)*Accounts(?:,\w+)*,?\)\]", compact(a)) for a in attributes(st)):
        return result.unresolved("Accounts derive unavailable")
    body = st.child_by_field_name("body")
    if body is None:
        return result.unresolved("account fields unavailable")
    fields = {name(f): f for f in named(body, "field_declaration")}
    if account not in fields or role not in fields:
        return result.unresolved("requested account or role field missing")
    field, principal = fields[account], fields[role]
    if any(compact(a).startswith(("#[cfg(", "#[cfg_attr(")) for entity in (st, field, principal)
           for a in attributes(entity)):
        return result.unresolved("conditional account declaration")
    role_type = compact(principal.child_by_field_name("type"))
    role_attrs = list(attributes(principal))
    signer_attr = next((a for a in role_attrs if "signer" in terms(a)), None)
    declared_signer = re.fullmatch(r"Signer<'\w+>", role_type)
    checked_wrapper = re.fullmatch(
        r"(?:AccountInfo|UncheckedAccount|SystemAccount|Account|AccountLoader|InterfaceAccount)<'\w+(?:,[\w:]+)?>",
        role_type,
    )
    if declared_signer or (signer_attr is not None and checked_wrapper):
        result.signer_evidence.append(site(signer_attr or principal, symbol, f"{role} requires a signature", source))
        result.classification = "signer_only"
    if not re.fullmatch(r"(?:Account|AccountLoader|InterfaceAccount)<'\w+,[\w:]+>", compact(field.child_by_field_name("type"))):
        return result.unresolved("unsupported account wrapper")
    wanted = {f"has_one={role}", f"constraint={account}.{role}=={role}.key()",
              f"constraint={role}.key()=={account}.{role}"}
    for attr in attributes(field):
        for term in terms(attr):
            # Anchor permits a custom error after a constraint.
            relation = term.partition("@")[0]
            if relation in wanted:
                evidence = site(attr, symbol, relation, source)
                if relation.startswith("has_one="):
                    match = re.search(r"\bhas_one\s*=\s*" + re.escape(role) + r"\b", node_text(attr))
                    if match:
                        evidence["line"] += node_text(attr)[:match.start()].count("\n")
                result.relation_evidence.append(evidence)
                result.classification = "authorized" if result.signer_evidence else "relation_only"
                return result

    functions = named(scope, "function_item")
    handlers = [(fn, node_text(p.child_by_field_name("pattern"))) for fn in functions for p in parameters(fn)
                if compact(p.child_by_field_name("type")) == f"Context<{symbol}>"]
    if len(handlers) != 1:
        return result.unresolved("unique local handler for the requested Context unavailable")
    fn, ctx = handlers[0]
    origins = {f"{ctx}.accounts.{account}.{role}": "stored", f"{ctx}.accounts.{role}.key()": "principal"}
    for depth in range(3):
        if any(compact(a).startswith(("#[cfg(", "#[cfg_attr(")) for a in attributes(fn)):
            return result.unresolved("conditional handler or helper declaration")
        statements = body_statements(fn)
        if not statements:
            break
        stmt = statements[0]
        result.call_path.append(site(fn, name(fn), "handler" if depth == 0 else "helper", source))
        expr = compact(stmt)
        guard = re.fullmatch(r"require_keys_eq!\(([^,]+),([^,]+)\);", expr)
        if guard:
            if {origins.get(guard[1]), origins.get(guard[2])} != {"stored", "principal"}:
                return result.unresolved("comparison does not bind the requested signer and stored relation")
            if any(n.type == "macro_definition" and name(n) == "require_keys_eq" for n in scope.named_children):
                return result.unresolved("shadowed guard macro")
            result.relation_evidence.append(site(stmt, name(fn), node_text(stmt).strip(), source))
            result.classification = "authorized" if result.signer_evidence else "relation_only"
            return result
        call = re.fullmatch(r"([A-Za-z_]\w*)\(([^,]+),([^,]+)\)\?;", expr)
        if call:
            result.call_sites.append(site(stmt, name(fn), node_text(stmt).strip(), source))
            callees = [f for f in functions if name(f) == call[1]]
            if depth == 2 or len(callees) != 1:
                return result.unresolved("helper missing, ambiguous, or beyond two hops")
            fn = callees[0]
            params = parameters(fn)
            if len(params) != 2 or any(compact(p.child_by_field_name("type")) != "Pubkey" for p in params):
                return result.unresolved("unsupported helper parameter types")
            origins = {compact(p.child_by_field_name("pattern")): origins.get(arg) for p, arg in zip(params, call.groups()[1:])}
            continue
        if depth or "?" in expr or "::" in expr or expr.startswith("if") or re.match(r"let_=(?:\w+)\(", expr):
            return result.unresolved("no unconditional error-propagating local guard before the effect")
        break
    return result
