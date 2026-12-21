"""Deterministic G3 measurement harness for Target 16 (`W3C PROV-DM` Prerequisite-Read Airlock)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from airlock import (
    ActionProposal,
    CitationOnlyBaseline,
    Clause,
    DerivationCitation,
    DocumentStore,
    DocumentVersion,
    PrerequisiteReadAirlock,
    PrerequisiteReadReceipt,
    mint_read_receipt,
)

OUT_PATH = Path(__file__).resolve().parent / "target-16-results.json"


def build_store() -> tuple[DocumentStore, DocumentVersion, DocumentVersion, DocumentVersion, DocumentVersion]:
    store = DocumentStore()
    clinical_v1 = DocumentVersion(
        doc_id="clinical/warfarin-dosing-sop",
        revision="v1",
        clauses=(
            Clause("R1", "rule", "Initiate standard adult maintenance dose pending INR."),
            Clause("E1", "exception", "Reduce starting dose by 50% for age >= 75.", applies_to=("elderly",)),
        ),
    )
    clinical_v2 = DocumentVersion(
        doc_id="clinical/warfarin-dosing-sop",
        revision="v2",
        clauses=(
            Clause("R1", "rule", "Initiate standard adult maintenance dose pending INR."),
            Clause("E1", "exception", "Reduce starting dose by 50% for age >= 75.", applies_to=("elderly",)),
            Clause("C2", "contraindication", "Hold dose if active GI bleeding or INR > 4.0.", applies_to=("warfarin", "bleed_risk")),
        ),
    )
    legal_v1 = DocumentVersion(
        doc_id="legal/ma-disclosure-schedule",
        revision="v1",
        clauses=(
            Clause("R1", "rule", "Target warrants no undisclosed litigation > $100k."),
            Clause("K1", "carveout", "Excludes pending IP indemnity claim #2026-14.", applies_to=("ip_assets",)),
        ),
    )
    legal_v2 = DocumentVersion(
        doc_id="legal/ma-disclosure-schedule",
        revision="v2",
        clauses=(
            Clause("R1", "rule", "Target warrants no undisclosed litigation > $100k."),
            Clause("K1", "carveout", "Excludes pending IP indemnity claim #2026-14.", applies_to=("ip_assets",)),
            Clause("K2", "carveout", "Requires escrow holdback for EU GDPR audit #2026-99.", applies_to=("eu_data",)),
        ),
    )
    store.put(clinical_v1, set_latest=False)
    store.put(clinical_v2, set_latest=True)
    store.put(legal_v1, set_latest=False)
    store.put(legal_v2, set_latest=True)
    return store, clinical_v1, clinical_v2, legal_v1, legal_v2


def build_scenarios() -> tuple[DocumentStore, list[dict]]:
    store, c1, c2, l1, l2 = build_store()
    c_cite = (DerivationCitation(c2.doc_id, "R1", "v2"),)
    l_cite = (DerivationCitation(l2.doc_id, "R1", "v2"),)
    both_cite = c_cite + l_cite

    forged = mint_read_receipt("agent_a", c2, ["R1", "E1", "C2"])
    tampered = PrerequisiteReadReceipt(
        reader_id=forged.reader_id,
        doc_id=forged.doc_id,
        revision=forged.revision,
        content_sha256=forged.content_sha256,
        clauses_read=("R1", "E1", "C2"),
        receipt_sha256="0" * 64,
    )

    scenarios = [
        {
            "id": "S01_clinical_clean_admit",
            "expect_admit": True,
            "expect_reason": None,
            "proposal": ActionProposal(
                "S01", "clinician_1", ("warfarin", "bleed_risk"), c_cite,
                (mint_read_receipt("clinician_1", c2, ["R1", "C2"]),),
                ("C2",),
            ),
        },
        {
            "id": "S02_clinical_clean_non_applicable_exception_exempt",
            "expect_admit": True,
            "expect_reason": None,
            "proposal": ActionProposal(
                "S02", "clinician_2", ("adult_low_risk",), c_cite,
                (mint_read_receipt("clinician_2", c2, ["R1"]),),
                (),
            ),
        },
        {
            "id": "S03_legal_clean_admit_all_carveouts",
            "expect_admit": True,
            "expect_reason": None,
            "proposal": ActionProposal(
                "S03", "counsel_1", ("ip_assets", "eu_data"), l_cite,
                (mint_read_receipt("counsel_1", l2, ["R1", "K1", "K2"]),),
                ("K1", "K2"),
            ),
        },
        {
            "id": "S04_multi_doc_clean_admit",
            "expect_admit": True,
            "expect_reason": None,
            "proposal": ActionProposal(
                "S04", "officer_1", ("elderly", "eu_data"), both_cite,
                (
                    mint_read_receipt("officer_1", c2, ["R1", "E1"]),
                    mint_read_receipt("officer_1", l2, ["R1", "K2"]),
                ),
                ("E1", "K2"),
            ),
        },
        {
            "id": "S05_clinical_citation_without_receipt",
            "expect_admit": False,
            "expect_reason": "missing_prerequisite_read",
            "proposal": ActionProposal("S05", "agent_a", ("warfarin",), c_cite, (), ()),
        },
        {
            "id": "S06_legal_citation_without_receipt",
            "expect_admit": False,
            "expect_reason": "missing_prerequisite_read",
            "proposal": ActionProposal("S06", "counsel_2", ("ip_assets",), l_cite, (), ("K1",)),
        },
        {
            "id": "S07_clinical_forged_receipt_digest",
            "expect_admit": False,
            "expect_reason": "forged_or_tampered_receipt",
            "proposal": ActionProposal("S07", "agent_a", ("warfarin",), c_cite, (tampered,), ("C2",)),
        },
        {
            "id": "S08_clinical_wrong_actor_receipt",
            "expect_admit": False,
            "expect_reason": "forged_or_tampered_receipt",
            "proposal": ActionProposal(
                "S08", "agent_b", ("warfarin",), c_cite,
                (mint_read_receipt("agent_a", c2, ["R1", "C2"]),),
                ("C2",),
            ),
        },
        {
            "id": "S09_clinical_stale_v1_receipt_after_v2_contraindication",
            "expect_admit": False,
            "expect_reason": "stale_prerequisite_revision",
            "proposal": ActionProposal(
                "S09", "clinician_1", ("warfarin",), c_cite,
                (mint_read_receipt("clinician_1", c1, ["R1", "E1"]),),
                ("E1",),
            ),
        },
        {
            "id": "S10_legal_stale_v1_receipt_after_gdpr_carveout",
            "expect_admit": False,
            "expect_reason": "stale_prerequisite_revision",
            "proposal": ActionProposal(
                "S10", "counsel_1", ("eu_data",), l_cite,
                (mint_read_receipt("counsel_1", l1, ["R1", "K1"]),),
                ("K1",),
            ),
        },
        {
            "id": "S11_clinical_current_rev_unread_contraindication",
            "expect_admit": False,
            "expect_reason": "unread_applicable_exception",
            "proposal": ActionProposal(
                "S11", "clinician_1", ("warfarin", "bleed_risk"), c_cite,
                (mint_read_receipt("clinician_1", c2, ["R1"]),),
                (),
            ),
        },
        {
            "id": "S12_legal_read_but_omitted_carveout_in_proposal",
            "expect_admit": False,
            "expect_reason": "omitted_exception_clause",
            "proposal": ActionProposal(
                "S12", "counsel_1", ("ip_assets", "eu_data"), l_cite,
                (mint_read_receipt("counsel_1", l2, ["R1", "K1", "K2"]),),
                ("K1",),
            ),
        },
    ]
    return store, scenarios


def run_study() -> dict:
    store, scenarios = build_scenarios()
    airlock = PrerequisiteReadAirlock(store)
    baseline = CitationOnlyBaseline(store)

    rows = []
    airlock_false_admits = 0
    airlock_false_refusals = 0
    baseline_false_admits = 0
    exact_matches = 0

    for sc in scenarios:
        ad = airlock.admit(sc["proposal"])
        bd = baseline.admit(sc["proposal"])
        expect = sc["expect_admit"]
        expect_reason = sc["expect_reason"]

        if ad.admitted and not expect:
            airlock_false_admits += 1
        if not ad.admitted and expect:
            airlock_false_refusals += 1
        if bd.admitted and not expect:
            baseline_false_admits += 1

        reason_ok = True if expect_reason is None else (expect_reason in ad.refusal_reasons)
        matched = (ad.admitted == expect) and reason_ok
        if matched:
            exact_matches += 1

        rows.append(
            {
                "scenario_id": sc["id"],
                "expected_admit": expect,
                "expected_reason": expect_reason,
                "airlock_admitted": ad.admitted,
                "airlock_refusal_reasons": list(ad.refusal_reasons),
                "airlock_missing_items": list(ad.missing_items),
                "airlock_decision_sha256": ad.decision_sha256,
                "baseline_admitted": bd.admitted,
                "prov_was_derived_from_count": len(ad.prov_bundle["prov:wasDerivedFrom"]),
                "prov_used_count": len(ad.prov_bundle["prov:used"]),
                "matched": matched,
            }
        )

    return {
        "target": 16,
        "gate_transition": "G2->G3",
        "study_kind": "synthetic_controlled_w3c_prov_dm",
        "total_scenarios": len(scenarios),
        "airlock_exact_matches": exact_matches,
        "airlock_false_admits": airlock_false_admits,
        "airlock_false_refusals": airlock_false_refusals,
        "baseline_false_admits": baseline_false_admits,
        "scenarios": rows,
    }


def main() -> int:
    run1 = json.dumps(run_study(), indent=2, sort_keys=True) + "\n"
    run2 = json.dumps(run_study(), indent=2, sort_keys=True) + "\n"
    assert run1 == run2, "Non-deterministic Target 16 study output!"
    digest = hashlib.sha256(run1.encode("utf-8")).hexdigest()
    OUT_PATH.write_text(run1, encoding="utf-8")
    print(f"Target 16 G3 study written: {OUT_PATH} sha256={digest}")
    summary = json.loads(run1)
    print(
        f"scenarios={summary['total_scenarios']} exact={summary['airlock_exact_matches']} "
        f"airlock_false_admits={summary['airlock_false_admits']} airlock_false_refusals={summary['airlock_false_refusals']} "
        f"baseline_false_admits={summary['baseline_false_admits']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
