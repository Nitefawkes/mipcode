# Target 16 — `W3C PROV-DM` Prerequisite-Read Airlock (`G2 → G3`)

Synthetic controlled study demonstrating how separating **derivation lineage** (`prov:wasDerivedFrom` — citations a proposal references) from **prerequisite-read custody** (`prov:used` — verified SHA-256 read receipts covering the current revision and every applicable exception/contraindication clause) closes silent omission and stale-annex failure modes in regulated clinical/pharmacovigilance and legal due-diligence workflows.

## Files
- `protocol.md`: Pre-registered hypotheses, scenario design, refusal taxonomy, and non-claims.
- `airlock.py`: Pure-stdlib `PrerequisiteReadAirlock` and weakened `CitationOnlyBaseline` control.
- `measure.py`: Deterministic 12-scenario evaluation harness verifying byte-identical repeatability across two runs and writing `target-16-results.json`.
- `test_prereq_read.py`: Unit tests covering clean admits, all 5 fail-closed refusal reasons, tampered receipts, PROV-DM bundle separation, and repeatability.
