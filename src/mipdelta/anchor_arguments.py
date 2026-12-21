"""Source agreement on explicit Anchor argument roles. Optional syntax parsers."""

from __future__ import annotations
from collections import Counter
from dataclasses import dataclass
import re
from .consumer_drift import ConsumerSource, SlotVerificationRequest, _pinned


@dataclass(frozen=True)
class ArgumentCheck:
    status: str
    reason: str
    expected: tuple[str, ...] = ()
    observed: tuple[str | None, ...] = ()
    line: int | None = None
    request: SlotVerificationRequest | None = None
    start_byte: int | None = None


def _role(s):
    if not isinstance(s, str) or not re.fullmatch(
        r"[A-Za-z][A-Za-z0-9]*(?:_[a-z][a-z0-9]*)*", s
    ):
        return None
    s = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", s)
    return re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s).lower()


def _nodes(root):
    pending = [root]
    while pending:
        node = pending.pop()
        yield node
        pending.extend(node.named_children)


def _text(node):
    return node.text.decode() if node else ""


def _children(node):
    return [
        n
        for n in node.named_children
        if n.type not in ("comment", "line_comment", "block_comment")
    ]


def _calls(root, language, receiver, instruction):
    qualifiers = {receiver + "::instruction"}
    if language == "rust":
        for node in root.named_children:
            if node.type == "use_declaration":
                match = re.fullmatch(
                    r"use\s+" + re.escape(receiver) + r"::instruction\s+as\s+(\w+)\s*;",
                    _text(node),
                )
                if match:
                    qualifiers.add(match.group(1))
    for call in _nodes(root):
        if language == "rust" and call.type == "struct_expression":
            qualifier, _, ty = _text(call.child_by_field_name("name")).rpartition("::")
            if qualifier == receiver + "::client::args" and _role(ty) == instruction:
                yield call, _children(call.child_by_field_name("body"))
            continue
        if call.type != "call_expression":
            continue
        fn = call.child_by_field_name("function")
        args = call.child_by_field_name("arguments")
        if not fn or not args:
            continue
        if language == "typescript":
            if fn.type != "member_expression":
                continue
            obj = fn.child_by_field_name("object")
            if (
                _text(obj) in (receiver + ".methods", receiver + ".instruction")
                and _role(_text(fn.child_by_field_name("property"))) == instruction
            ):
                items = _children(args)
                if _text(obj).endswith(".instruction"):
                    # Legacy Anchor requires an explicit trailing context.
                    if (
                        not items
                        or items[-1].type != "object"
                        or not any(
                            (
                                field.type == "pair"
                                and _text(field.child_by_field_name("key"))
                                == "accounts"
                            )
                            or (
                                field.type == "shorthand_property_identifier"
                                and _text(field) == "accounts"
                            )
                            for field in _children(items[-1])
                        )
                    ):
                        yield call, None
                        continue
                    items.pop()
                yield call, items
        elif (
            fn.type == "field_expression"
            and _text(fn.child_by_field_name("field")) == "args"
        ):
            for item in args.named_children:
                if item.type != "struct_expression":
                    continue
                name = _text(item.child_by_field_name("name"))
                qualifier, _, ty = name.rpartition("::")
                if qualifier in qualifiers and _role(ty) == instruction:
                    yield (
                        call,
                        _children(item.child_by_field_name("body"))
                        if len(_children(args)) == 1
                        else None,
                    )


def _value(node, depth=0):
    if not node or depth > 5:
        return None
    if node.type == "identifier":
        return _role(_text(node))
    if node.type in ("member_expression", "field_expression"):
        key = node.child_by_field_name(
            "property" if node.type == "member_expression" else "field"
        )
        return _role(_text(key))
    if node.type == "parenthesized_expression" and len(_children(node)) == 1:
        return _value(_children(node)[0], depth + 1)
    if (
        node.type == "new_expression"
        and _text(node.child_by_field_name("constructor")) in ("BN", "anchor.BN")
    ) or (
        node.type == "call_expression"
        and _text(node.child_by_field_name("function")) == "BigInt"
    ):
        args = node.child_by_field_name("arguments")
        if args and len(_children(args)) == 1:
            return _value(_children(args)[0], depth + 1)
    return None


def _values(args, language, roles):
    if args is None:
        return None, None
    if language == "typescript":
        if any(a.type == "spread_element" for a in args):
            return None, None
        return tuple(_value(a) for a in args), "argument_arity" if len(args) != len(
            roles
        ) else None
    fields = {}
    for f in args:
        if f.type == "field_initializer":
            key = _role(_text(f.child_by_field_name("field")))
            value = _value(f.child_by_field_name("value"))
        elif f.type == "shorthand_field_initializer":
            key = value = _role(_text(f))
        else:
            return None, None
        if not key or key in fields:
            return None, None
        fields[key] = value
    if fields.keys() != set(roles):
        return tuple(fields), "argument_fields"
    return tuple(fields[k] for k in roles), None


def compare_anchor_arguments(
    idl,
    instruction: str,
    consumer: ConsumerSource,
    *,
    producer_rev: str,
    language: str,
    receiver: str,
):
    """Compatibility API for callers requiring a unique site."""
    results = compare_anchor_calls(
        idl,
        instruction,
        consumer,
        producer_rev=producer_rev,
        language=language,
        receiver=receiver,
    )
    if len(results) != 1:
        return ArgumentCheck("unknown", "need one explicit client call")
    return results[0]


def compare_anchor_calls(
    idl,
    instruction: str,
    consumer: ConsumerSource,
    *,
    producer_rev: str,
    language: str,
    receiver: str,
) -> tuple[ArgumentCheck, ...]:
    """Return sites in byte order. A file-level abstention has no start byte.

    An empty sequence means no call on the supplied receiver. Never infer runtime values.
    """

    def unknown(why):
        return (ArgumentCheck("unknown", why),)

    if not (
        _pinned(producer_rev)
        and _pinned(consumer.consumer_rev)
        and _pinned(consumer.producer_rev)
        and producer_rev.lower() == consumer.producer_rev.lower()
    ):
        return unknown("unbound revision pair")
    if (
        language not in ("typescript", "rust")
        or not isinstance(receiver, str)
        or not all(
            _role(part)
            for part in receiver.split("." if language == "typescript" else "::")
        )
        or not _role(instruction)
    ):
        return unknown("unsupported language or binding")
    try:
        from tree_sitter import Language, Parser

        if language == "typescript":
            from tree_sitter_typescript import language_typescript as grammar
        else:
            from tree_sitter_rust import language as grammar
        parser = Parser(Language(grammar()))
    except (ImportError, ValueError, TypeError, AttributeError):
        return unknown("optional grammar unavailable")
    if len(consumer.source) > 1_000_000:
        return unknown("source limit")
    source = consumer.source.encode()
    root = parser.parse(source).root_node
    if root.has_error:
        return unknown("syntax error")
    calls = sorted(
        _calls(root, language, receiver, _role(instruction)),
        key=lambda pair: pair[0].start_byte,
    )
    sites = []
    cursor, line = 0, 1
    for call, args in calls:
        line += source.count(b"\n", cursor, call.start_byte)
        cursor = call.start_byte
        sites.append((cursor, line, args))

    def unresolved_sites(why):
        return tuple(
            ArgumentCheck("unknown", why, line=line, start_byte=offset)
            for offset, line, _ in sites
        )

    items = idl.get("instructions") if isinstance(idl, dict) else None
    if not isinstance(items, list):
        return unresolved_sites("missing IDL")
    matches = [
        i
        for i in items
        if isinstance(i, dict) and _role(i.get("name")) == _role(instruction)
    ]
    if len(matches) != 1 or not isinstance(matches[0].get("args"), list):
        return unresolved_sites("ambiguous instruction")
    slots = matches[0]["args"]
    if not all(
        isinstance(a, dict) and a.get("type") and _role(a.get("name")) for a in slots
    ):
        return unresolved_sites("missing argument contract")
    expected = tuple(_role(a["name"]) for a in slots)
    if len(set(expected)) != len(expected):
        return unresolved_sites("ambiguous roles")
    return tuple(
        _compare_site(
            args,
            language,
            expected,
            instruction,
            producer_rev,
            consumer.consumer_rev,
            line,
            offset,
        )
        for offset, line, args in sites
    )


def _compare_site(
    args, language, expected, instruction, producer_rev, consumer_rev, line, offset
):
    observed, kind = _values(args, language, expected)
    if observed is None:
        return ArgumentCheck(
            "unknown",
            "unresolved argument shape",
            expected,
            (),
            line,
            start_byte=offset,
        )
    if not kind:
        if expected == observed:
            return ArgumentCheck(
                "matches",
                "source roles agree",
                expected,
                observed,
                line,
                start_byte=offset,
            )
        # Two distinct, unambiguous displaced roles suffice even if other slots
        # are opaque. Repeated labels cannot establish an independent displacement.
        counts = Counter(observed)
        known = set(expected)
        displaced = {
            value
            for role, value in zip(expected, observed)
            if value in known and value != role and counts[value] == 1
        }
        if len(displaced) < 2:
            return ArgumentCheck(
                "unknown",
                "unresolved role mapping",
                expected,
                observed,
                line,
                start_byte=offset,
            )
        kind = "argument_role"
    request = SlotVerificationRequest(
        instruction,
        producer_rev,
        consumer_rev,
        kind,
        expected,
        tuple(x or "?" for x in observed),
    )
    reason = {
        "argument_arity": "positional argument count differs",
        "argument_fields": "named field set differs",
        "argument_role": "displaced source argument roles",
    }[kind]
    return ArgumentCheck("drift", reason, expected, observed, line, request, offset)


# ---------------------------------------------------------------------------
# Track R3: Zero-Boot Anchor IDL Workspace Auditor
# ---------------------------------------------------------------------------

_TS_METHODS_CALL_RE = re.compile(r"\b([A-Za-z_$][A-Za-z0-9_$]*)\.methods\.([A-Za-z_$][A-Za-z0-9_$]*)\s*\(")
_RS_IX_STRUCT_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)::instruction::([A-Za-z_][A-Za-z0-9_]*)\b")


def _snake_to_camel(name: str) -> str:
    parts = [p for p in name.split("_") if p]
    if not parts:
        return name
    return parts[0].lower() + "".join(p[:1].upper() + p[1:] for p in parts[1:])


def _snake_to_pascal(name: str) -> str:
    return "".join(p[:1].upper() + p[1:] for p in name.split("_") if p)


def audit_anchor_idl_workspace(
    idl_document: dict,
    client_files: dict[str, str],
    *,
    producer_rev: str | None = None,
) -> dict:
    """Audit TS/JS/Rust client files against a committed Anchor `idl.json` (zero app boot)."""
    import hashlib
    import json
    from .model import Finding

    if not isinstance(idl_document, dict) or not isinstance(idl_document.get("instructions"), list):
        return {
            "producer_rev": producer_rev or "",
            "instructions_checked": 0,
            "sites_checked": 0,
            "matches": 0,
            "drift": 0,
            "unknown": 0,
            "findings": [],
            "checks": [],
        }

    rev = producer_rev or hashlib.sha256(
        json.dumps(idl_document, sort_keys=True).encode("utf-8")
    ).hexdigest()

    instructions = [
        ix for ix in idl_document["instructions"]
        if isinstance(ix, dict) and isinstance(ix.get("name"), str) and isinstance(ix.get("args"), list) and len(ix["args"]) >= 2
    ]
    ts_by_camel = {_snake_to_camel(ix["name"]): ix["name"] for ix in instructions}
    rs_by_pascal = {_snake_to_pascal(ix["name"]): ix["name"] for ix in instructions}

    matches = 0
    drift = 0
    unknown = 0
    findings: list[Finding] = []
    checks: list[dict] = []

    for path, src in sorted(client_files.items()):
        low = path.lower()
        if low.endswith((".ts", ".tsx", ".js", ".mjs", ".cjs")):
            lang = "typescript"
            pairs = sorted({
                (m.group(1), ts_by_camel[m.group(2)])
                for m in _TS_METHODS_CALL_RE.finditer(src)
                if m.group(2) in ts_by_camel
            })
        elif low.endswith(".rs"):
            lang = "rust"
            pairs = sorted({
                (m.group(1), rs_by_pascal[m.group(2)])
                for m in _RS_IX_STRUCT_RE.finditer(src)
                if m.group(2) in rs_by_pascal
            })
        else:
            continue

        if not pairs:
            continue
        consumer = ConsumerSource(rev, hashlib.sha256(src.encode("utf-8")).hexdigest(), src)
        for receiver, ix_name in pairs:
            rows = compare_anchor_calls(
                idl_document,
                ix_name,
                consumer,
                producer_rev=rev,
                language=lang,
                receiver=receiver,
            )
            for row in rows:
                checks.append(
                    {
                        "path": path,
                        "language": lang,
                        "receiver": receiver,
                        "instruction": ix_name,
                        "line": row.line,
                        "status": row.status,
                        "reason": row.reason,
                        "expected": list(row.expected),
                        "observed": list(row.observed),
                    }
                )
                if row.status == "matches":
                    matches += 1
                elif row.status == "drift":
                    drift += 1
                    findings.append(
                        Finding(
                            detector="anchor_idl_argument_drift",
                            symbol=f"{receiver}.{ix_name}",
                            path=path,
                            start_line=row.line,
                            end_line=row.line,
                            confidence="high",
                            evidence=(
                                f"{row.reason}: expected ({', '.join(row.expected)}), "
                                f"observed ({', '.join(row.observed)})",
                            ),
                            resolution_source="anchor_idl_static",
                        )
                    )
                else:
                    unknown += 1

    return {
        "producer_rev": rev,
        "instructions_checked": len(instructions),
        "sites_checked": len(checks),
        "matches": matches,
        "drift": drift,
        "unknown": unknown,
        "findings": findings,
        "checks": checks,
    }
