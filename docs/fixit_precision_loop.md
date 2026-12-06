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
   - *Next:* Python ABC/base-override `interface_parity_param` suppression when `delegating_wrapper_review` flags a subclass whose override keeps a base signature parameter that domain batching/semantics omits (`vllm-project/humming`, `microsoft/mattergen`).
   - *Next:* Solidity `inline_assembly_or_delegatecall` awareness for `msg.data` proxy/extension forwarding (`exactly/protocol`).

2. **Layer 2 — Confidence Tiering & Evidence Scoring**
   - Distinguish **High-Confidence** `parameter_sink_review` (complete snapshot AND an in-repo caller or config file passes a non-default value, e.g. `acids-ircam/RAVE` `.gin` presets) from **Low-Confidence** dead boilerplate (`OpenDriveLab/WorldEngine`).
   - **Critical Recall Invariant (Learned 2026-12-05):** NEVER suppress `parameter_sink_review` solely because a class inherits from an external base class (`pl.LightningModule` in `RAVE`, `Dataset` in `OfflineRL-Kit` are real verified bugs!). Only abstain on *specific* known dynamic/schema mixins (`dataclasses`, `BaseModel`, `ctypes.Structure`, `__getattr__`).

3. **Layer 3 — Two-Sided Golden Regression Corpus (`tests/test_fixit_precision_loop.py`)**
   - Every Must-Fire positive control must remain at **100% recall** on every sprint.
   - Expand verified TP fixtures with pinned snippets from `fp-ledger.jsonl` (`CZ-NIC/pyoidc`, `ultralytics/yolov3`, `yihaosun1124/OfflineRL-Kit`, `jasonacox/tinytuya`, `Azure-Samples/ai-rag-chat-evaluator`).

4. **Layer 4 — Product UX & Explainability**
   - Surface `"Partial snapshot (256/N files)"` badges on whole-repo findings whenever `source_file_limit > 0`.
   - Surface config/caller proof lines (e.g., `set in rave/configs/v2_nopqmf.gin:106`) in report evidence.

---

## Sprint Log

### Sprint #1 — `2026-12-05` (`fixit/precision-sprint-2026-12-05`)
- **Hypothesis:** Fixing two clean semantic blind spots observed on `mipcode_commit=c11904033132` (`sibling_guard_asymmetry / alt_auth_barrier` in `morpho-org/vault-v2` and truncated Python `parameter_sink_review` under `source_file_limit > 0` in `OpenDriveLab/WorldEngine` and `FalkorDB/Auryn`) will eliminate >50% of current-commit FP drag while keeping 100% recall on `acids-ircam/RAVE`, `pypa/bandersnatch`, and `across-protocol/contracts`.
- **Changes:**
  - `src/mipdelta/solidity.py`: Recognize signature-recovery auth (`_SIG_AUTH_RE` + `_REQUIRE_RE`) and timelock execution barriers (`_TIMELOCK_DATA_RE`/`_TIMELOCK_MOD_RE` + `block.timestamp` + `_REQUIRE_RE`) in `_extract_direct_guards`.
  - `src/mipdelta/delta.py`: Pass `incomplete_coverage` into `_cold_dead_store_findings` and abstain when `incomplete_coverage=True`.
  - `tests/test_fixit_precision_loop.py`: Added 6 Must-Fire positive controls and 5 Must-Not-Fire FP controls.
- **Verification & Scorecard:** Recorded in `D:/Projects/sprite-dashboard/data/work_documents/mipcode-daily/fixit-sprints/2026-12-05/scorecard.json` (and `sprint-brief.md`).
- **Status:** Committed on `fixit/precision-sprint-2026-12-05`; stopped at operator review/merge gate.
