from dataclasses import asdict, replace

import pytest

from mipdelta.consumer_drift import ConsumerSource, compare_idl_consumers


P = "a" * 40
C = "b" * 40
OTHER = "c" * 40
IDL = {"instructions": [{"name": "Record", "accounts": [{"name": "ledger"}]}]}
LITERAL = "const instruction = { accounts: [getAccountMeta(accounts.ledger)] };"
BUILDER = "function build(inputs) { const accounts = { ledger: inputs.ledger }; " + LITERAL + " return instruction; }"


def check(sources, producer=P):
    result, = compare_idl_consumers(IDL, sources, producer_rev=producer)
    return result


@pytest.mark.parametrize(("producer", "sources", "consumer_rev", "reason"), [
    (None, {"Record": ConsumerSource(P, C, BUILDER)}, C, "producer revision"),
    ("latest", {"Record": ConsumerSource(P, C, BUILDER)}, C, "producer revision"),
    (P, {}, None, "missing consumer pairing"),
    (P, {"Record": BUILDER}, None, "unpinned"),
    (P, {"Record": ConsumerSource(P, None, BUILDER)}, None, "unpinned"),
    (P, {"Record": ConsumerSource(None, C, BUILDER)}, C, "unpinned"),
    (P, {"Record": ConsumerSource(P, "main", BUILDER)}, "main", "unpinned"),
    (P, {"Record": ConsumerSource(OTHER, C, BUILDER)}, C, "different producer"),
    (P, {"Record": [ConsumerSource(P, C, BUILDER), ConsumerSource(P, OTHER, BUILDER)]}, None, "ambiguous"),
])
def test_no_verdict_without_a_unique_complete_pair(producer, sources, consumer_rev, reason):
    result = check(sources, producer)
    assert (result.producer_rev, result.consumer_rev) == (producer, consumer_rev)
    assert (result.name_order_status, result.input_role_status, result.status) == ("unknown",) * 3
    assert reason in result.reason
    assert result.verification_request() is None
    if "ambiguous" in reason:
        assert result.candidate_pairs == ((P, C), (P, OTHER))


def test_legacy_invocation_preserves_unknown_and_reason():
    result, = compare_idl_consumers(IDL, {"Record": BUILDER})
    assert result.status == "unknown" and "producer revision" in result.reason


@pytest.mark.parametrize("bad_provenance", [
    {"consumer_rev": None}, {"producer_rev": "latest"}, {"candidate_pairs": ()},
    {"candidate_pairs": ((OTHER, C),)}, {"candidate_pairs": ((P, OTHER),)},
    {"candidate_pairs": ((P, C), (P, C))},
])
@pytest.mark.parametrize("field", ["name_order_status", "input_role_status"])
def test_report_rejects_drift_without_consistent_provenance(bad_provenance, field):
    base = check({"Record": ConsumerSource(P, C, BUILDER)})
    with pytest.raises(ValueError, match="drift"):
        replace(base, **bad_provenance, **{field: "drift"})


def test_literal_slots_without_a_builder_are_structural_evidence_only():
    result = check({"Record": ConsumerSource(P, C, LITERAL)})
    assert (result.name_order_status, result.status) == ("matches", "unknown")
    assert result.observed == ("ledger",)
    assert result.observed_inputs == ()
    assert asdict(result)["status"] == result.status


def test_serialized_handoff_preserves_pair_and_unverified_scope():
    source = BUILDER.replace("ledger: inputs.ledger", "ledger: inputs.other")
    result = check({"Record": ConsumerSource(P, C, source)})
    request = result.verification_request()
    assert asdict(request) == {
        "instruction": "Record", "producer_rev": P, "consumer_rev": C,
        "comparison": "input_role", "expected": ("ledger",), "observed": ("other",),
        "execution_status": "not_run", "invariant_status": "not_run", "impact_status": "unverified",
    }
    assert asdict(result)["evidence_scope"] == "source_account_slots"
    with pytest.raises(ValueError, match="immutable"):
        replace(request, producer_rev="main")


@pytest.mark.parametrize(("source", "names"), [
    ("// " + LITERAL, "unknown"),
    (LITERAL.replace("getAccountMeta(accounts.ledger)", "...remaining"), "unknown"),
    (LITERAL.replace("getAccountMeta(accounts.ledger)", ",getAccountMeta(accounts.ledger)"), "unknown"),
    (LITERAL.replace("getAccountMeta(accounts.ledger)", "'getAccountMeta(accounts.ledger)'"), "unknown"),
    (BUILDER.replace("ledger: inputs.ledger", "...inputs"), "matches"),
    (BUILDER.replace("ledger: inputs.ledger", "ledger: inputs.ledger, ledger: inputs.other"), "matches"),
    (BUILDER.replace(LITERAL, "accounts.ledger = inputs.other; " + LITERAL), "matches"),
    (BUILDER.replace("return instruction;", "instruction.accounts.reverse(); return instruction;"), "matches"),
    (BUILDER.replace("return instruction;", "return /* line\nbreak */ instruction;"), "matches"),
    (BUILDER.replace("{ accounts: [", "{ change: (accounts.ledger = inputs.other), accounts: ["), "matches"),
    (BUILDER.replace("const accounts", "let accounts"), "matches"),
    (BUILDER + BUILDER.replace("build(", "second("), "unknown"),
])
def test_unsupported_source_never_claims_input_agreement(source, names):
    result = check({"Record": ConsumerSource(P, C, source)})
    assert result.name_order_status == names
    assert result.status == "unknown" and result.reason
