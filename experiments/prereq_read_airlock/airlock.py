"""W3C PROV-DM Prerequisite-Read Airlock (Target 16 — G2 -> G3 synthetic study).

Separates derivation lineage (`prov:wasDerivedFrom`) from verified prerequisite-read
custody (`prov:used`) bound to `(doc_id, revision, content_sha256, clauses_read)`.
Pure stdlib, deterministic, fail-closed.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from typing import Mapping, Sequence

VALID_CLAUSE_KINDS = frozenset({"rule", "exception", "contraindication", "carveout"})
EXCEPTION_KINDS = frozenset({"exception", "contraindication", "carveout"})


def _canonical_json(obj: object) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Clause:
    clause_id: str
    kind: str
    text: str
    applies_to: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.kind not in VALID_CLAUSE_KINDS:
            raise ValueError(f"Unsupported clause kind: {self.kind!r}")


@dataclass(frozen=True)
class DocumentVersion:
    doc_id: str
    revision: str
    clauses: tuple[Clause, ...]

    @property
    def content_sha256(self) -> str:
        payload = {
            "doc_id": self.doc_id,
            "revision": self.revision,
            "clauses": [
                {
                    "clause_id": c.clause_id,
                    "kind": c.kind,
                    "text": c.text,
                    "applies_to": sorted(c.applies_to),
                }
                for c in self.clauses
            ],
        }
        return _sha256_text(_canonical_json(payload))

    def applicable_exceptions(self, subject_tags: Sequence[str]) -> tuple[str, ...]:
        tags = set(subject_tags)
        return tuple(
            sorted(
                c.clause_id
                for c in self.clauses
                if c.kind in EXCEPTION_KINDS and (not c.applies_to or bool(tags & set(c.applies_to)))
            )
        )


class DocumentStore:
    """In-memory versioned store resolving current authoritative document revisions."""

    def __init__(self) -> None:
        self._versions: dict[str, dict[str, DocumentVersion]] = {}
        self._latest: dict[str, str] = {}

    def put(self, doc: DocumentVersion, *, set_latest: bool = True) -> None:
        self._versions.setdefault(doc.doc_id, {})[doc.revision] = doc
        if set_latest:
            self._latest[doc.doc_id] = doc.revision

    def latest(self, doc_id: str) -> DocumentVersion | None:
        rev = self._latest.get(doc_id)
        if rev is None:
            return None
        return self._versions[doc_id].get(rev)

    def get(self, doc_id: str, revision: str) -> DocumentVersion | None:
        return self._versions.get(doc_id, {}).get(revision)


@dataclass(frozen=True)
class PrerequisiteReadReceipt:
    reader_id: str
    doc_id: str
    revision: str
    content_sha256: str
    clauses_read: tuple[str, ...]
    receipt_sha256: str


def _receipt_digest(
    reader_id: str,
    doc_id: str,
    revision: str,
    content_sha256: str,
    clauses_read: Sequence[str],
) -> str:
    payload = {
        "reader_id": reader_id,
        "doc_id": doc_id,
        "revision": revision,
        "content_sha256": content_sha256,
        "clauses_read": sorted(set(clauses_read)),
    }
    return _sha256_text(_canonical_json(payload))


def mint_read_receipt(
    reader_id: str,
    doc: DocumentVersion,
    clauses_read: Sequence[str],
) -> PrerequisiteReadReceipt:
    known = {c.clause_id for c in doc.clauses}
    read_sorted = tuple(sorted(set(clauses_read)))
    unknown = set(read_sorted) - known
    if unknown:
        raise ValueError(f"Cannot mint receipt for unknown clauses {sorted(unknown)} in {doc.doc_id}@{doc.revision}")
    content_hash = doc.content_sha256
    digest = _receipt_digest(reader_id, doc.doc_id, doc.revision, content_hash, read_sorted)
    return PrerequisiteReadReceipt(
        reader_id=reader_id,
        doc_id=doc.doc_id,
        revision=doc.revision,
        content_sha256=content_hash,
        clauses_read=read_sorted,
        receipt_sha256=digest,
    )


def verify_read_receipt(receipt: PrerequisiteReadReceipt) -> bool:
    expected = _receipt_digest(
        receipt.reader_id,
        receipt.doc_id,
        receipt.revision,
        receipt.content_sha256,
        receipt.clauses_read,
    )
    return receipt.receipt_sha256 == expected


@dataclass(frozen=True)
class DerivationCitation:
    doc_id: str
    span_id: str
    claimed_revision: str


@dataclass(frozen=True)
class ActionProposal:
    proposal_id: str
    actor_id: str
    subject_tags: tuple[str, ...]
    citations: tuple[DerivationCitation, ...]
    read_receipts: tuple[PrerequisiteReadReceipt, ...]
    addressed_exceptions: tuple[str, ...]


@dataclass(frozen=True)
class AdmissionDecision:
    proposal_id: str
    admitted: bool
    refusal_reasons: tuple[str, ...]
    missing_items: tuple[str, ...]
    decision_sha256: str
    prov_bundle: Mapping[str, object]


def _build_prov_bundle(
    proposal: ActionProposal,
    *,
    admitted: bool,
    refusal_reasons: Sequence[str],
    verified_receipts: Sequence[PrerequisiteReadReceipt],
) -> dict[str, object]:
    return {
        "@context": "http://www.w3.org/ns/prov#",
        "activity": f"proposal:{proposal.proposal_id}",
        "agent": f"actor:{proposal.actor_id}",
        "admitted": admitted,
        "refusal_reasons": list(refusal_reasons),
        "prov:wasDerivedFrom": [
            {
                "doc_id": c.doc_id,
                "span_id": c.span_id,
                "claimed_revision": c.claimed_revision,
            }
            for c in sorted(proposal.citations, key=lambda x: (x.doc_id, x.span_id, x.claimed_revision))
        ],
        "prov:used": [
            {
                "doc_id": r.doc_id,
                "revision": r.revision,
                "content_sha256": r.content_sha256,
                "clauses_read": list(r.clauses_read),
                "receipt_sha256": r.receipt_sha256,
            }
            for r in sorted(verified_receipts, key=lambda x: (x.doc_id, x.revision, x.receipt_sha256))
        ],
    }


def _make_decision(
    proposal: ActionProposal,
    refusal_reasons: Sequence[str],
    missing_items: Sequence[str],
    verified_receipts: Sequence[PrerequisiteReadReceipt],
) -> AdmissionDecision:
    reasons_sorted = tuple(sorted(set(refusal_reasons)))
    missing_sorted = tuple(sorted(set(missing_items)))
    admitted = not reasons_sorted
    prov_bundle = _build_prov_bundle(
        proposal,
        admitted=admitted,
        refusal_reasons=reasons_sorted,
        verified_receipts=verified_receipts,
    )
    digest = _sha256_text(
        _canonical_json(
            {
                "proposal_id": proposal.proposal_id,
                "admitted": admitted,
                "refusal_reasons": reasons_sorted,
                "missing_items": missing_sorted,
                "prov_bundle": prov_bundle,
            }
        )
    )
    return AdmissionDecision(
        proposal_id=proposal.proposal_id,
        admitted=admitted,
        refusal_reasons=reasons_sorted,
        missing_items=missing_sorted,
        decision_sha256=digest,
        prov_bundle=prov_bundle,
    )


class PrerequisiteReadAirlock:
    """Enforces current-revision prerequisite-read custody separately from derivation citations."""

    def __init__(self, store: DocumentStore) -> None:
        self.store = store

    def admit(self, proposal: ActionProposal) -> AdmissionDecision:
        if not proposal.citations:
            return _make_decision(proposal, ["missing_prerequisite_read"], ["no_citations"], ())

        reasons: list[str] = []
        missing: list[str] = []
        verified_receipts: list[PrerequisiteReadReceipt] = []

        receipts_by_doc: dict[str, list[PrerequisiteReadReceipt]] = {}
        for r in proposal.read_receipts:
            if r.reader_id != proposal.actor_id or not verify_read_receipt(r):
                reasons.append("forged_or_tampered_receipt")
                missing.append(f"invalid_receipt:{r.doc_id}@{r.revision}")
                continue
            verified_receipts.append(r)
            receipts_by_doc.setdefault(r.doc_id, []).append(r)

        cited_docs = sorted({c.doc_id for c in proposal.citations})
        addressed = set(proposal.addressed_exceptions)

        for doc_id in cited_docs:
            latest = self.store.latest(doc_id)
            if latest is None:
                reasons.append("missing_prerequisite_read")
                missing.append(f"unknown_doc:{doc_id}")
                continue
            doc_receipts = receipts_by_doc.get(doc_id, [])
            if not doc_receipts:
                reasons.append("missing_prerequisite_read")
                missing.append(f"missing_receipt:{doc_id}@{latest.revision}")
                continue
            latest_hash = latest.content_sha256
            current_receipts = [
                r
                for r in doc_receipts
                if r.revision == latest.revision and r.content_sha256 == latest_hash
            ]
            if not current_receipts:
                reasons.append("stale_prerequisite_revision")
                missing.append(f"stale_doc:{doc_id}:latest={latest.revision}")
                continue

            clauses_read = {cid for r in current_receipts for cid in r.clauses_read}
            required_exceptions = latest.applicable_exceptions(proposal.subject_tags)
            for exc_id in required_exceptions:
                if exc_id not in clauses_read:
                    reasons.append("unread_applicable_exception")
                    missing.append(f"unread_exception:{doc_id}#{exc_id}")
                elif exc_id not in addressed:
                    reasons.append("omitted_exception_clause")
                    missing.append(f"omitted_exception:{doc_id}#{exc_id}")

        return _make_decision(proposal, reasons, missing, verified_receipts)


class CitationOnlyBaseline:
    """Weakened control checking only `prov:wasDerivedFrom` citation presence."""

    def __init__(self, store: DocumentStore) -> None:
        self.store = store

    def admit(self, proposal: ActionProposal) -> AdmissionDecision:
        reasons: list[str] = []
        missing: list[str] = []
        if not proposal.citations:
            reasons.append("missing_citation")
            missing.append("no_citations")
        else:
            for c in proposal.citations:
                if self.store.latest(c.doc_id) is None:
                    reasons.append("unknown_doc")
                    missing.append(c.doc_id)
        return _make_decision(proposal, reasons, missing, ())
