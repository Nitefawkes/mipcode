# MipCode Detector Inventory & Empirical ROI Matrix

**Revision:** `main` (`v0.7.3`, verified against the 67-commit OSS calibration corpus at `89dc921` and the 95-case Golden Corpus: `40/40` Must-Fire, `0/55` Must-Not-Fire)

This matrix catalogs every active default detector, opt-in detector, and contract-first comparator in `src/mipdelta/`, its runtime prerequisites, and its measured precision/recall evidence.

---

## 1. Python Guard & Cold-Audit Detectors (`src/mipdelta/delta.py`)

| Detector | Default Mode | Runtime Deps | Empirical Evidence & ROI |
| :--- | :--- | :--- | :--- |
| `required_keyword_missing` | Diff (`--check-git`, `--check-merge`) | Zero (stdlib) | Core Guard Mode check (`0 B` on local edits, `122 B` advisory on contract breaks). Zero silent-control FPs (`0/30`). |
| `call_signature_review` | Diff | Zero (stdlib) | Flags incompatible positional/keyword/async signature changes at resolved call sites (`--run-pytest` lifts dynamic dispatch recall `40% → 90%`). |
| `removed_callable_review` | Diff | Zero (stdlib) | Flags surviving callers of removed definitions unless rebound in scope. |
| `delegating_wrapper_review` | Diff & Cold (`--audit-repo`) | Zero (stdlib) | Highest OSS bug yield (`httpx#3023`, `rich#3301`, `trogon#131`, `pyoidc#915`, `bandersnatch#2425`, `pyserde`, `tinytuya`, `yolov3`, `kcli#914`). `89dc921` 67-commit replay retains **`92/92`** known omissions (`13/13` commits, `0/30` silent controls); `40/40` Golden Must-Fire, `0/55` Must-Not-Fire; Sprint #8 adds `del <param>`, missing-param guard, leaf-ignoring narrowing, and unexercised internal wrapper suppression. |
| `parameter_sink_review` | Diff & Cold (`--audit-repo`) | Zero (stdlib) | Catches unread new parameters and dead `self.<param>` stores (`chonkie#691`, `ai-rag-chat-evaluator#192`, `RAVE`, `OfflineRL-Kit`). Abstains on `incomplete_coverage=True`, Jinja2 template reads, `ctypes`, descriptors, dynamic `__getattribute__`, and (Sprint #8) cross-file `.__dict__`/`vars(...)` reflection, pure data-export containers, and unreferenced classes. |
| `override_signature_review` | Diff & Cold (`--audit-repo`) | Zero (stdlib) | Flags hard parameter-kind conflicts and missing base parameters in subclass overrides (`NotImplementedError` stubs suppressed). |
| `optional_keyword_contract` | Diff | Zero (stdlib) | Flags dropped/incompatible optional keyword contracts across files. |
| `exception_contract_review` | Diff | Zero (stdlib) | Compares newly raised exceptions against narrow `try`/`except` handlers up to 1 unguarded caller. |
| `return_contract_review` | Diff | Zero (stdlib) | Flags return-contract shifts (`None`/type shape) at consuming call sites. |
| `sibling_guard_asymmetry` (Python) | Cold (`--audit-repo`) | Zero (stdlib) | Sprint #6 + #8: ORM soft-delete omissions, post-`await` uncaught rechecks (with Sprint #8 container mutators/monotonic/logging safe accessors, `model_dump`/`dict` `json.dumps` suppression, and single-retry tail fallback suppression), ASGI `request.url.path` gating (`4` exact catches across `319` files on `xLongLink/longlink`, `0` FPs on `doppler`/`yieldnest`/`cosmos`/`nutshell`/`repobrain`/`authlib`). |
| `parameter_truthiness_review` | **Opt-in (`--enable`)** | Zero (stdlib) | **Target 10 closed (`Dec 13–20`, `60` pairs, `finished=true, gate=true`):** `1/60` silent candidate (`0/1` verified on `panxxpan/tela-h3-studio`, `completion_notify.py:188`). Kept opt-in/parked. |
| `callback_binding_review` | **Opt-in (`--enable`)** | Zero (stdlib) | **Target 10 closed (`Dec 13–20`, `60` pairs, `finished=true, gate=true`):** `1/60` silent candidate (`0/1` verified on `panxxpan/tela-h3-studio`, `comfy_llm.py:1242`). Kept opt-in/parked. |
| `state_field_review` | **Opt-in (`--enable`, Archived)** | Zero (stdlib) | **Target 10 closed (`Dec 13–20`, `60` pairs, `finished=true, gate=true`):** **`archive_zero_hits`** (`0/60`, `41` evaluated / `19` partial). Legacy key retained only for replay compatibility. |

---

## 2. Smart-Contract & Polyglot Structural Detectors

| Module / Mode | Detectors | Runtime Deps | Empirical Evidence & ROI |
| :--- | :--- | :--- | :--- |
| `solidity.py` (`--audit-solidity`) | `try_catch_sink_review`, `state_sink_review`, `parameter_sink_review`, `delegating_wrapper_review`, `override_modifier_review`, `sibling_guard_asymmetry`, `vault_rounding_asymmetry` | Zero (no `solc`) | `8/8` (`100%`) silent on untouched DeFi holdout (`448` `.sol` files in `1.25 s`); `0` `vault_rounding_asymmetry` FPs across OZ, Solmate, Euler EVK, Yearn; caught OZ `#276`/`#277` (+ adjacent `#321`), `Strata-Markets#20`. Covered by `95`-case Golden Corpus (`40/40` Must-Fire, `0/55` Must-Not-Fire) + `9/9` Target 15 policy controls. Sprint #8 adds `Permit2`, `staticcall`, 1-hop `msg.sender` aliases, time-liveness maturity, `onlyunpauser`, `executeSync*` exemptions, and `wake`/`weird`/`example` exclusions. |
| `solidity_fork.py` (`--fork-diff`) & `analyze_solidity_delta` | `fork_dropped_guard`, `fork_dropped_sync`, `fork_sync_order_shift`, `fork_rounding_shift`, `fork_safety_param_weakened` | Zero (no `solc`) | `1` exact catch across `100` matched functions (`aave-v3-core` vs. ZeroLend, `846 ms`); `1/1` rename-resilient catch on Uniswap v4 `CustomHook`; `0` findings on untouched `Uniswap/v3-core` vs. `pancake-v3` (`58`), `prestwich/v4-core` (`50`), and `joshieDo/v3-core` (`115`). **Track R2:** `analyze_solidity_delta` now combines `analyze_solidity_fork_diff` invariant regressions with snapshot diffing (`morpho-vault-v2` `56`-file delta `0` FPs; `base/contracts` vs. `optimism` surfaced real `initialize` hardening & `ETH_LOCKBOX` feature divergence). |
| `anchor.py` (`--audit-anchor`) | `anchor_sibling_constraint_asymmetry`, `anchor_unchecked_account_asymmetry` | Zero | `0` parse errors across `~254k` PLOC (`anchor`, `klend`, `gmx-solana`, `raydium-clmm`, `marinade`, `jito`); `0.65 / 10k` PLOC on `gmx-solana` while catching `WithdrawFromTreasuryVault`. Sprint #8 adds `_is_annotated_nested_helper` for embedded composite sub-structs. |
| `rust_audit.py` (`--audit-rust`) | `rust_trait_delegation_omission`, `rust_unused_builder_option`, `rust_option_match_omission`, `rust_default_input_delegation` | `[ast]` (`tree-sitter-rust`) | Byte-offset line safety (`tree-sitter 0.26.0`); `alloy` (`435` files) cut `23 → 1` (`-95.7%` FPs), `tower` (`133` files) `0` FPs. |

---

## 3. Contract-First Comparators & Execution Evidence (`v0.7.0`–`v0.7.2`)

| Module / Flag | Checks / Artifacts | Deps / Gate | Empirical Evidence & ROI |
| :--- | :--- | :--- | :--- |
| `api_contract.py` (`--python-nested` & `--check-openapi`) | Exported OpenAPI $\leftrightarrow$ FastAPI runtime comparator + **Track R3** zero-boot static AST route comparator (`load_openapi_document`, `extract_python_route_handlers`, `compare_openapi_to_python_sources`) | `[api]` / Zero · **`G6`** | Runtime bound `92/92` registered routes (`TiTiler` `81`, `4` confirmed discrepancies including `3` HTTP 422 bugs). **Track R3 (Dec 21):** Zero-boot `--check-openapi` added with abstention on `**kwargs`/`Request`/`Depends`/non-literal prefixes; live cohort discovery & read-only audits verified on `datamodel-code-generator` and `openapi-python-client`. |
| `anchor_policy.py` / `solidity_auth.py` (`--auth-obligations`) | Named signer/role obligation proofs + `authorization_evidence_incomplete` abstention | `[auth-evidence]` · **`G6`** | Generalized to Anchor `impl<'info> Struct::process` + 1-hop delegates: `3/3` positive obligations resolved on `Marinade` (`3/3` withheld + `3/3` negative mutants `unknown`) alongside `Orca`. |
| `abi_roles.py` & `anchor_arguments.py` (`--check-anchor-idl`) | ERC-20 ABI slot order + pinned Anchor IDL $\leftrightarrow$ TS/Rust client `compare_anchor_calls` + **Track R3** `audit_anchor_idl_workspace()` | `[ast]` · **`G5`** | `10/10` ERC-20 `allowance` probes; `238/469` SDK agreements (`0` false alerts); `41/41` seeded swaps; `1,583`-revision mining caught **`11/11`** shape repairs (`7/11` `drift → matches`, `0` post-fix alerts, `0/176` control FPs). **Track R3 (Dec 21):** `--check-anchor-idl` + cohort discovery found 5 live Anchor IDL repos (`clockwork`, `solana-wallets-vue`, `pyth-client-js`, `rainbow`, `yellowstone-shield`); `32/32` tests pass. |
| `foundry_receipts.py` (`--qualify-foundry`) & `qualification.py` | Deployment-bound Forge trace attribution (`edges`, `caller_substituted` `callee`, `CREATE`/`CREATE2`, reverted-scope rollback, `predeployed_addresses`, `discover_forge_artifacts`) wired via `qualify_with_foundry_trace()` | Zero · **`G6` / `G4→G6`** | `Vectorized/Solady` holdout beat selector-only `28/30` vs. `0/30` on shared-selector edges (`20/20` `balanceOf`), `42/42` Solady & `43/43` Solmate target attribution. **Track R2:** End-to-end offline `forge 1.8.1` + `Solc 0.8.28` CLI & `foundry-qualify` proof verified `state="verified_execution"`, `holds=[]`, `caller_substituted` `vm.prank` attribution, and distinct negative-control trace digest. |
| `review.py` (`micro_triage_batch`) & `delta.py` (`--min-confidence`) | **Track R1** bounded cold-audit Stage-2 micro-triage (`<=12` snippets, `<=18k` chars, fail-open per item, `fp_root_cause_hint` taxonomy) + **Track R4** Two-Tier Confidence Calibration (`--min-confidence {candidate,high}`) | Zero · **Production** | **Track R4 (Dec 21):** Demoted 7 cold single-snapshot Solidity rules from `high` → `candidate` after live `confidence-calibration` flagged `solidity/sibling_guard_asymmetry/high` at `0/19` (`885s` drag), keeping `vault_rounding_asymmetry` and `fork_*` at `high`. **Track R1 (Dec 21, migrated to Gemini/OpenAI Dec 22):** `14/14` unit tests + `micro-triage` sidecar Phase 2 wiring; pure `urllib` backends for `GEMINI_API_KEY`/`GOOGLE_API_KEY` (`gemini-2.5-flash`) and `OPENAI_API_KEY` (`gpt-4.1-mini`), fail-open when keys are unset. |

---

## 4. Historical 67-Commit Replay Check (`89dc921` vs. Prior Revisions)

Replayed against the 67 pinned OSS commits (`10` repositories, previously used calibration cohort; `untouched_holdout_commits_scored = 0`):

| Revision | Silent Controls (`30`) | Real Omission Commits (`13`) | Real Omission Findings (`92`) | `false_report` Sites | Regression? |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `dfb9674` (parent) | `0/30` | `13/13` | `92/92` | `32` | No |
| `9318cf7` (rejected prototype) | `0/30` | `11/13` | `87/92` | `21` | **Yes (`-5` Rich omissions)** |
| `05e6e42` (corrective follow-up) | `0/30` | `13/13` | `92/92` | `32` | No |
| `c119040` (`v0.6.8`) | `0/30` | `13/13` | `92/92` | `32` | No |
| **`89dc921` (`v0.7.2+ main`)** | **`0/30`** | **`13/13`** | **`92/92`** | **`32`** | **No (`0` lost omissions)** |

---

## 5. Explicitly Parked Inference Paths (Keep Closed)

| Parked Direction | Gate | Empirical Reason |
| :--- | :---: | :--- |
| Historical `9318cf7` def-use promotion | Rejected | `05e6e42` already merged on `main`; `9318cf7` loses `5` Rich omissions & fails `2/6` branch-forwarding cases (`main` passes `6/6`). |
| Dynamic TS option inference (Target 02) | `G3` | `0/6` across 4 consecutive fresh cohorts. |
| Codec / duplicate args / safety param weighting (Targets 04 & 05) | `G3` | `0` candidate alerts across `21` libraries (`2,915` files); `1/6` historical replay. |
| Pure-static cross-file FastAPI mounts & middleware (Target 07 extension) | `G3` | `16/1,385` external routes (`2/207` Dispatch); `0/4` actionable alerts due to middleware path consumption. |
| Kustomize sibling-overlay consensus (Target 08) | `G3` | `8` FPs on intentional overlay splits; `0/1` actionable on 8 fresh repos (`Helm`-generated `all.yaml`). |
| Peer-surprise ranker & threshold bisection (Targets 09 & 11) | `G3` | `0 s` FP drag saved on `402`-row holdout; bisection lost `pyserde` recall and missed `50%` drag gate. |
| Automatic agent advisory injection & static setting chains (Target 13) | `G3` (`G5` harness) | Blinded localization `26/32` assisted vs. `27/32` unaided (`+1.79 s`); external 10-repo setting-chain holdout `0/10`. |
| Target 10 opt-in rules (`state_field_review`, `callback_binding_review`, `parameter_truthiness_review`) | `G5` (closed) | Dec 13–20 frozen study (`60` pairs, `finished=true, gate=true`): `state_field_review` archived (`archive_zero_hits`, `0/60`); `callback_binding_review` & `parameter_truthiness_review` parked opt-in (`1/60`, `0/1` verified each on `panxxpan/tela-h3-studio`). `api_path_binding` stayed `0/60` unevaluated (no OpenAPI artifacts supplied — coverage gap, not precision failure). |
