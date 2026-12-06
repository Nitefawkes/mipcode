"""Declaration-local Solidity authorization evidence, bounded to two helper hops."""
from __future__ import annotations

import re

from .auth_evidence import (
    AuthorizationEvidence, body_statements, compact, identifiers, name, named, node_text, site, syntax,
)


def first_argument(statement):
    # Read the actual call argument node so a disjunction or a message string
    # cannot be mistaken for a checked predicate.
    n = statement
    for kind in ("statement", "expression_statement", "expression"):
        if n.type != kind or len(n.named_children) != 1:
            return None
        n = n.named_children[0]
    if n.type != "call_expression" or compact(n.child_by_field_name("function")) != "require":
        return None
    args = named(n, "call_argument")
    return compact(args[0]) if args else None


def analyze(path, source, contract, symbol, role):
    identifiers(contract, symbol, role)
    result = AuthorizationEvidence(path, f"{contract}.{symbol}", role)
    root = syntax("solidity", source)
    if root.has_error:
        return result.unresolved("Solidity source has syntax errors")
    contracts = [c for c in named(root, "contract_declaration") if name(c) == contract]
    if len(contracts) != 1:
        return result.unresolved("contract missing or ambiguous")
    scope = contracts[0].child_by_field_name("body")
    funcs, mods = named(scope, "function_definition"), named(scope, "modifier_definition")
    states = {name(s): compact(s.child_by_field_name("type")) for s in named(scope, "state_variable_declaration")}
    if states.get(role) not in {"address", "addresspayable", "mapping(address=>bool)"}:
        return result.unresolved("local role storage missing or unsupported")
    if any(name(f) in {"require", "revert", "msg", "block"} for f in funcs + named(root, "function_definition")) or "msg" in states or "block" in states:
        return result.unresolved("shadowed builtin")
    entries = [f for f in funcs if name(f) == symbol]
    if len(entries) != 1:
        return result.unresolved("function missing or overloaded")
    fn = entries[0]
    bindings = {"msg.sender"}
    for depth in range(3):
        result.call_path.append(site(fn, name(fn), "entry" if depth == 0 else "helper", source))
        params = named(fn, "parameter")
        if {name(p) for p in params} & {role, "msg", "block", "require", "revert"}:
            return result.unresolved("parameter shadows storage or a builtin")
        if any(n.type in {"virtual", "override_specifier"} or compact(n) == "virtual" for n in fn.named_children):
            return result.unresolved("virtual declaration or override requires dispatch resolution")
        invocations = named(fn, "modifier_invocation")
        if invocations:
            result.call_sites.append(site(invocations[0], name(fn), node_text(invocations[0]), source))
            if len(invocations) != 1 or depth == 2:
                return result.unresolved("modifier ordering or depth unresolved")
            label = re.fullmatch(r"([A-Za-z_]\w*)(?:\(\))?", compact(invocations[0]))
            targets = [m for m in mods if label and name(m) == label[1]]
            if len(targets) != 1:
                return result.unresolved("modifier declaration unavailable")
            fn = targets[0]
            bindings = {"msg.sender"}
            continue
        stmts = body_statements(fn)
        if not stmts:
            return result.unresolved("empty guard path")
        stmt = stmts[0]
        expr = compact(stmt)
        if fn.type == "modifier_definition" and (not any(compact(s) == "_;" for s in stmts[1:]) or expr == "_;"):
            return result.unresolved("guard before modifier continuation unavailable")
        predicate = first_argument(stmt)
        revert = re.fullmatch(r"if\(([^()]+)\)(?:revert\(\);|\{revert\(\);\})", expr)
        relation = None
        for caller in sorted(bindings):
            if states[role] == "mapping(address=>bool)":
                if predicate == f"{role}[{caller}]":
                    relation = predicate
            elif predicate in (f"{caller}=={role}", f"{role}=={caller}"):
                relation = predicate
            elif revert and revert[1] in (f"{caller}!={role}", f"{role}!={caller}"):
                relation = revert[1]
        if relation is not None:
            if depth and caller != "msg.sender":
                origin = next((s for s in result.call_sites if "msg.sender" in s["detail"]), None)
                if origin:
                    result.signer_evidence.append({**origin, "detail": "msg.sender supplied to helper"})
            result.signer_evidence.append(site(stmt, name(fn), "msg.sender bound to the requested role", source))
            result.relation_evidence.append(site(stmt, name(fn), relation, source))
            result.classification = "authorized"
            return result
        if predicate and states[role] in {"address", "addresspayable"}:
            for table, kind in states.items():
                if kind != "mapping(address=>mapping(address=>bool))" or table in {name(p) for p in params}:
                    continue
                if any(predicate == f"{table}[{role}][{caller}]" for caller in bindings):
                    result.alternative_evidence.append(site(stmt, name(fn), predicate, source))
                    result.classification = "alternate_barrier"
                    result.reason = "caller checked against the role's operator table; grant provenance unknown"
                    return result
        if predicate and len(stmts) >= 3:
            queued = re.fullmatch(r"([A-Za-z_]\w*)\[msg\.data\]!=0", predicate)
            if queued:
                slot = queued[1] + "[msg.data]"
                if (states.get(queued[1]) == "mapping(bytes=>uint256)"
                        and queued[1] not in {name(p) for p in params}
                        and first_argument(stmts[1]) == "block.timestamp>=" + slot
                        and compact(stmts[2]) == slot + "=0;"):
                    result.alternative_evidence.extend(site(s, name(fn), node_text(s).strip(), source) for s in stmts[:3])
                    result.classification = "alternate_barrier"
                    result.reason = "scheduled operation checked and consumed; execution signer role unestablished"
                    return result
        call = re.fullmatch(r"([A-Za-z_]\w*)\(([^(),]*)\);", expr)
        if call and call[1] not in {"require", "revert", "assert"}:
            result.call_sites.append(site(stmt, name(fn), node_text(stmt).strip(), source))
            targets = [f for f in funcs if name(f) == call[1]]
            if len(targets) != 1 or depth == 2:
                return result.unresolved("helper missing, overloaded, or beyond two hops")
            fn = targets[0]
            if not any(compact(v) in {"internal", "private"} for v in named(fn, "visibility")):
                return result.unresolved("helper dispatch is not local")
            args = call[2].split(",") if call[2] else []
            formals = named(fn, "parameter")
            if len(args) != len(formals):
                return result.unresolved("argument binding unavailable")
            bindings = {"msg.sender"} | {name(p) for p, arg in zip(formals, args) if arg in bindings
                                          and compact(p.child_by_field_name("type")) == "address"}
            continue
        if depth or expr.startswith(("if", "this.")) or (predicate and "(" in predicate) or (
            "(" in expr and predicate is None
        ):
            return result.unresolved("mandatory local relation or call arguments unresolved")
        return result
    return result.unresolved("helper depth exceeded")
