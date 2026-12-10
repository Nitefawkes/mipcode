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
   - *Done (Sprint #5):* Solidity storage-layout spacer/byte-length exclusions (`state_sink_review`), lifecycle `onlyInitialized` exclusion, `isAuthorized` / `signature auth` sender-keyed exemptions, uninitialized record creation (`== 0`), and field-sensitive disjoint-struct state-sync dependency analysis (`sibling_guard_asymmetry`); shared vendored/flattened/test-harness exclusions (`dependencies/`, `py_modules/`, `solidity-flatten/`, `*_flat.sol`, `*Test.sol`/`*Tests.sol`); Python template-expression attribute-read indexing (`_extract_template_attr_loads`) + `external_attr_stores`, positional caller corroboration, and closed intra-class unexercised wrapper suppression.
   - *Done (Sprint #6):* Solidity privileged contract-role auth discrimination (`_has_direct_privileged_role_auth` + `eff_role_auth`) distinguishing role/owner/hooks gates from allowance/signature/local-struct checks across `reentrancy`, `not_paused`, and `helper:*`, broadened `out_param_helper_deps` indexing (`assets[asset_]`) + `eff_param_helper_deps` propagation, and `_is_permissionless_lifecycle_transition`; Python `self.__getattribute__` / `super().__getattribute__` dynamic-read recognition, `_is_unexercised_optional_init_param` suppression when non-dynamic workspace callers exist, and Python `sibling_guard_asymmetry` (`_orm_soft_delete_findings_for_file`, `_post_await_uncaught_recheck_findings`, `_asgi_middleware_url_path_findings`).
   - *Next:* Mission Control UI follow-up (`worker.py` + `mipcode_repo_scan.js` surfacing `confidence` tiers and `"Partial snapshot"` / `"Complete snapshot"` badges in the UI).

2. **Layer 2 — Confidence Tiering & Evidence Scoring**
   - *Done (Sprint #3):* `_collect_param_proofs` + `_format_param_proofs` index keyword call sites and non-secret config files (`.gin`, `.yaml`, `.yml`, `.toml`, `.ini`, `.cfg`, `.json`). Findings corroborated by external callers or configs promote from `confidence="candidate"` to `confidence="high"` with explicit location proof (`configured at ...`, `passed by caller at ...`), and `finding_rank_key` sorts `high` ahead of `candidate`.
   - **Critical Recall Invariant (Learned 2026-12-05):** NEVER suppress `parameter_sink_review` solely because a class inherits from an external base class (`pl.LightningModule` in `RAVE`, `Dataset` in `OfflineRL-Kit` are real verified bugs!). Only abstain on *specific* known dynamic/schema mixins (`dataclasses`, `BaseModel`, `ctypes.Structure`, `__getattr__`).

3. **Layer 3 — Two-Sided Golden Regression Corpus (`tests/test_fixit_precision_loop.py`)**
   - Every Must-Fire positive control must remain at **100% recall** on every sprint.
   - *Done (Sprint #2):* Expanded corpus to **22 cases (`13` Must-Fire + `9` Must-Not-Fire)** covering every verified TP shape from `fp-ledger.jsonl` (`RAVE`, `pypa/bandersnatch`, `CZ-NIC/pyoidc`, `ultralytics/yolov3`, `across-protocol/contracts`, `yihaosun1124/OfflineRL-Kit`, `jasonacox/tinytuya`, `Azure-Samples/ai-rag-chat-evaluator`), multi-callsite deduplication, and `exactly/protocol` `msg.data` proxy guard.
   - *Done (Sprint #5):* Expanded corpus from `34` to **47 cases (`20` Must-Fire + `27` Must-Not-Fire)** covering `ArduPilot/pymavlink`, `MorphoLike` field-sensitive recall controls, `base/contracts` spacers, `MetaMask` byte-length/batch compliance, `dl-solarity/solidity-lib`, `morpho-org/morpho-blue`, `simonw/datasette` templates, and `lutris/lutris` closed intra-class wrappers.
   - *Done (Sprint #6):* Expanded corpus from `47` to **59 cases (`25` Must-Fire + `34` Must-Not-Fire)** covering `yukinarit/pyserde` (`to_pickle`), `both_only_admin_missing_nonreentrant`, 3 Python `sibling_guard_asymmetry` controls distilled from `xLongLink/longlink`, `whetstoneresearch/doppler` (`graduate` + `StreamableFeesLockerV2.lock`), `yieldnest/yieldnest-vault` (`BaseVault.withdrawAsset` + `BaseVault.mintShares`), `astronomer/astronomer-cosmos` (`__getattribute__`), `cashubtc/nutshell` (`OpenIDClient.__init__`), and `rustfs.py` `except`-handler retry suppression.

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

### Sprint #4 — `2026-12-07` (`fixit/precision-sprint-2026-12-07`)
- **Hypothesis:** Eliminating the top two triggered FP drag clusters on `mipcode_commit=eafffd9fd922` — (1) `override_modifier_review / alt_auth_barrier` (`26` FPs, `260s` in `lukso-network/lsp-smart-contracts`) caused by checking only literal `fn.modifiers` without resolving equivalent inline/helper/conditional caller-auth barriers, and (2) `sibling_guard_asymmetry / intentional_policy_wrapper` (`12` FPs, `215s` across `lukso-network/lsp-smart-contracts`, `base/contracts`, `zerodevapp/kernel-7579-plugins`) caused by loop-delegation guard gaps, `_msgSender()` `\b` regex failure, `onlyEOA`/`tx.origin` misclassified as `caller_auth`, and parameter-bounds/emergency-refutation `helper:*` over-reach — will eliminate all `38` targeted FPs (`475s` triage drag, `43.6%` of active-window FP seconds) while preserving `100%` Must-Fire recall.
- **Changes:**
  - `src/mipdelta/solidity.py`:
    - `_detect_wrapper_and_override_drops`: Classify missing base security modifiers via `_classify_modifier_guard` and check 2-hop unconditional effective guards (`_build_contract_guard_ctx` + `_extract_direct_guards`) plus `_has_conditional_caller_auth_barrier` (`if (msg.sender != owner) { ... }` enforcing `require`/`revert`, nested caller-auth checks, or workspace-resolved verifying helpers such as `LSP20CallVerification._verifyCall`) before flagging `override_modifier_review`.
    - `_USER_SCOPED_RE`: Fixed trailing `\b` after `_msgSender()` (`(?:msg\.sender\b|_msgSender\s*\(\s*\))`) so `_burn(_msgSender(), value)` and `_msgSender()` mappings are properly recognized as caller-scoped.
    - `_IGNORED_GUARD_MODIFIERS` & `_is_caller_auth_cond`: Excluded EOA-only caller-shape checks (`onlyEOA`, `eoaOnly`, `noContract`, `notContract`, and `msg.sender == tx.origin`) from role-based `caller_auth`.
    - `_detect_sibling_guard_asymmetry`: Added `_delegated_helpers_enforce_guard` (exempts loop/branch wrapper functions that have no direct surface/external-call touch and delegate solely to internal helpers enforcing the guard), parameter-scoped `helper:*` compatibility checks (`_params_compatible`) so index-bounds helpers (`intermediateOutputRootsCount()`) do not fire on index-free functions like `resolve()`/`verifyProposalProof()`, and `_CUSTOM_GATE_EXEMPT_RE` (`nullify`/`invalidate`/`halt`/`circuitbreak`) for contract-specific `helper:*` preconditions.
  - `tests/test_fixit_precision_loop.py`: Expanded golden corpus from `22` to **34 cases** (`16` Must-Fire + `18` Must-Not-Fire), adding 3 positive controls (`HybridVault.withdraw` dropping `nonReentrant` while keeping `caller_auth`, `WeakOverride.setConfig` no-op `if (msg.sender != owner)` without revert, and `MixedBatchVault.withdrawBatch` with direct unguarded external call) and 9 Must-Not-Fire FP controls distilled from `eafffd9fd922`.
- **Verification & Scorecard:** Full `pytest` suite `679 passed, 52 skipped`; scorecard recorded in `D:/Projects/sprite-dashboard/data/work_documents/mipcode-daily/fixit-sprints/2026-12-07/scorecard.json` (`16/16` = `100.0%` Must-Fire recall retained, `9/9` new Must-Not-Fire FP controls eliminated from `9/18 -> 0/18`, `mutation_controls.all_passed=true` across 65,536 inputs, `shadow_rules`: `609` groups / `346` ledger rows / `624` unevaluated).
- **Status & Next Priorities:** Committed on `fixit/precision-sprint-2026-12-07`; stopped at operator review/merge gate. Next: (1) address #3 triggered cluster `state_sink_review / other` (`28` FPs, `140s` from `@custom:spacer` upgradeable proxy storage layout spacers in `base/contracts`), (2) address `sibling_guard_asymmetry / alt_auth_barrier` (`7` FPs, `165s`), and (3) Mission Control `worker.py` + `mipcode_repo_scan.js` confidence/coverage badge promotion.

### Sprint #5 — `2026-12-08` (`fixit/precision-sprint-2026-12-08`)
- **Hypothesis:** Turning the `2026-12-07` and `2026-12-08` daily scan R&D takeaways into general semantic primitives — (1) suppressing `@custom:spacer` / `spacer_*` upgradeable proxy storage layout spacers (`state_sink_review / other`, 28-FP triggered cluster) and read-sibling `_LENGTH`/`_SIZE` byte-layout constants, (2) fixing `onlyInitialized` lifecycle modifiers, `isAuthorized` / `signature auth` sender-keyed mappings, uninitialized `create*` (`== 0`) entrypoints, and field-sensitive disjoint-struct state-sync analysis (while catching missing field-level syncs like `createLoan` and `_isHealthy` reads), (3) excluding `dependencies/`, `py_modules/`, `solidity-flatten/`, `*_flat.sol`, and `*Test.sol`/`*Tests.sol`, and (4) adding Jinja2/HTML template expression attribute-read indexing, `external_attr_stores`, positional caller corroboration, and closed intra-class unexercised wrapper suppression — will eliminate all `2026-12-08` FP clusters and `base/contracts` spacers while lifting Must-Fire recall (`19/20 -> 20/20`) on struct-field sync bugs.
- **Changes:**
  - `src/mipdelta/solidity.py`: Added `spacer` and `@custom:(?:spacer|legacy|oz-renamed-from)` exclusions + `_LENGTH`/`_SIZE` in `_BITMASK_CONST_RE`; expanded `_SOL_EXCLUDED_DIRS` and `_flat.sol` exclusions; added `onlyInitialized`/`onlyUninitialized`/`onlyNotInitialized` to `_IGNORED_GUARD_MODIFIERS` and guarded the `only[A-Z_]` fallback in `_classify_modifier_guard` with `mdef is None`; added `isAuthorized`/`operatorApprovals`/etc. to `_USER_SCOPED_RE` and sender-keyed vs `signature auth` peer exemption; added `_extract_mutated_struct_fields`, `_strip_inline_existence_guards`, `_reachable_internal_fns`, record-creation `== 0` exemption, field-sensitive disjoint-struct sync exemption, and field-level inline sync coverage verification.
  - `src/mipdelta/model.py` & `src/mipdelta/facts.py`: Added `external_attr_stores` (including external `setattr(..., "lit", ...)`).
  - `src/mipdelta/delta.py` & `src/mipdelta/cli.py`: Added `dependencies`, `py_modules`, `site-packages` to `_VENDORED_DIRS` and `*Test.sol`/`*Tests.sol`/`Test.sol` to `_is_test_path`; added `_extract_template_attr_loads` (`{{ ... }}`/`{% ... %}`/`${...}`) and secret-safe `_load_template_files` + `template_files_scanned` coverage metadata; added positional caller corroboration in `_collect_param_proofs` and `_is_closed_intraclass_unexercised_wrapper_param` in `_cold_wrapper_findings`.
  - `tests/test_fixit_precision_loop.py`: Expanded golden corpus from `34` to **47 cases** (`20` Must-Fire + `27` Must-Not-Fire) plus 3 unit tests covering template CSS isolation, positional caller `confidence="high"`, and vendored/flattened/test-harness exclusions.
- **Verification & Scorecard:** Full `pytest` suite `682 passed, 52 skipped`; real-contract replay eliminated all `8/8` Solidity FPs across `MetaMask/delegation-framework`, `dl-solarity/solidity-lib`, and `morpho-org/morpho-blue` while preserving the `ArduPilot/pymavlink` TP (`mavextra.distance_two`); scorecard recorded in `D:/Projects/sprite-dashboard/data/work_documents/mipcode-daily/fixit-sprints/2026-12-08/scorecard.json` (`20/20` = `100.0%` Must-Fire recall vs `19/20` on `main`, `16/27 -> 0/27` Must-Not-Fire FPs fired, `mutation_controls.all_passed=true`, `918` shadow groups).
- **Status & Next Priorities:** Committed on `fixit/precision-sprint-2026-12-08`; stopped cleanly at operator review/merge gate. Next: merge `fixit/precision-sprint-2026-12-07` + `fixit/precision-sprint-2026-12-08` to `main`, rebuild/bump the pinned Mission Control Docker worker image (`ailchemy-mipcode-worker`), and surface `confidence` + `coverage.badge` in Mission Control UI (`worker.py` + `mipcode_repo_scan.js`).

### Sprint #6 — `2026-12-09` (`fixit/precision-sprint-2026-12-09`)
- **Hypothesis:** Distilling the `2026-12-09` daily precision findings and the `xLongLink/longlink` comprehensive audit into general AST/structural rules — (1) distinguishing privileged role/owner/hooks caller-auth barriers from allowance/signature/local-struct checks, propagating helper parameter dependencies, and exempting status-guarded permissionless lifecycle transitions in Solidity, (2) recognizing `self.__getattribute__` dynamic reads and suppressing unexercised optional `__init__` params when non-dynamic workspace callers exist, and (3) adding Python `sibling_guard_asymmetry` coverage for same-module ORM soft-delete omissions, post-`await` uncaught validator re-checks (excluding `except` handlers and safe container accessors), and ASGI `request.url.path` gating — will eliminate all `2026-12-09` FPs (`doppler`, `yieldnest`, `cosmos`, `nutshell`), preserve `pyserde`, and surface all 3 targeted `longlink` bug classes without noise.
- **Changes:**
  - `src/mipdelta/solidity.py`: Added `_has_direct_privileged_role_auth`, `eff_role_auth` and `eff_param_helper_deps` propagation in `_detect_sibling_guard_asymmetry`, broadened `out_param_helper_deps` in `_extract_direct_guards` for subscript/argument parameter bindings (`assets[asset_]`), added `_is_permissionless_lifecycle_transition` (`caller_auth`), and applied `_exempt_by_privileged_role_vs_user_peers` to `reentrancy`, `not_paused`, and `helper:*`.
  - `src/mipdelta/delta.py`: Extended `_class_has_dynamic_self_attr_read` for `__getattribute__`; added `_collect_calls_by_callee` + `_is_unexercised_optional_init_param` in `_cold_dead_store_findings`; added `_cold_python_sibling_guard_findings` (`_orm_soft_delete_findings_for_file`, `_post_await_uncaught_recheck_findings`, `_asgi_middleware_url_path_findings`) wired into `audit_index`.
  - `tests/test_fixit_precision_loop.py`: Expanded golden corpus from `47` to **59 cases** (`25` Must-Fire + `34` Must-Not-Fire) plus 3 Sprint #6 unit tests.
- **Verification & Scorecard:** Full `pytest` suite `685 passed, 52 skipped`; pinned `2026-12-09` replay eliminated FPs across `doppler` (`0`), `yieldnest` (`0`), `cosmos` (`0`), and `nutshell` (`0`) while preserving `yukinarit/pyserde` (`to_pickle`); full `xLongLink/longlink` (`319` files) replay yielded the exact 4 findings (`update_member_role` at `organizations.py:488`, `complete_oauth_login` at `routes/v1/auth.py:116`, `IdentityMiddleware.__call__` at `identity.py:66,76`) with `0` FPs on `rustfs.py` or `proxy.py`; scorecard recorded in `D:/Projects/sprite-dashboard/data/work_documents/mipcode-daily/fixit-sprints/2026-12-09/scorecard.json` (`22/25` = `88.0%` -> **`25/25` = `100.0%`** Must-Fire recall, `5/34 -> 0/34` Must-Not-Fire FPs fired, `mutation_controls.all_passed=true`, `918` shadow groups).
- **Status:** Committed on `fixit/precision-sprint-2026-12-09`; stopped cleanly at operator review/merge gate.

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
- **`v0.7.0` Sprint #4 + #5 Worker Promotion & Live Cutover (`2026-12-10`, `main` @ `21ec08f` / `sprite-dashboard` @ `230c304`):**
  - Fast-forwarded `D:/Projects/mipcode` `main` cleanly from `ca531aa` to `21ec08ff7cb34b0eee2e96d7ce4d8f44e30e6a88`.
  - Built & qualified `ailchemy-mipcode-worker:21ec08ff` (`sha256:6b659f88b43cf1697f82dfa4b4dddab7d826f8ec76e1968b3f72017b295725ba`; `61/61` tests passed across `test_mipcode_scan_runner.py` + `test_mipcode_repo_scan_api.py`), committed pin bump on `D:/Projects/sprite-dashboard` `master` (`230c304`), cut over `Ailchemy-MissionControl` (`mission-control-mipcode-070-20261210-230c304`, PID 16408), verified `status` + `preview`, and updated `daily-mipcode-dual-scan/sidecar.json`.
- **Next UI Enhancement:** Surface per-finding `confidence` tiers and `coverage.badge` (`"Partial snapshot"` / `"Complete snapshot"`) in Mission Control (`control_plane/repo_scan/worker.py` + `static/mipcode_repo_scan.js`).
