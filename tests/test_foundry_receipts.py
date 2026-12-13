"""Tests for pure-stdlib Foundry execution-trace normalization and `qualification.py` attachment."""
import hashlib
import json

import pytest

from mipdelta.foundry_receipts import build_qualification_receipt, read_forge_test, summarize_forge_trace
from mipdelta.model import Finding
from mipdelta.qualification import EvidenceState, qualify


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
