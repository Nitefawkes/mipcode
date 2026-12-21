# Target 16 G3 Protocol — Prerequisite-Read Airlock (`W3C PROV-DM`)

## Question
In regulated clinical, pharmacovigilance, and legal due-diligence workflows, can an agent or workflow cite an authoritative source document (`prov:wasDerivedFrom`) while acting on a stale revision or omitting a mandatory exception/contraindication clause? And does a fail-closed `PrerequisiteReadAirlock` that separately verifies `prov:used` SHA-256 read receipts over the current document revision and all applicable exception clauses eliminate those failures without false refusals?

## Falsifiable Hypotheses
- **H1 (Citation-Only Baseline Blind Spot):** A baseline enforcing only `prov:wasDerivedFrom` citation presence will falsely admit proposals with (a) missing prerequisite reads, (b) tampered/forged receipts, (c) stale revisions after a new exception clause is added, (d) unread applicable exception clauses, and (e) read-but-omitted exception clauses.
- **H2 (Airlock Soundness & Precision):** `PrerequisiteReadAirlock` will produce `0` false admits across all adversarial scenarios and `0` false refusals across all compliant scenarios (12/12 exact classification).
- **H3 (Deterministic Auditability):** Two independent runs of `measure.py` produce byte-identical `target-16-results.json` digests, and every admitted decision emits a W3C PROV-DM JSON bundle separating `prov:wasDerivedFrom` from `prov:used`.

## Non-Claims / Scope Boundaries
This is a **G3 synthetic controlled study**. It does **not** claim clinical, regulatory, legal, or cryptographic HSM certification, nor production deployment against live EHR/Veeva/iManage repositories.
