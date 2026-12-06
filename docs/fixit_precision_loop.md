# MipCode Fix-It Precision Loop — Living Charter & Sprint Log

**Purpose:** Ensure daily false-positive triage (`daily-mipcode-dual-scan`) feeds directly into sound, verified product improvements (`weekly-mipcode-fixit-sprint`) without losing recall or drifting into repo-specific denylists.

---

## Closed-Loop Architecture

```
Daily Scan (`daily-mipcode-dual-scan`)
  └─ Tags every FP with `fp_root_cause` in `fp-ledger.jsonl`
  └─ Computes rolling precision & triage drag (`fp_count * review_seconds`) per `mipcode_commit`
        │
        ▼ (Weekly Monday 9:00 AM ET or when cluster >= 10 FPs or >= 600s)
Weekly Fix-It Sprint (`weekly-mipcode-fixit-sprint`)
  └─ `mipcode_fixit_harness.py status` reads `fp-ledger.jsonl` + this charter
  └─ Implements semantic fix (never repo/symbol denylists) on `fixit/precision-sprint-YYYY-MM-DD`
  └─ Updates two-sided Golden Corpus (`tests/test_fixit_precision_loop.py`)
  └─ Runs full `pytest` + `mipcode_fixit_harness.py scorecard --baseline-ref main`
        │
        ▼ (Operator Review & Merge Gate)
Brian reviews diff & scorecard -> Merges to `main` -> Bumps pinned worker Docker image
```

---

## Four-Layer Product Integration Roadmap

1. **Layer 1 — Shared Semantic Primitives (`src/mipdelta/`)**
   - *Done (Sprint #1):* Solidity cryptographic signature recovery (`ecrecover` / `ECDSA.recover` / `isValidSignatureNow` + `require`/`revert`) and timelock execution barriers (`executableAt[msg.data]` / `timelocked()` + `block.timestamp`) recognized as `caller_auth` in `_extract_direct_guards`.
   - *Done (Sprint #1):* Python `_cold_dead_store_findings` abstains when `incomplete_coverage=True` (whole-repo unread-attribute claims are unsound when `source_file_limit > 0`).
   - *Done (Sprint #2):* Python `_cold_wrapper_findings` suppresses polymorphic method-family `interface_parity_param` drops (`_is_polymorphic_interface_parity_param`: multi-implementation class hierarchy excluding `__init__` and same-name delegation, where another implementation reads `param`) and deduplicates multi-callsite wrapper emissions per `(caller, target, param)`.
   - *Next:* Layer 2 confidence tiering + Layer 4 partial-snapshot UX badges (`"Partial snapshot (256/N files)"` + config/caller proof lines).

2. **Layer 2 — Confidence Tiering & Evidence Scoring**
   - Distinguish **High-Confidence** `parameter_sink_review` (complete snapshot AND an in-repo caller or config file passes a non-default value, e.g. `acids-ircam/RAVE` `.gin` presets) from **Low-Confidence** dead boilerplate (`OpenDriveLab/WorldEngine`).
   - **Critical Recall Invariant (Learned 2026-12-05):** NEVER suppress `parameter_sink_review` solely because a class inherits from an external base class (`pl.LightningModule` in `RAVE`, `Dataset` in `OfflineRL-Kit` are real verified bugs!). Only abstain on *specific* known dynamic/schema mixins (`dataclasses`, `BaseModel`, `ctypes.Structure`, `__getattr__`).

3. **Layer 3 — Two-Sided Golden Regression Corpus (`tests/test_fixit_precision_loop.py`)**
   - Every Must-Fire positive control must remain at **100% recall** on every sprint.
   - *Done (Sprint #2):* Expanded corpus to **22 cases (`13` Must-Fire + `9` Must-Not-Fire)** covering every verified TP shape from `fp-ledger.jsonl` (`RAVE`, `pypa/bandersnatch`, `CZ-NIC/pyoidc`, `ultralytics/yolov3`, `across-protocol/contracts`, `yihaosun1124/OfflineRL-Kit`, `jasonacox/tinytuya`, `Azure-Samples/ai-rag-chat-evaluator`), multi-callsite deduplication, and `exactly/protocol` `msg.data` proxy guard.

4. **Layer 4 — Product UX & Explainability**
   - Surface `"Partial snapshot (256/N files)"` badges on whole-repo findings whenever `source_file_limit > 0`.
   - Surface config/caller proof lines (e.g., `set in rave/configs/v2_nopqmf.gin:106`) in report evidence.

---

## Sprint Log

### Sprint #1 — `2026-12-05` (`fixit/precision-sprint-2026-12-05`, `120e2e1`)
- **Hypothesis:** Fixing two clean semantic blind spots observed on `mipcode_commit=c11904033132` (`sibling_guard_asymmetry / alt_auth_barrier` in `morpho-org/vault-v2` and truncated Python `parameter_sink_review` under `source_file_limit > 0` in `OpenDriveLab/WorldEngine` and `FalkorDB/Auryn`) will eliminate >50% of current-commit FP drag while keeping 100% recall on `acids-ircam/RAVE`, `pypa/bandersnatch`, and `across-protocol/contracts`.
- **Changes:**
  - `src/mipdelta/solidity.py`: Recognize signature-recovery auth (`_SIG_AUTH_RE` + `_REQUIRE_RE`) and timelock execution barriers (`_TIMELOCK_DATA_RE`/`_TIMELOCK_MOD_RE` + `block.timestamp` + `_REQUIRE_RE`) in `_extract_direct_guards`.
  - `src/mipdelta/delta.py`: Pass `incomplete_coverage` into `_cold_dead_store_findings` and abstain when `incomplete_coverage=True`.
  - `tests/test_fixit_precision_loop.py`: Added 6 Must-Fire positive controls and 5 Must-Not-Fire FP controls.
- **Verification & Scorecard:** Recorded in `D:/Projects/sprite-dashboard/data/work_documents/mipcode-daily/fixit-sprints/2026-12-05/scorecard.json` (and `sprint-brief.md`).

### Sprint #2 — `2026-12-05` (`fixit/precision-sprint-2026-12-05`, `172c9d3`)
- **Hypothesis:** Suppressing polymorphic method-family `interface_parity_param` drops in `_cold_wrapper_findings`, deduplicating multi-callsite wrapper emissions, and locking all remaining verified TP shapes into `tests/test_fixit_precision_loop.py` will eliminate the remaining `vllm-project/humming` + `microsoft/mattergen` FP cluster (`7` FPs, `365s`) on `c11904033132` while preserving `100%` recall across all `13` Must-Fire cases.
- **Changes:**
  - `src/mipdelta/delta.py`: Added `_is_polymorphic_interface_parity_param` (suppresses non-`__init__` polymorphic overrides where `target.name != fn.name` and another implementation in the class family reads `param`) and per-`(fn_path, fn_qualname, target_path, target_qualname, param)` deduplication in `_cold_wrapper_findings`.
  - `tests/test_fixit_precision_loop.py`: Expanded golden corpus to `22` cases (`13` Must-Fire covering all `9` verified TPs + positive controls + deduplication check; `9` Must-Not-Fire covering `alt_auth_barrier`, `snapshot_truncation`, `interface_parity_param`, and `inline_assembly_or_delegatecall`).
- **Verification & Scorecard:** Full suite `530 passed, 2 skipped`; scorecard recorded in `D:/Projects/sprite-dashboard/data/work_documents/mipcode-daily/fixit-sprints/2026-12-05-sprint2/scorecard.json` (`13/13` Must-Fire recall, `8/8` Sprint #1+#2 FP controls eliminated; projected `c11904033132` precision `8.33% -> 50.0%`, `20/22` FPs and `800s` triage drag eliminated).
- **Status:** Committed on `fixit/precision-sprint-2026-12-05`; stopped at operator review/merge gate. Next: Layer 2 confidence tiering + Layer 4 partial-snapshot UX badges.
