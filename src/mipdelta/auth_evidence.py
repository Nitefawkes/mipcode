"""Source evidence for one explicitly named authorization obligation."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field


@dataclass
class AuthorizationEvidence:
    path: str
    symbol: str
    role: str
    classification: str = "not_proven"
    signer_evidence: list[dict] = field(default_factory=list)
    relation_evidence: list[dict] = field(default_factory=list)
    call_path: list[dict] = field(default_factory=list)
    call_sites: list[dict] = field(default_factory=list)
    alternative_evidence: list[dict] = field(default_factory=list)
    reason: str = ""
    account: str | None = None

    def unresolved(self, reason):
        self.classification = "unresolved_helper_path"
        self.reason = reason
        return self

    def as_dict(self):
        return {**asdict(self), "can_suppress": self.classification == "authorized"}


def syntax(language, source):
    # Loaded only when the caller requests named evidence.
    try:
        from tree_sitter import Language, Parser

        if language == "anchor":
            from tree_sitter_rust import language as grammar
        else:
            from tree_sitter_solidity import language as grammar
    except ImportError as exc:
        raise ValueError("Named authorization checks require coherion-mipcode[auth-evidence]") from exc
    return Parser(Language(grammar())).parse(source.encode("utf-8")).root_node


def node_text(node):
    return node.text.decode("utf-8") if node is not None else ""


def compact(node):
    return re.sub(r"\s+", "", node_text(node))


def named(node, kind):
    return [n for n in node.named_children if n.type == kind]


def name(node):
    return node_text(node.child_by_field_name("name"))


def line_of(source: str | bytes, node) -> int:
    """Compute 1-based line number from byte offset to avoid tree-sitter .point crashes."""
    raw = source.encode("utf-8") if isinstance(source, str) else source
    return raw[: node.start_byte].count(b"\n") + 1


def site(node, symbol, detail, source: str | bytes):
    return {"line": line_of(source, node), "symbol": symbol, "detail": detail}


def body_statements(node):
    body = node.child_by_field_name("body")
    if body is None:
        return []
    return [n for n in body.named_children if "comment" not in n.type]


def identifiers(*values):
    if not all(isinstance(v, str) and re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", v) for v in values):
        raise ValueError("Named authorization obligations require identifier names")
