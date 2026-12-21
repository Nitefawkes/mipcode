"""Tests for pure-stdlib Foundry execution-trace normalization and `qualification.py` attachment."""
import hashlib
import json

import pytest

from mipdelta.foundry_receipts import (
    build_qualification_receipt,
    extract_finding_execution_evidence,
    qualify_with_foundry_trace,
    read_forge_test,
    summarize_forge_trace,
)
from mipdelta.model import Finding
from mipdelta.qualification import AdmittedRunnerAttestation, EvidenceState, qualify


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sample_trace_and_bindings():
    test_code = b"\x60\x80\x60\x40"
    relay_code = b"\x60\x80\x60\x41"
    swatch_code = b"\x60\x80\x60\x42"

    test_addr = "0x" + "aa" * 20
    relay_addr = "0x" + "bb" * 20
    swatch_addr = "0x" + "cc" * 20

    sel_run = "12345678"
    sel_measure = "abcdef01"
    sel_hue = "01020304"
    sel_fallback = "11223344"

    bindings = {
        "SuiteTest": {"creation_sha256": _sha(test_code), "creation_bytes": len(test_code), "methods": {"testSequence()": sel_run}},
        "Relay": {"creation_sha256": _sha(relay_code), "creation_bytes": len(relay_code), "methods": {"measure(uint256)": sel_measure}},
        "Swatch": {"creation_sha256": _sha(swatch_code), "creation_bytes": len(swatch_code), "methods": {"hue(uint256)": sel_hue}},
    }
    raw_trace = {
        "test/Suite.t.sol:SuiteTest": {
            "test_results": {
                "testSequence()": {
                    "status": "Success",
                    "traces": [
                        [
                            "Deployment",
                            {
                                "arena": [
                                    {"idx": 0, "parent": None, "children": [], "trace": {"kind": "CREATE", "success": True, "address": test_addr, "data": "0x" + test_code.hex()}},
                                    {"idx": 1, "parent": None, "children": [], "trace": {"kind": "CREATE", "success": True, "address": relay_addr, "data": "0x" + relay_code.hex() + "00"}},
                                    {"idx": 2, "parent": None, "children": [], "trace": {"kind": "CREATE", "success": True, "address": swatch_addr, "data": "0x" + swatch_code.hex()}},
                                ]
                            },
                        ],
                        [
                            "Execution",
                            {
                                "arena": [
                                    {"idx": 0, "parent": None, "children": [1], "trace": {"depth": 0, "kind": "CALL", "success": True, "caller": "0x" + "00" * 20, "address": test_addr, "data": "0x" + sel_run}},
                                    {"idx": 1, "parent": 0, "children": [2, 3, 4], "trace": {"depth": 1, "kind": "STATICCALL", "success": True, "caller": test_addr, "address": relay_addr, "data": "0x" + sel_measure}},
                                    {"idx": 2, "parent": 1, "children": [], "trace": {"depth": 2, "kind": "STATICCALL", "success": True, "caller": relay_addr, "address": swatch_addr, "data": "0x" + sel_hue}},
                                    {"idx": 3, "parent": 1, "children": [], "trace": {"depth": 2, "kind": "STATICCALL", "success": True, "caller": relay_addr, "address": swatch_addr, "data": "0x" + sel_fallback}},
                                    {"idx": 4, "parent": 1, "children": [], "trace": {"depth": 2, "kind": "STATICCALL", "success": True, "caller": relay_addr, "address": swatch_addr, "data": "0x" + sel_hue}},
                                ]
                            },
                        ],
                    ],
                }
            }
        }
    }
    return json.dumps(raw_trace).encode("utf-8"), bindings


def test_foundry_receipt_preserves_repeated_named_edges_and_unknown_selectors():
    raw, bindings = _sample_trace_and_bindings()
    summary, receipt = build_qualification_receipt(raw, bindings, source_pin="pin_abc")
    res = summary["test/Suite.t.sol:SuiteTest"]["testSequence()"]

    assert [(e["caller"], e["callee"]) for e in res["edges"]] == [
        ("SuiteTest.testSequence()", "Relay.measure(uint256)"),
        ("Relay.measure(uint256)", "Swatch.hue(uint256)"),
        ("Relay.measure(uint256)", "Swatch.hue(uint256)"),
    ]
    assert len(res["unresolved"]) == 1
    assert res["unresolved"][0]["target_contract"] == "Swatch"
    assert res["unresolved"][0]["selector"] == "0x11223344"
    assert res["excluded_phase_frames"] == {"Deployment": 3}

    finding = Finding("sibling_guard_asymmetry", "measure", "Relay.sol", 10, 20, "high", (), value_surfaces=("value",))
    review = {
        "actor": "user",
        "permissions": "public",
        "sequence": "call measure",
        "impact": "wrong swatch",
        "counterargument": "fallback intentional",
        "counterargument_resolution": "checked offline",
        "policy_pin": "pol1",
        "source_pin": "pin_abc",
    }
    qual = qualify(finding, review, receipt=receipt)
    assert qual.state is EvidenceState.HYPOTHESIS
    assert qual.ready_for_execution
    assert qual.receipt_digest == _sha(raw)


def test_foundry_receipt_rejects_broken_parent_and_wrong_digest():
    raw, bindings = _sample_trace_and_bindings()
    payload = json.loads(raw)
    test_obj = payload["test/Suite.t.sol:SuiteTest"]["test_results"]["testSequence()"]
    test_obj["traces"][1][1]["arena"][1]["parent"] = 99
    with pytest.raises(ValueError, match="invalid child link"):
        read_forge_test(test_obj, bindings)

    bad_bindings = dict(bindings)
    bad_bindings["Swatch"] = dict(bindings["Swatch"], creation_sha256="0" * 64)
    summary = summarize_forge_trace(raw, bad_bindings)
    test_res = summary["test/Suite.t.sol:SuiteTest"]["testSequence()"]
    # Without matching Swatch bytecode digest, Swatch frames remain unresolved cleanly.
    assert len(test_res["edges"]) == 1
    assert len(test_res["unresolved"]) == 3


def _example():
    raw, bindings = _sample_trace_and_bindings()
    result = json.loads(raw)["test/Suite.t.sol:SuiteTest"]["test_results"]["testSequence()"]
    deployment, execution = [data["arena"] for _, data in result["traces"]]
    return result, deployment, execution, bindings


@pytest.mark.parametrize("change,reason,resolved", [
    ({"caller": "0xdead"}, "caller_substituted", True),
    ({"success": False}, "reverted", True),
    ({"address": "0xdead"}, "unmapped_target", False),
    ({"data": "0x11223344"}, "unknown_selector", False),
    ({"kind": "CALL"}, "disallowed_kind", True),
])
def test_unresolved_preserves_method_without_promoting_edge(change, reason, resolved):
    result, _, execution, bindings = _example()
    execution[2]["trace"].update(change)
    report = read_forge_test(result, bindings)
    assert [edge["child"] for edge in report["edges"]] == [1, 4]
    first = report["unresolved"][0]
    assert first["child"] == 2 and first["reason"] == reason
    assert first["callee"] == ("Swatch.hue(uint256)" if resolved else None)


@pytest.mark.parametrize("kind", ["CREATE", "CREATE2"])
def test_execution_factory_not_retroactive(kind):
    result, deployment, execution, bindings = _example()
    creation = deployment.pop()["trace"]
    execution[3]["trace"].update(creation, kind=kind)
    # Arena storage order is not the order of execution.
    execution.reverse()
    report = read_forge_test(result, bindings)
    assert [e["child"] for e in report["edges"]] == [1, 4]
    assert [(r["child"], r["reason"], r["callee"]) for r in report["unresolved"]] == [
        (2, "unmapped_target", None), (3, "disallowed_kind", None)
    ]


def test_setup_create2_and_ambiguous_prefix():
    result, deployment, _, bindings = _example()
    deployment[2]["trace"]["kind"] = "CREATE2"
    assert len(read_forge_test(result, bindings)["edges"]) == 3
    bindings["Duplicate"] = bindings["Swatch"]
    assert len(read_forge_test(result, bindings)["edges"]) == 1


@pytest.mark.parametrize("phase", ["Setup", "Execution"])
def test_reverted_factory_does_not_leak_binding(phase):
    result, deployment, execution, bindings = _example()
    creation = deployment.pop()["trace"]
    if phase == "Setup":
        result["traces"].insert(1, ["Setup", {"arena": [
            {"idx": 0, "parent": None, "trace": {"kind": "CALL", "success": False}},
            {"idx": 1, "parent": 0, "trace": creation},
        ]}])
    else:
        execution[2]["trace"]["success"] = False
        execution[2]["children"] = [5]
        execution.append({"idx": 5, "parent": 2, "children": [],
                          "trace": dict(creation, depth=3, caller="0xdead")})
    report = read_forge_test(result, bindings)
    assert report["unresolved"][-1]["child"] == 4
    assert report["unresolved"][-1]["reason"] == "unmapped_target"


def test_duplicate_execution_deployment_rejected():
    result, deployment, execution, bindings = _example()
    execution[3]["trace"].update(deployment[2]["trace"])
    with pytest.raises(ValueError, match="ambiguous deployment"):
        read_forge_test(result, bindings)


def _complete_review(source_pin: str = "pin_abc") -> dict[str, str]:
    return {
        "actor": "user",
        "permissions": "public",
        "sequence": "call Relay.measure -> Swatch.hue",
        "impact": "wrong swatch accounting",
        "counterargument": "fallback intentional",
        "counterargument_resolution": "verified against specification",
        "policy_pin": "pol1",
        "source_pin": source_pin,
    }


def test_qualify_with_foundry_trace_requires_admitted_runner_for_promotion():
    raw, bindings = _sample_trace_and_bindings()
    finding = Finding("sibling_guard_asymmetry", "Swatch.hue", "Swatch.sol", 10, 20, "high", (), value_surfaces=("value",))

    unattested = qualify_with_foundry_trace(finding, _complete_review(), raw, bindings, source_pin="pin_abc")
    assert unattested.state is EvidenceState.HYPOTHESIS
    assert unattested.authority == "advisory_only"
    assert unattested.ready_for_execution
    assert unattested.holds == ()
    assert unattested.execution_evidence is not None
    assert unattested.execution_evidence.target_observed is True
    assert unattested.execution_evidence.caller_edge_observed is True
    assert len(unattested.execution_evidence.matched_edges) == 2

    attestation = AdmittedRunnerAttestation(
        runner_id="forge-offline-v1",
        source_pin="pin_abc",
        trace_sha256=_sha(raw),
    )
    attested = qualify_with_foundry_trace(
        finding, _complete_review(), raw, bindings, source_pin="pin_abc", admitted_runner=attestation
    )
    assert attested.state is EvidenceState.VERIFIED_EXECUTION
    assert attested.authority == "admitted_runner:forge-offline-v1"
    assert attested.ready_for_execution
    assert attested.holds == ()
    assert attested.receipt_digest == _sha(raw)


def test_qualify_with_foundry_trace_consumes_caller_substituted_callee_attribution():
    result, _, execution, bindings = _example()
    # Substitute caller on both Swatch.hue frames (e.g., vm.prank)
    execution[2]["trace"]["caller"] = "0x" + "de" * 20
    execution[4]["trace"]["caller"] = "0x" + "de" * 20
    raw = json.dumps({"test/Suite.t.sol:SuiteTest": {"test_results": {"testSequence()": result}}}).encode("utf-8")
    finding = Finding("sibling_guard_asymmetry", "Swatch.hue", "Swatch.sol", 10, 20, "high", (), value_surfaces=("value",))
    attestation = AdmittedRunnerAttestation("forge-offline-v1", "pin_abc", _sha(raw))

    # Target-method attribution suffices by default when caller_substituted succeeds
    attributed = qualify_with_foundry_trace(
        finding, _complete_review(), raw, bindings, source_pin="pin_abc", admitted_runner=attestation
    )
    assert attributed.state is EvidenceState.VERIFIED_EXECUTION
    assert attributed.execution_evidence is not None
    assert attributed.execution_evidence.target_observed is True
    assert attributed.execution_evidence.caller_edge_observed is False
    assert attributed.execution_evidence.attributed_targets == (
        ("Swatch.hue(uint256)", "caller_substituted"),
        ("Swatch.hue(uint256)", "caller_substituted"),
    )

    # Strict caller-edge mode rejects caller_substituted-only proof
    strict = qualify_with_foundry_trace(
        finding,
        _complete_review(),
        raw,
        bindings,
        source_pin="pin_abc",
        admitted_runner=attestation,
        require_strict_edge=True,
    )
    assert strict.state is EvidenceState.HYPOTHESIS
    assert not strict.ready_for_execution
    assert "foundry_caller_edge_unobserved" in strict.holds


def test_qualify_with_foundry_trace_rejects_reverted_unobserved_and_bad_attestation():
    result, _, execution, bindings = _example()
    execution[2]["trace"]["success"] = False
    execution[4]["trace"]["success"] = False
    raw = json.dumps({"test/Suite.t.sol:SuiteTest": {"test_results": {"testSequence()": result}}}).encode("utf-8")
    attestation = AdmittedRunnerAttestation("forge-offline-v1", "pin_abc", _sha(raw))

    reverted_finding = Finding("sibling_guard_asymmetry", "Swatch.hue", "Swatch.sol", 10, 20, "high", (), value_surfaces=("value",))
    reverted = qualify_with_foundry_trace(
        reverted_finding, _complete_review(), raw, bindings, source_pin="pin_abc", admitted_runner=attestation
    )
    assert reverted.state is EvidenceState.HYPOTHESIS
    assert "foundry_target_only_reverted" in reverted.holds
    assert reverted.execution_evidence is not None
    assert reverted.execution_evidence.target_observed is False
    assert reverted.execution_evidence.reverted_targets == ("Swatch.hue(uint256)", "Swatch.hue(uint256)")

    missing_finding = Finding("sibling_guard_asymmetry", "Swatch.withdraw", "Swatch.sol", 10, 20, "high", (), value_surfaces=("value",))
    missing = qualify_with_foundry_trace(
        missing_finding, _complete_review(), raw, bindings, source_pin="pin_abc", admitted_runner=attestation
    )
    assert missing.state is EvidenceState.HYPOTHESIS
    assert "foundry_target_not_observed" in missing.holds

    raw_ok, bindings_ok = _sample_trace_and_bindings()
    ok_finding = Finding("sibling_guard_asymmetry", "Relay.measure", "Relay.sol", 10, 20, "high", (), value_surfaces=("value",))
    for bad_attestation in (
        AdmittedRunnerAttestation("forge-offline-v1", "pin_abc", "0" * 64),
        AdmittedRunnerAttestation("forge-offline-v1", "wrong_pin", _sha(raw_ok)),
        AdmittedRunnerAttestation("forge-offline-v1", "pin_abc", _sha(raw_ok), reproduced=False),
        AdmittedRunnerAttestation("   ", "pin_abc", _sha(raw_ok)),
    ):
        res = qualify_with_foundry_trace(
            ok_finding, _complete_review(), raw_ok, bindings_ok, source_pin="pin_abc", admitted_runner=bad_attestation
        )
        assert res.state is EvidenceState.HYPOTHESIS
        assert "admitted_runner_attestation_invalid" in res.holds


def test_qualify_with_foundry_trace_blocks_ambiguous_bare_shared_selector():
    # Two distinct contracts expose the same balanceOf(address) selector (Solady collision pattern)
    test_code = b"\x60\x80\x60\x50"
    asset_code = b"\x60\x80\x60\x51"
    vault_code = b"\x60\x80\x60\x52"
    test_addr = "0x" + "11" * 20
    asset_addr = "0x" + "22" * 20
    vault_addr = "0x" + "33" * 20
    sel_test = "aaaa1111"
    sel_bal = "70a08231"
    bindings = {
        "CollisionTest": {"creation_sha256": _sha(test_code), "creation_bytes": len(test_code), "methods": {"testBal()": sel_test}},
        "Asset": {"creation_sha256": _sha(asset_code), "creation_bytes": len(asset_code), "methods": {"balanceOf(address)": sel_bal}},
        "Vault": {"creation_sha256": _sha(vault_code), "creation_bytes": len(vault_code), "methods": {"balanceOf(address)": sel_bal}},
    }
    raw_trace = {
        "test/Collision.t.sol:CollisionTest": {
            "test_results": {
                "testBal()": {
                    "status": "Success",
                    "traces": [
                        ["Deployment", {"arena": [
                            {"idx": 0, "parent": None, "children": [], "trace": {"kind": "CREATE", "success": True, "address": test_addr, "data": "0x" + test_code.hex()}},
                            {"idx": 1, "parent": None, "children": [], "trace": {"kind": "CREATE", "success": True, "address": asset_addr, "data": "0x" + asset_code.hex()}},
                            {"idx": 2, "parent": None, "children": [], "trace": {"kind": "CREATE", "success": True, "address": vault_addr, "data": "0x" + vault_code.hex()}},
                        ]}],
                        ["Execution", {"arena": [
                            {"idx": 0, "parent": None, "children": [1, 2], "trace": {"depth": 0, "kind": "CALL", "success": True, "caller": "0x" + "00" * 20, "address": test_addr, "data": "0x" + sel_test}},
                            {"idx": 1, "parent": 0, "children": [], "trace": {"depth": 1, "kind": "STATICCALL", "success": True, "caller": test_addr, "address": asset_addr, "data": "0x" + sel_bal}},
                            {"idx": 2, "parent": 0, "children": [], "trace": {"depth": 1, "kind": "STATICCALL", "success": True, "caller": test_addr, "address": vault_addr, "data": "0x" + sel_bal}},
                        ]}],
                    ],
                }
            }
        }
    }
    raw = json.dumps(raw_trace).encode("utf-8")
    attestation = AdmittedRunnerAttestation("forge-offline-v1", "pin_abc", _sha(raw))

    bare_finding = Finding("sibling_guard_asymmetry", "balanceOf", "Vault.sol", 10, 20, "high", (), value_surfaces=("value",))
    bare_res = qualify_with_foundry_trace(
        bare_finding, _complete_review(), raw, bindings, source_pin="pin_abc", admitted_runner=attestation
    )
    assert bare_res.state is EvidenceState.HYPOTHESIS
    assert "foundry_target_ambiguous" in bare_res.holds
    assert bare_res.execution_evidence is not None
    assert bare_res.execution_evidence.target_observed is False

    qualified_finding = Finding("sibling_guard_asymmetry", "Vault.balanceOf", "Vault.sol", 10, 20, "high", (), value_surfaces=("value",))
    qual_res = qualify_with_foundry_trace(
        qualified_finding, _complete_review(), raw, bindings, source_pin="pin_abc", admitted_runner=attestation
    )
    assert qual_res.state is EvidenceState.VERIFIED_EXECUTION
    assert qual_res.execution_evidence is not None
    assert qual_res.execution_evidence.matched_edges == (
        ("CollisionTest.testBal()", "Vault.balanceOf(address)", "STATICCALL"),
    )


def test_qualify_with_foundry_trace_supports_execution_phase_create2_factory():
    result, deployment, execution, bindings = _example()
    creation = deployment.pop()["trace"]
    execution[3]["trace"].update(creation, kind="CREATE2")
    raw = json.dumps({"test/Suite.t.sol:SuiteTest": {"test_results": {"testSequence()": result}}}).encode("utf-8")
    finding = Finding("sibling_guard_asymmetry", "Swatch.hue", "Swatch.sol", 10, 20, "high", (), value_surfaces=("value",))
    attestation = AdmittedRunnerAttestation("forge-offline-v1", "pin_abc", _sha(raw))

    res = qualify_with_foundry_trace(
        finding, _complete_review(), raw, bindings, source_pin="pin_abc", admitted_runner=attestation
    )
    assert res.state is EvidenceState.VERIFIED_EXECUTION
    assert res.execution_evidence is not None
    # Only the post-CREATE2 call (frame 4) resolves; pre-CREATE2 frame 2 remains unmapped_target.
    assert len(res.execution_evidence.matched_edges) == 1
    assert ("unmapped_target", 1) in res.execution_evidence.unresolved_reason_counts


def test_predeployed_addresses_discover_artifacts_and_cli(tmp_path, capsys):
    from mipdelta import cli
    from mipdelta.foundry_receipts import discover_forge_artifacts

    # Build a trace where Swatch is predeployed (no CREATE frame in Deployment/Setup)
    result, deployment, execution, bindings = _example()
    swatch_entry = deployment.pop()
    swatch_addr = swatch_entry["trace"]["address"]
    raw_trace = json.dumps({"test/Suite.t.sol:SuiteTest": {"test_results": {"testSequence()": result}}}).encode("utf-8")

    # Without predeployed_addresses, Swatch frames remain unmapped_target
    summary_no_pre = summarize_forge_trace(raw_trace, bindings)
    assert len(summary_no_pre["test/Suite.t.sol:SuiteTest"]["testSequence()"]["edges"]) == 1

    # With predeployed_addresses, both Swatch.hue edges resolve cleanly
    summary_pre = summarize_forge_trace(
        raw_trace,
        bindings,
        predeployed_addresses={swatch_addr: "src/Swatch.sol:Swatch"},
    )
    assert len(summary_pre["test/Suite.t.sol:SuiteTest"]["testSequence()"]["edges"]) == 3

    # Write Forge-style out/ directory (including skipped build-info, abstract empty bytecode, unlinked library)
    out_dir = tmp_path / "out"
    (out_dir / "build-info").mkdir(parents=True)
    (out_dir / "build-info" / "ignored.json").write_text("{}", encoding="utf-8")
    (out_dir / "Swatch.sol").mkdir(parents=True)
    (out_dir / "SuiteTest.sol").mkdir(parents=True)
    (out_dir / "Relay.sol").mkdir(parents=True)
    (out_dir / "Abstract.sol").mkdir(parents=True)
    (out_dir / "Unlinked.sol").mkdir(parents=True)

    (out_dir / "Swatch.sol" / "Swatch.json").write_text(
        json.dumps({"bytecode": {"object": "0x60806042"}, "methodIdentifiers": {"hue(uint256)": "01020304"}}),
        encoding="utf-8",
    )
    (out_dir / "Relay.sol" / "Relay.json").write_text(
        json.dumps({"bytecode": {"object": "0x60806041"}, "methodIdentifiers": {"measure(uint256)": "abcdef01"}}),
        encoding="utf-8",
    )
    (out_dir / "SuiteTest.sol" / "SuiteTest.json").write_text(
        json.dumps({"bytecode": {"object": "0x60806040"}, "methodIdentifiers": {"testSequence()": "12345678"}}),
        encoding="utf-8",
    )
    (out_dir / "Abstract.sol" / "Abstract.json").write_text(
        json.dumps({"bytecode": {"object": "0x"}, "methodIdentifiers": {}}),
        encoding="utf-8",
    )
    (out_dir / "Unlinked.sol" / "Unlinked.json").write_text(
        json.dumps({"bytecode": {"object": "0x6080__$1234567890abcdef1234567890abcdef12$__52"}, "methodIdentifiers": {}}),
        encoding="utf-8",
    )
    discovered = discover_forge_artifacts(out_dir)
    assert set(discovered.keys()) == {"Swatch", "Relay", "SuiteTest"}

    trace_file = tmp_path / "trace.json"
    trace_file.write_bytes(raw_trace)
    finding_file = tmp_path / "finding.json"
    finding_file.write_text(
        json.dumps({
            "detector": "sibling_guard_asymmetry",
            "symbol": "Swatch.hue",
            "path": "src/Swatch.sol",
            "start_line": 10,
            "end_line": 20,
            "confidence": "high",
            "evidence": ["missing guard"],
            "value_surfaces": ["value"],
        }),
        encoding="utf-8",
    )
    review_file = tmp_path / "review.json"
    review_file.write_text(json.dumps(_complete_review()), encoding="utf-8")
    pre_file = tmp_path / "predeployed.json"
    pre_file.write_text(json.dumps({swatch_addr: "Swatch"}), encoding="utf-8")

    # Without --runner-id -> stays hypothesis
    capsys.readouterr()
    rc = cli.main_cli([
        "--qualify-foundry",
        "--trace", str(trace_file),
        "--out-dir", str(out_dir),
        "--finding-json", str(finding_file),
        "--review-json", str(review_file),
        "--source-pin", "pin_abc",
        "--predeployed-json", str(pre_file),
        "--json",
    ])
    assert rc == 0
    out_hyp = json.loads(capsys.readouterr().out)
    assert out_hyp["mode"] == "qualify-foundry"
    assert out_hyp["state"] == "hypothesis"
    assert out_hyp["ready_for_execution"] is True
    assert out_hyp["execution_evidence"]["target_observed"] is True
    assert len(out_hyp["execution_evidence"]["matched_edges"]) == 2

    # With --runner-id and NO --reproduced -> attestation invalid, stays hypothesis
    rc_bad = cli.main_cli([
        "--qualify-foundry",
        "--trace", str(trace_file),
        "--out-dir", str(out_dir),
        "--finding-json", str(finding_file),
        "--review-json", str(review_file),
        "--source-pin", "pin_abc",
        "--predeployed-json", str(pre_file),
        "--runner-id", "docker-foundry-offline",
        "--json",
    ])
    assert rc_bad == 0
    out_bad = json.loads(capsys.readouterr().out)
    assert out_bad["state"] == "hypothesis"
    assert "admitted_runner_attestation_invalid" in out_bad["holds"]

    # With --runner-id and --reproduced -> verified_execution
    rc_ok = cli.main_cli([
        "--qualify-foundry",
        "--trace", str(trace_file),
        "--out-dir", str(out_dir),
        "--finding-json", str(finding_file),
        "--review-json", str(review_file),
        "--source-pin", "pin_abc",
        "--predeployed-json", str(pre_file),
        "--runner-id", "docker-foundry-offline",
        "--reproduced",
        "--json",
    ])
    assert rc_ok == 0
    out_ok = json.loads(capsys.readouterr().out)
    assert out_ok["state"] == "verified_execution"
    assert out_ok["authority"] == "admitted_runner:docker-foundry-offline"
