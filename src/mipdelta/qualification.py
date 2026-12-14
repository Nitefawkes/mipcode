"""Offline two-stage triage; no execution or submission authority."""
from dataclasses import dataclass
from enum import Enum
from hashlib import sha256
from typing import Mapping
from .model import Finding


class EvidenceState(str, Enum):
    HYPOTHESIS = 'hypothesis'
    VERIFIED_EXECUTION = 'verified_execution'
    FALSE_POSITIVE = 'false_positive'
    BENIGN_OR_OUT_OF_SCOPE = 'benign_or_out_of_scope'


@dataclass(frozen=True)
class AdmittedRunnerAttestation:
    """Independent execution attestation from an admitted offline runner or reviewer."""

    runner_id: str
    source_pin: str
    trace_sha256: str
    reproduced: bool = True


@dataclass(frozen=True)
class ExecutionEvidence:
    """Normalized execution-trace evidence bound to a static finding target."""

    source_pin: str
    receipt_digest: str
    target_symbol: str
    matched_edges: tuple[tuple[str, str, str], ...]
    attributed_targets: tuple[tuple[str, str], ...]
    reverted_targets: tuple[str, ...]
    target_observed: bool
    caller_edge_observed: bool
    unresolved_reason_counts: tuple[tuple[str, int], ...]


@dataclass(frozen=True)
class Qualification:
    state: EvidenceState
    ready_for_execution: bool
    holds: tuple[str, ...]
    authority: str = 'advisory_only'
    receipt_digest: str | None = None
    execution_evidence: ExecutionEvidence | None = None


@dataclass(frozen=True)
class ReceiptAttachment:
    """An independently supplied test artifact and its declared source pin."""

    source_pin: str
    expected_sha256: str
    artifact: bytes


def qualify(
    finding: Finding, review: Mapping[str, str], *, receipt: ReceiptAttachment | None = None
) -> Qualification:
    """Screen a structural signal and a supplied private review.

    A complete review permits consideration for execution, never promotion
    to verified execution. The latter requires an independently admitted
    runner/reviewer; a caller's strings and hashes cannot prove it happened.
    Missing relevance is unknown, not proof of a false positive. Classification
    and external outcomes must retain their separate review provenance.
    """
    holds = []
    if not set(finding.value_surfaces) & {'value', 'authority', 'accounting_boundary'}:
        holds.append('value_or_authority_unestablished')
    for key in ('actor', 'permissions', 'sequence', 'impact', 'counterargument',
                'policy_pin', 'source_pin'):
        if not isinstance(review.get(key), str) or not review[key].strip():
            holds.append('missing_' + key)
    resolution = review.get('counterargument_resolution', '')
    if not isinstance(resolution, str) or resolution.strip().lower() in {'', 'unknown', 'unresolved'}:
        holds.append('counterargument_unresolved')
    digest = None
    if receipt is not None:
        actual = sha256(receipt.artifact).hexdigest()
        if not receipt.artifact or actual != receipt.expected_sha256:
            holds.append('receipt_integrity_failed')
        elif not receipt.source_pin or receipt.source_pin != review.get('source_pin'):
            holds.append('receipt_source_pin_mismatch')
        else:
            digest = actual
    return Qualification(EvidenceState.HYPOTHESIS, not holds, tuple(holds), receipt_digest=digest)
