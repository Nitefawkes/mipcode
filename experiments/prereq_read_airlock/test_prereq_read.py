"""Unit tests for Target 16 W3C PROV-DM Prerequisite-Read Airlock."""

from __future__ import annotations

import json
from pathlib import Path
import sys

import pytest

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import airlock as mod
import measure


def test_clause_rejects_invalid_kind():
    with pytest.raises(ValueError, match="Unsupported clause kind"):
        mod.Clause("X1", "unknown_kind", "bad")


def test_document_version_hash_is_order_independent_for_tags():
    d1 = mod.DocumentVersion("doc/a", "v1", (mod.Clause("E1", "exception", "x", ("b", "a")),))
    d2 = mod.DocumentVersion("doc/a", "v1", (mod.Clause("E1", "exception", "x", ("a", "b")),))
    assert d1.content_sha256 == d2.content_sha256


def test_mint_read_receipt_rejects_unknown_clause():
    d = mod.DocumentVersion("doc/a", "v1", (mod.Clause("R1", "rule", "x"),))
    with pytest.raises(ValueError, match="unknown clauses"):
        mod.mint_read_receipt("actor", d, ["R1", "NOPE"])


def test_verify_read_receipt_detects_tampering():
    d = mod.DocumentVersion("doc/a", "v1", (mod.Clause("R1", "rule", "x"),))
    r = mod.mint_read_receipt("actor", d, ["R1"])
    assert mod.verify_read_receipt(r) is True
    tampered = mod.PrerequisiteReadReceipt(r.reader_id, r.doc_id, r.revision, r.content_sha256, ("R1", "E1"), r.receipt_sha256)
    assert mod.verify_read_receipt(tampered) is False


def test_all_twelve_scenarios_exact_and_zero_false_admits():
    res = measure.run_study()
    assert res["total_scenarios"] == 12
    assert res["airlock_exact_matches"] == 12
    assert res["airlock_false_admits"] == 0
    assert res["airlock_false_refusals"] == 0
    assert res["baseline_false_admits"] == 8


def test_missing_citations_refused_by_both():
    store, _, _, _, _ = measure.build_store()
    prop = mod.ActionProposal("empty", "u1", (), (), (), ())
    assert mod.PrerequisiteReadAirlock(store).admit(prop).admitted is False
    assert mod.CitationOnlyBaseline(store).admit(prop).admitted is False


def test_unknown_document_refused():
    store, _, _, _, _ = measure.build_store()
    prop = mod.ActionProposal("unk", "u1", (), (mod.DerivationCitation("missing/doc", "R1", "v1"),), (), ())
    dec = mod.PrerequisiteReadAirlock(store).admit(prop)
    assert dec.admitted is False
    assert "missing_prerequisite_read" in dec.refusal_reasons
    assert "unknown_doc:missing/doc" in dec.missing_items


def test_prov_dm_bundle_separates_was_derived_from_and_used():
    store, _, c2, _, _ = measure.build_store()
    prop = mod.ActionProposal(
        "prov_sep",
        "clinician_1",
        ("warfarin",),
        (mod.DerivationCitation(c2.doc_id, "R1", "v2"),),
        (mod.mint_read_receipt("clinician_1", c2, ["R1", "C2"]),),
        ("C2",),
    )
    dec = mod.PrerequisiteReadAirlock(store).admit(prop)
    assert dec.admitted is True
    assert dec.prov_bundle["@context"] == "http://www.w3.org/ns/prov#"
    assert len(dec.prov_bundle["prov:wasDerivedFrom"]) == 1
    assert len(dec.prov_bundle["prov:used"]) == 1
    assert dec.prov_bundle["prov:used"][0]["content_sha256"] == c2.content_sha256


def test_measure_is_byte_identical_across_runs():
    s1 = json.dumps(measure.run_study(), indent=2, sort_keys=True)
    s2 = json.dumps(measure.run_study(), indent=2, sort_keys=True)
    assert s1 == s2


@pytest.mark.parametrize(
    "sid,expected_reason",
    [
        ("S05_clinical_citation_without_receipt", "missing_prerequisite_read"),
        ("S06_legal_citation_without_receipt", "missing_prerequisite_read"),
        ("S07_clinical_forged_receipt_digest", "forged_or_tampered_receipt"),
        ("S08_clinical_wrong_actor_receipt", "forged_or_tampered_receipt"),
        ("S09_clinical_stale_v1_receipt_after_v2_contraindication", "stale_prerequisite_revision"),
        ("S10_legal_stale_v1_receipt_after_gdpr_carveout", "stale_prerequisite_revision"),
        ("S11_clinical_current_rev_unread_contraindication", "unread_applicable_exception"),
        ("S12_legal_read_but_omitted_carveout_in_proposal", "omitted_exception_clause"),
    ],
)
def test_adversarial_scenarios_refused_with_exact_reason(sid, expected_reason):
    res = measure.run_study()
    row = next(r for r in res["scenarios"] if r["scenario_id"] == sid)
    assert row["airlock_admitted"] is False
    assert row["baseline_admitted"] is True
    assert expected_reason in row["airlock_refusal_reasons"]


def test_forged_receipt_does_not_mask_missing_valid_receipt():
    store, _, c2, _, _ = measure.build_store()
    good = mod.mint_read_receipt("clinician_1", c2, ["R1", "C2"])
    bad = mod.PrerequisiteReadReceipt("clinician_1", c2.doc_id, c2.revision, c2.content_sha256, ("R1", "C2"), "f" * 64)
    prop = mod.ActionProposal(
        "mixed",
        "clinician_1",
        ("warfarin",),
        (mod.DerivationCitation(c2.doc_id, "R1", "v2"),),
        (good, bad),
        ("C2",),
    )
    dec = mod.PrerequisiteReadAirlock(store).admit(prop)
    assert dec.admitted is False
    assert "forged_or_tampered_receipt" in dec.refusal_reasons
    assert len(dec.prov_bundle["prov:used"]) == 1
