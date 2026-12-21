"""Pure-stdlib Foundry trace reader and execution-receipt adapter for `qualification.py`."""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any, Mapping, Sequence

from .model import Finding
from .qualification import (
    AdmittedRunnerAttestation,
    EvidenceState,
    ExecutionEvidence,
    Qualification,
    ReceiptAttachment,
    qualify,
)

_OBSERVED_CALL_KINDS = frozenset({"STATICCALL", "CALL", "DELEGATECALL", "CALLCODE"})


def _sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_forge_artifacts(out_dir: Path, contracts: Sequence[str]) -> dict[str, dict[str, Any]]:
    """Load creation-bytecode hashes and 4-byte method selectors from Forge artifacts."""
    bindings: dict[str, dict[str, Any]] = {}
    for name in contracts:
        artifact = json.loads((out_dir / f"{name}.json").read_bytes())
        code = bytes.fromhex(artifact["bytecode"]["object"].removeprefix("0x"))
        if not code:
            raise ValueError(f"missing creation bytecode for {name}")
        bindings[name.split("/")[-1]] = {
            "creation_sha256": _sha256_hex(code),
            "creation_bytes": len(code),
            "methods": dict(artifact["methodIdentifiers"]),
        }
    return bindings


def discover_forge_artifacts(out_dir: Path) -> dict[str, dict[str, Any]]:
    """Discover deployable Forge artifacts under `out_dir` deterministically, skipping build-info/abstracts."""
    if not out_dir.is_dir():
        raise ValueError(f"Forge output directory does not exist: {out_dir}")
    bindings: dict[str, dict[str, Any]] = {}
    for artifact_path in sorted(out_dir.rglob("*.json"), key=lambda p: p.relative_to(out_dir).as_posix()):
        rel_parts = artifact_path.relative_to(out_dir).parts
        if "build-info" in rel_parts:
            continue
        try:
            artifact = json.loads(artifact_path.read_bytes())
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            continue
        if not isinstance(artifact, Mapping):
            continue
        bytecode = artifact.get("bytecode")
        method_ids = artifact.get("methodIdentifiers")
        if not isinstance(bytecode, Mapping) or not isinstance(method_ids, Mapping):
            continue
        raw_obj = bytecode.get("object")
        if not isinstance(raw_obj, str):
            continue
        cleaned = raw_obj.strip().removeprefix("0x").removeprefix("0X")
        if not cleaned or len(cleaned) % 2 != 0 or "__$" in cleaned:
            continue
        try:
            code = bytes.fromhex(cleaned)
        except ValueError:
            continue
        if not code:
            continue
        stem = artifact_path.stem
        if stem in bindings:
            continue
        bindings[stem] = {
            "creation_sha256": _sha256_hex(code),
            "creation_bytes": len(code),
            "methods": {str(sig): str(sel).lower().removeprefix("0x") for sig, sel in method_ids.items()},
        }
    if not bindings:
        raise ValueError(f"no deployable Forge artifacts found under {out_dir}")
    return bindings


_CREATE_KINDS = frozenset({"CREATE", "CREATE2"})


def _bind_creation(
    trace: Mapping[str, Any],
    addresses: dict[str, str],
    bindings: Mapping[str, Mapping[str, Any]],
) -> None:
    if trace["kind"] not in _CREATE_KINDS or not trace["success"]:
        return
    address = trace["address"].lower()
    if address in addresses:
        raise ValueError(f"ambiguous deployment at {address}")
    data = bytes.fromhex(trace["data"].removeprefix("0x"))
    matches = [
        name
        for name, bind in bindings.items()
        if 0 < bind["creation_bytes"] <= len(data)
        and _sha256_hex(data[: bind["creation_bytes"]]) == bind["creation_sha256"]
    ]
    if len(matches) == 1:
        addresses[address] = matches[0]


def extract_deployments(batches: Sequence[Any], bindings: Mapping[str, Mapping[str, Any]]) -> dict[str, str]:
    """Return the initial map. Execution deployments become visible only on frame exit."""
    addresses: dict[str, str] = {}
    for phase, arena in batches:
        if phase not in ("Deployment", "Setup"):
            continue
        nodes = arena["arena"]
        by_id = {n["idx"]: n for n in nodes if "idx" in n}
        for node in nodes:
            if node["trace"]["kind"] not in _CREATE_KINDS:
                continue
            parent = node.get("parent")
            seen = set()
            while parent is not None:
                if parent in seen or parent not in by_id:
                    raise ValueError("invalid deployment ancestry")
                seen.add(parent)
                if not by_id[parent]["trace"]["success"]:
                    break
                parent = by_id[parent].get("parent")
            else:
                _bind_creation(node["trace"], addresses, bindings)
    return addresses


def bound_method(
    trace: Mapping[str, Any],
    addresses: Mapping[str, str],
    bindings: Mapping[str, Mapping[str, Any]],
) -> str | None:
    """Resolve a trace frame's target address + 4-byte selector to `Contract.signature`, or None."""
    if trace.get("kind") in _CREATE_KINDS:
        return None
    contract = addresses.get(trace["address"].lower())
    if not contract:
        return None
    selector = trace["data"].removeprefix("0x")[:8]
    names = [name for name, sel in bindings[contract]["methods"].items() if sel == selector]
    if len(names) == 1:
        return f"{contract}.{names[0]}"
    return None


def read_forge_test(
    result: Mapping[str, Any],
    bindings: Mapping[str, Mapping[str, Any]],
    *,
    allowed_call_kinds: frozenset[str] = frozenset({"STATICCALL"}),
    predeployed_addresses: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Extract normalized runtime call edges and unresolved frames from a passing Forge test trace."""
    if result.get("status") != "Success":
        raise ValueError("fixture test did not succeed")
    batches = result["traces"]
    addresses = extract_deployments(batches, bindings)
    if predeployed_addresses:
        for addr, contract_name in predeployed_addresses.items():
            short_name = str(contract_name).split("/")[-1].split(":")[-1]
            if short_name in bindings:
                addresses[str(addr).lower()] = short_name
    executions = [arena["arena"] for phase, arena in batches if phase == "Execution"]
    if len(executions) != 1 or not executions[0]:
        raise ValueError("missing or ambiguous execution arena")
    nodes = executions[0]
    by_id = {n["idx"]: n for n in nodes}
    if len(by_id) != len(nodes):
        raise ValueError("duplicate frame ID")
    roots = [n for n in nodes if n["parent"] is None]
    if len(roots) != 1:
        raise ValueError("expected a single execution root")

    edges: list[dict[str, Any]] = []
    unresolved: list[dict[str, Any]] = []
    visited: set[int] = set()

    def visit(frame: Mapping[str, Any]) -> None:
        if frame["idx"] in visited:
            raise ValueError("cycle or repeated frame")
        visited.add(frame["idx"])
        parent = frame["trace"]
        # A failed factory can contain successful creations. Scope them to its subtree.
        checkpoint = len(addresses)
        src = bound_method(parent, addresses, bindings)
        for child_id in frame["children"]:
            child = by_id.get(child_id)
            if child is None or child["parent"] != frame["idx"]:
                raise ValueError("invalid child link")
            t = child["trace"]
            if t["depth"] != parent["depth"] + 1:
                raise ValueError("invalid frame depth")
            dst = bound_method(t, addresses, bindings)
            if not t["success"]:
                reason = "reverted"
            elif t["kind"] not in allowed_call_kinds or t["kind"] in _CREATE_KINDS:
                reason = "disallowed_kind"
            elif t["address"].lower() not in addresses:
                reason = "unmapped_target"
            elif not dst:
                reason = "unknown_selector"
            elif t["caller"].lower() != parent["address"].lower():
                reason = "caller_substituted"
            elif not src:
                reason = "unknown_selector" if parent["address"].lower() in addresses else "unmapped_target"
            else:
                reason = None
            if reason is None:
                edges.append(
                    {
                        "caller": src,
                        "callee": dst,
                        "call_kind": t["kind"],
                        "parent": frame["idx"],
                        "child": child_id,
                        "edge_label": "observed_runtime",
                    }
                )
            else:
                unresolved.append(
                    {
                        "parent": frame["idx"],
                        "child": child_id,
                        "kind": t["kind"],
                        "caller": src,
                        "callee": dst,
                        "reason": reason,
                        "target_contract": addresses.get(t["address"].lower()),
                        "selector": t["data"][:10],
                        "success": t["success"],
                    }
                )
            visit(child)
        if parent["success"]:
            _bind_creation(parent, addresses, bindings)
        else:
            while len(addresses) > checkpoint:
                addresses.popitem()

    visit(roots[0])
    if len(visited) != len(nodes):
        raise ValueError("unreachable frame")
    return {
        "edges": edges,
        "unresolved": unresolved,
        "execution_frames": len(nodes),
        "excluded_phase_frames": {
            phase: len(arena["arena"]) for phase, arena in batches if phase != "Execution"
        },
    }


def summarize_forge_trace(
    raw_trace_bytes: bytes,
    bindings: Mapping[str, Mapping[str, Any]],
    *,
    suite: str | None = None,
    allowed_call_kinds: frozenset[str] = _OBSERVED_CALL_KINDS,
    predeployed_addresses: Mapping[str, str] | None = None,
) -> dict[str, dict[str, dict[str, Any]]]:
    """Parse raw `forge test -vvvv --json` bytes into normalized per-suite, per-test receipts."""
    suites = json.loads(raw_trace_bytes)
    if suite is not None:
        if suite not in suites:
            raise ValueError(f"missing Forge suite: {suite}")
        selected = {suite: suites[suite]}
    else:
        selected = {k: v for k, v in suites.items() if isinstance(v, Mapping) and "test_results" in v}
    if not selected:
        raise ValueError("no Forge test suites present in trace")
    return {
        suite_name: {
            test_name: read_forge_test(
                test_data,
                bindings,
                allowed_call_kinds=allowed_call_kinds,
                predeployed_addresses=predeployed_addresses,
            )
            for test_name, test_data in sorted(suite_data["test_results"].items())
        }
        for suite_name, suite_data in sorted(selected.items())
    }


def build_qualification_receipt(
    raw_trace_bytes: bytes,
    bindings: Mapping[str, Mapping[str, Any]],
    *,
    source_pin: str,
    suite: str | None = None,
    allowed_call_kinds: frozenset[str] = _OBSERVED_CALL_KINDS,
    predeployed_addresses: Mapping[str, str] | None = None,
) -> tuple[dict[str, dict[str, dict[str, Any]]], ReceiptAttachment]:
    """Validate a raw Forge trace and wrap it as a hash-pinned `ReceiptAttachment` for `qualify()`."""
    summary = summarize_forge_trace(
        raw_trace_bytes,
        bindings,
        suite=suite,
        allowed_call_kinds=allowed_call_kinds,
        predeployed_addresses=predeployed_addresses,
    )
    receipt = ReceiptAttachment(
        source_pin=source_pin,
        expected_sha256=_sha256_hex(raw_trace_bytes),
        artifact=raw_trace_bytes,
    )
    return summary, receipt


def _callee_contract_and_method(callee: str | None) -> tuple[str, str] | None:
    if not callee:
        return None
    base = callee.split("(", 1)[0].strip()
    if "." not in base:
        return None
    contract, method = base.rsplit(".", 1)
    if not contract or not method:
        return None
    return contract, method


def _match_symbol(callee: str | None, finding_symbol: str) -> str | None:
    """Return the matched contract name if `callee` matches `finding_symbol`, else None."""
    parsed = _callee_contract_and_method(callee)
    if parsed is None:
        return None
    contract, method = parsed
    sym = finding_symbol.split("(", 1)[0].strip()
    if not sym:
        return None
    if "." in sym:
        want_contract, want_method = sym.rsplit(".", 1)
        return contract if (contract == want_contract and method == want_method) else None
    return contract if method == sym else None


def extract_finding_execution_evidence(
    summary: Mapping[str, Mapping[str, Mapping[str, Any]]],
    finding_symbol: str,
    *,
    source_pin: str,
    receipt_digest: str,
) -> tuple[ExecutionEvidence, tuple[str, ...]]:
    """Bind a normalized Forge trace summary to a Finding's target symbol without guessing."""
    matched_edges: list[tuple[str, str, str]] = []
    attributed_targets: list[tuple[str, str]] = []
    reverted_targets: list[str] = []
    matched_contracts: set[str] = set()
    unresolved_counts: Counter[str] = Counter()

    for tests in summary.values():
        for test_report in tests.values():
            for edge in test_report.get("edges", ()):
                callee = edge.get("callee")
                contract = _match_symbol(callee, finding_symbol)
                if contract is not None:
                    matched_contracts.add(contract)
                    matched_edges.append((str(edge["caller"]), str(callee), str(edge["call_kind"])))
            for item in test_report.get("unresolved", ()):
                reason = str(item.get("reason", "unknown"))
                unresolved_counts[reason] += 1
                callee = item.get("callee")
                contract = _match_symbol(callee, finding_symbol)
                if contract is None:
                    continue
                if reason == "caller_substituted" and item.get("success") is True:
                    matched_contracts.add(contract)
                    attributed_targets.append((str(callee), reason))
                elif reason == "reverted":
                    reverted_targets.append(str(callee))

    holds: list[str] = []
    bare_symbol = "." not in finding_symbol.split("(", 1)[0].strip()
    ambiguous = bare_symbol and len(matched_contracts) > 1
    if ambiguous:
        holds.append("foundry_target_ambiguous")
        caller_edge_observed = False
        target_observed = False
    else:
        caller_edge_observed = bool(matched_edges)
        target_observed = bool(matched_edges or attributed_targets)
        if not target_observed:
            if reverted_targets:
                holds.append("foundry_target_only_reverted")
            else:
                holds.append("foundry_target_not_observed")

    evidence = ExecutionEvidence(
        source_pin=source_pin,
        receipt_digest=receipt_digest,
        target_symbol=finding_symbol,
        matched_edges=tuple(matched_edges),
        attributed_targets=tuple(attributed_targets),
        reverted_targets=tuple(reverted_targets),
        target_observed=target_observed,
        caller_edge_observed=caller_edge_observed,
        unresolved_reason_counts=tuple(sorted(unresolved_counts.items())),
    )
    return evidence, tuple(holds)


def qualify_with_foundry_trace(
    finding: Finding,
    review: Mapping[str, str],
    raw_trace_bytes: bytes,
    bindings: Mapping[str, Mapping[str, Any]],
    *,
    source_pin: str,
    suite: str | None = None,
    allowed_call_kinds: frozenset[str] = _OBSERVED_CALL_KINDS,
    admitted_runner: AdmittedRunnerAttestation | None = None,
    require_strict_edge: bool = False,
    predeployed_addresses: Mapping[str, str] | None = None,
) -> Qualification:
    """Attach verified Foundry trace attribution to `qualify()` with strict runner-gated promotion.

    Without an independently matching `AdmittedRunnerAttestation`, this function
    retains `EvidenceState.HYPOTHESIS` while surfacing structured `ExecutionEvidence`
    (strict `edges`, `caller_substituted` target attribution, and reverted-only holds).
    """
    summary, receipt = build_qualification_receipt(
        raw_trace_bytes,
        bindings,
        source_pin=source_pin,
        suite=suite,
        allowed_call_kinds=allowed_call_kinds,
        predeployed_addresses=predeployed_addresses,
    )
    base = qualify(finding, review, receipt=receipt)
    evidence, trace_holds = extract_finding_execution_evidence(
        summary,
        finding.symbol,
        source_pin=source_pin,
        receipt_digest=receipt.expected_sha256,
    )
    holds = list(base.holds)
    for hold in trace_holds:
        if hold not in holds:
            holds.append(hold)
    if require_strict_edge and not evidence.caller_edge_observed and "foundry_caller_edge_unobserved" not in holds:
        holds.append("foundry_caller_edge_unobserved")

    state = EvidenceState.HYPOTHESIS
    authority = base.authority
    if admitted_runner is not None:
        runner_id = admitted_runner.runner_id.strip() if isinstance(admitted_runner.runner_id, str) else ""
        attestation_ok = (
            bool(runner_id)
            and admitted_runner.reproduced is True
            and admitted_runner.source_pin == source_pin
            and admitted_runner.trace_sha256 == receipt.expected_sha256
        )
        if not attestation_ok:
            holds.append("admitted_runner_attestation_invalid")
        elif not holds:
            state = EvidenceState.VERIFIED_EXECUTION
            authority = f"admitted_runner:{runner_id}"

    return Qualification(
        state=state,
        ready_for_execution=not holds,
        holds=tuple(holds),
        authority=authority,
        receipt_digest=base.receipt_digest,
        execution_evidence=evidence,
    )
