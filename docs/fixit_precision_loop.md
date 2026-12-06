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
   - *Next:* Mission Control worker & UI integration (`worker.py` forwarding `confidence` + config snapshot files + `mipcode_repo_scan.js` rendering `"Partial snapshot"` / `"High confidence"` badges after Docker worker image promotion).

2. **Layer 2 — Confidence Tiering & Evidence Scoring**
   - *Done (Sprint #3):* `_collect_param_proofs` + `_format_param_proofs` index keyword call sites and non-secret config files (`.gin`, `.yaml`, `.yml`, `.toml`, `.ini`, `.cfg`, `.json`). Findings corroborated by external callers or configs promote from `confidence="candidate"` to `confidence="high"` with explicit location proof (`configured at ...`, `passed by caller at ...`), and `finding_rank_key` sorts `high` ahead of `candidate`.
   - **Critical Recall Invariant (Learned 2026-12-05):** NEVER suppress `parameter_sink_review` solely because a class inherits from an external base class (`pl.LightningModule` in `RAVE`, `Dataset` in `OfflineRL-Kit` are real verified bugs!). Only abstain on *specific* known dynamic/schema mixins (`dataclasses`, `BaseModel`, `ctypes.Structure`, `__getattr__`).

3. **Layer 3 — Two-Sided Golden Regression Corpus (`tests/test_fixit_precision_loop.py`)**
   - Every Must-Fire positive control must remain at **100% recall** on every sprint.
   - *Done (Sprint #2):* Expanded corpus to **22 cases (`13` Must-Fire + `9` Must-Not-Fire)** covering every verified TP shape from `fp-ledger.jsonl` (`RAVE`, `pypa/bandersnatch`, `CZ-NIC/pyoidc`, `ultralytics/yolov3`, `across-protocol/contracts`, `yihaosun1124/OfflineRL-Kit`, `jasonacox/tinytuya`, `Azure-Samples/ai-rag-chat-evaluator`), multi-callsite deduplication, and `exactly/protocol` `msg.data` proxy guard.

4. **Layer 4 — Product UX & Explainability**
   - *Done (Sprint #3):* `mipdelta.cli` emits `"confidence"` in `_finding_json` and `[confidence=...]` in GitHub annotations, loads bounded non-secret config files via `_load_config_files` (strictly skipping `.env` and `*secret*`/`*token*`/`*credential*`/`*password*`/`*private*` filenames), wires `incomplete_coverage=bool(cache.skipped)` into `--audit-repo`, and emits `coverage.partial_snapshot` + `coverage.badge` (`"Complete snapshot (N files)"` vs `"Partial snapshot (M/N files)"`) in `--audit-repo` and `--audit-solidity`.
   - *Next:* Wire `confidence` and `coverage.badge` surfacing into Mission Control (`control_plane/repo_scan/worker.py` + `static/mipcode_repo_scan.js`) when promoting the next worker image.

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

### Sprint #3 — `2026-12-05` (`fixit/precision-sprint-2026-12-05`)
- **Hypothesis:** Surfacing caller/config corroboration (`"high"` vs `"candidate"`) and snapshot coverage badges directly in `mipdelta` findings and CLI output makes verified bugs like `acids-ircam/RAVE` (`audio_monitor_epochs = 10` in `.gin` + caller) immediately distinguishable and prioritizes high-signal leads before uncorroborated candidates.
- **Changes:**
  - `src/mipdelta/delta.py`: Added `_collect_param_proofs`, `_format_param_proofs`, `config_files` parameter on `audit_index` / `audit_workspace`, `"high"` confidence promotion + proof evidence in `_cold_dead_store_findings` / `_cold_wrapper_findings`, and confidence-tier ordering in `finding_rank_key`.
  - `src/mipdelta/cli.py`: Added secret-safe `_load_config_files`, `_snapshot_coverage`, `"confidence"` in `_finding_json` and `_format_github_annotations`, and `coverage.badge` + `incomplete_coverage=bool(cache.skipped)` in `_run_audit_repo` / `_run_audit_solidity`.
  - `tests/test_fixit_precision_loop.py`: Added `rave/configs/v2_nopqmf.gin` config proof to `tp_rave_audio_monitor_epochs`, plus Layer 2 confidence/ranking and Layer 4 CLI/secret-exclusion/coverage-badge tests.
- **Verification & Scorecard:** Targeted CLI/delta/golden tests `51 passed`; full suite + scorecard in `D:/Projects/sprite-dashboard/data/work_documents/mipcode-daily/fixit-sprints/2026-12-05-sprint3/scorecard.json`.
- **Status:** Committed on `fixit/precision-sprint-2026-12-05`; stopped at operator review/merge gate before Mission Control worker/UI promotion.

---

## Release & Integration Milestone Log (`2026-12-06`)

- **`v0.6.9` Merge & Docker Worker Promotion (`eafffd9` / `sprite-dashboard` @ `7e4ea47`):**
  - Merged `fixit/precision-sprint-2026-12-05` + Target 06 parser coverage (Vyper, Cairo, Aptos Move, file-scoped Sui Move 2024, SQLite cache-rebuild fix) into local `main` (`eafffd9`).
  - Built & qualified `ailchemy-mipcode-worker:eafffd9f` (`sha256:a7ce9b129780f930e4a37172741d022246de9c3a1be070abd4d84d0d3300ba6e`; `57/57` runner & API tests passed) and activated its preflight check in `daily-mipcode-dual-scan/sidecar.json`.
- **`v0.7.0` Phase 2 Integration (`e4af202`):**
  - Promoted Target 07 (`mipdelta.api_contract` + `--python-nested` in `semantic_lod.compiler`), Target 12 (`--auth-obligations` / `auth_evidence.py` with byte-offset line safety + `anchor_policy.py` + `solc_authorization.py`), Target 01 (`abi_roles.py`, `consumer_drift.py`), Target 03 (`foundry_receipts.py` wired into `qualification.py`), Target 10 (`precision_shadow.py` + daily `--shadow-dir` telemetry -> `shadow-observations.sqlite3`), and Target 15 (`precision_controls.py` exhaustive 65,536-input oracle gating weekly scorecards). Full suite passed (`675 passed, 52 skipped`).
- **Post-`0.7.0` Tooling & CI Follow-ups (`cfa858f` + `0c02118`):**
  - Fixed `rust_audit.py` Windows `tree-sitter 0.26.0` `.point` crashes using byte offsets and harvested Target 02 Path A's 3 Rust option/trait rules (`rust_unused_builder_option`, `rust_option_match_omission`, `rust_default_input_delegation`).
  - Upgraded `action.yml` with `audit-rust`, `--auth-obligations`, and Target 21 non-blocking JSON telemetry outputs (`status`, `findings-count`, `parse-error-count`, `wall-ms`, `telemetry-path`).
- **Next UI Enhancement:** Surface per-finding `confidence` tiers and `coverage.badge` (`"Partial snapshot"` / `"Complete snapshot"`) in Mission Control (`control_plane/repo_scan/worker.py` + `static/mipcode_repo_scan.js`) alongside the next Docker worker pin bump.
