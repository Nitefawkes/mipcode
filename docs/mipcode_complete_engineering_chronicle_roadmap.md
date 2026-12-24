# MipCode: Complete Engineering Chronicle, Use Cases, Research Paths & Lessons Learned

**Subject:** End-to-end synthesis of MipCode (`Semantic LOD` $\rightarrow$ `mip-delta` $\rightarrow$ `Ailchemy Context Memory` $\rightarrow$ `coherion-web` Public Ledger $\rightarrow$ `21-Target Research Portfolio, Mission Control Layer 4 & Contract-First v0.7.2`)

**Repository:** `https://github.com/Nitefawkes/mipcode` (`v0.7.3` live on `main` / `origin/main` via Sprint #8 `7cf4ef8`; PyPI `coherion-mipcode` remains `0.7.2` @ `f317ec3` pending explicit release approval; GitHub Marketplace `mipcode-action v1.0.3` @ `ee1cd9f`; `coherion-web` live @ `403cb58`; Mission Control Layer 4 upgrading to `v0.7.3` Python `3.14-slim` worker; preserved research archives on `codex/mipcode-1b-campaign` @ `8d93489`, `codex/contract-qualification` @ `c179e45`, and `codex/anchor-history-072` @ `f978183`; Apache-2.0)

**Public Surfaces:** `coherion.net/mipcode`, `/mipcode/ledger`, `/mipcode/results`, `/mipcode/llms.txt`, and `/mipcode/skill.md`

**Last Updated:** December 21, 2026

## Part 1: Chronological Progression & What Improved at Each Stage

### Phase 1: Dual-Track Genesis & Multi-Resolution Mipmaps (`Semantic LOD` v0.1–v0.4)

* **Core Thesis:** Formulated codebase comprehension for AI agents as progressive, content-addressed level-of-detail mipmapping (`L0` World Topology $\rightarrow$ `L1` Interface & Lifetime Contracts $\rightarrow$ `L2` Component Control-Flow Mechanics $\rightarrow$ `L3` Raw Source Slices) coupled with action-gated semantic page faults (`omitted` + `expand_when`)—acting as DWARF debug symbols for LLMs.

* **Air-Gapped Dual-Track Exploration:**

  * **Codex Clean-Room Track (`D:/Projects/semantic-lod`):** Built Python `stdlib` AST prototypes tested against large real-world repositories (`Platform`: 443 files / 9,658 declarations; `Engine`: 261 files / 3,861 declarations; `Mission Control`: 724 files / 11,830 declarations).

  * **Antigravity Polyglot Track (`semantic-lod-oss`):** Built hybrid Tree-Sitter compilation (Rust, Python, TypeScript/TSX), incremental SQLite caching (`7.4–20.7 ms` rebuilds, `18×–50×` speedup), 3-tier epistemic typing (`EXTRACTED_FACT`, `DECLARED_RULE`, `HEURISTIC_HAZARD`), and stateful Fog-of-War edit gating (`SEMANTIC_PAGE_FAULT_TRIGGERED`, `lod_verify_edit_eligibility`).

* **Improvements Made:**

  * Discovered and measured the **"Small-Scope Tax"**: verbose JSON envelopes, repeated `sym://` URIs, and unresolved-import arrays consumed up to `57%–75%` of wire bytes on small scopes.

  * Integrated Codex's **Compact Module L2 Diet** (`-58.9%` wire reduction, `33,379 B` $\rightarrow$ `13,708 B`), **Qualified Nested Method Indexing** (`Class.method` / `ImplType.method`), and **Cross-File `lod_symbols` with AST Call-Reference Lookup** into v0.4.

### Phase 2: Computer Graphics & Vision Physics (`Semantic LOD` v0.5–v0.5.5)

* **Core Thesis:** Treated codebases as 3D surface geometries rendered under dynamic task lighting rather than flat text dumps.

* **Mechanisms Built:**

  * **BRDF Task-Conditioned Shading (**$I = f_r(\mathbf{L}, \mathbf{V}, \mathbf{N}) \cdot (\mathbf{N} \cdot \mathbf{L})$**):** Illuminated structural coupling normals ($\mathbf{N}$) with task/error vectors ($\mathbf{L}$) and observer state ($\mathbf{V}$), making architectural hazards (`HEURISTIC_HAZARD`) glint to rank #1 regardless of line ordinal (e.g., pulling private helper `_persist_research_result` from ordinal 45/48 of 63 in `research_dispatcher.py` to rank #1 with score `34.462`).

  * **Anisotropic Ray-Slicing (`lod_raycast` / `lod_trace`) & Dual-Layer Tool Consolidation:** Collapsed 6 graphics-named MCP tools into 5 developer-verb primitives (`lod_map`, `lod_symbols`, `lod_zoom(..., focus=...)`, `lod_trace`, `lod_blast_radius`) to eliminate LLM tool-selection hesitation.

  * **Mip-NeRF Conical Frustums, IPE & Blurpool (`v0.5.4`–`v0.5.5`):** Replaced 0-width call rays with Local-Push Personalized PageRank cones (`70%` axial call edges + `30%` radial shared-state edges + Geometry Images extremal-stretch boosting for deep private leaves), Mip-NeRF Eq. 18 blurpool method coalescing for oversized classes, continuous IPE multiscale cuts ($\omega_3, \omega_2, \omega_1$), Session Z-Buffer deduplication, and PowerShell quote-stripping request normalization.

* **Improvements Made:** Built a 3-tier fast feedback funnel (`2s` offline simulator, `4m` canary smoke, deferred full suite) that cut iteration cycles from 3 hours to seconds, pushing `H09–H16` Q&A performance past `search` at `0.7646×` bytes.

### Phase 3: The Astra Ultra Audit & Live Coding Crucible (`T05`–`T58`, Oct 2026)

* **Independent Audit Pivot:** External audit by Astra Ultra established that Q&A prose scores cannot substitute for **live cross-module code-modification benchmarks against a competent `ripgrep` + `read` baseline**, and mandated strict post-serialization UTF-8 wire budgeting (`1,199 B` on a `1,200 B` cap), SHA-256 cryptographic custody, and zero synthetic claims.

* **Iterative Repairs Across Canary Waves:**

  * **Wave 1 (`T05–T08`, Huey):** Exposed `0/4` passive MCP tool adoption and a `5,606 B/turn` tool-schema tax (`1.315×` token inflation on `T08`).

  * **Wave 2 (`T09–T13`, Werkzeug):** Eliminated passive MCP tool schemas (`0 B` schema tax) by injecting a `247–254 B` automatic sideband into existing `read`/`search`/`write` responses; exposed callback/descriptor blindness (`T11-B`).

  * **Obligations & Behavioral Contract Engine (`2dc9a59328`** $\rightarrow$ **`2774231a6e`):** Added symbol-scoped contracts, callback/descriptor indexing, zero-byte local bypass, generic base unwrapping (`Serializer[_T]`), `PARAM_SLOT_SKEW`, and `BINDING_SHIFT`.

  * **Waves 3–4 & Delivery Repairs (`T14–T38`, `c91d824a3e`, `e8cdc4147f`):** Expanded detector taxonomy to 6 cross-file contract checks (`OVERRIDE_MISSING_PARAM`, `OVERRIDE_DEFAULT_DRIFT`, `CALL_REQUIRED_PARAMETER_REVIEW`, `PARAMETER_FLOW_REVIEW`, `CALL_KEYWORD_REVIEW`, `CALLBACK_USE_REVIEW`/`CALLBACK_ORDER_REVIEW`); fixed `E02` declaration labels (`0` false facts) and eradicated `E09` pre-write browse leaks (`880 B` $\rightarrow$ `0 B` footers, `0` global AST builds).

* **Key Lesson From `T39–T58`:** Frontier models armed with native `rg` + `read_file` already hit `87.5%–100%` on local/small-repo tasks, and pre-edit briefs or read/search sidebands either added turn-over-turn prompt-cache tax or suffered from static AST `unknown_receiver` blind spots on dynamic registries/proxies.

### Phase 4: The `mip-delta` Seam-Guard Pivot & Multi-Repo Validation (`v0.6.0`–`v0.6.4`)

* **The Architectural Breakthrough:** Stopped trying to replace `ripgrep` or inject context during navigation. Moved `mip-delta` (zero-dependency pure Python CLI in `src/mipdelta/`) strictly to the **post-`write`, post-`test`, pre-commit, and merge seams** (`--check-git`, `--check-merge`, `--audit-repo`, `--format github`, root `action.yml`, `.pre-commit-hooks.yaml`, and Claude Code `PostToolUse`/`Stop` hooks via `ObligationLedger`).

* **Empirical Evidence & Iterative Hardening:**

  * **14-Task Live Agent Benchmark (`8/14`** $\rightarrow$ **`14/14`):** Adding PEP 669 (`sys.monitoring`) runtime receiver observation (`--run-pytest`, order-independent across write/test cycles) solved dynamic dispatch blind spots and lifted task completion from `8/14` to `14/14`, while an `Arm R` generic-reminder ablation isolated exact cross-file parameter-forwarding omissions (`OSS05`: `NTSerializer.serialize` dropping `base_iri`) where tests pass green and reminders miss.

  * **1,045-Commit OSS Replay & `mypy 2.4.1` Baseline (`8c4b4d1`):** Across 10 unseen Python repos (`1,045` contract-changing commits), `mip-delta` stayed **96.5% silent** (`37` flagged commits; `18/37 = 48.6%` real omissions or review-worthy sites, catching upstream bugs in `httpx#3023`, `Textualize/rich#3301`, `scrapy#7730`, and `paramiko`), whereas `mypy 2.4.1` is **0% by definition** on optional parameter omissions in delegating wrappers and overrides.

  * **Two-Reader Blind Adjudication (`68` sites):** Two blind readers (`64/68` agreement, `4` third-read ties) verified `10` `real_omission` (`14.7%`) + `5` `review_worthy` (`7.4%`) = `15/68` (`22.1%`) actionable sites (`53` `false_report`).

  * **Experiment 1 — Two-Stage Precision Sieve (`N = 67`):** Adding opt-in Stage-2 Haiku micro-triage (`--review`) on only the `37` Stage-1 flagged commits lifted useful precision from `48.6%` to **`92.3%` (`12/13`)** (`100.0%` / `11/11` at `confirm_omission`) with **`0/30` (`0.0%`) false positives** on silent controls for **`$0.0882` total**—beating unguided Haiku diff review (`35.0%` precision, `14/30` silent-control FPs, and missing `httpx#3023` at strict threshold).

  * **Experiment 2 — Audit of `monitoring.py` & `ledger.py` (`491bdda`):** Fixed 5 real-world bugs in `--run-pytest` (`unittest.mock._Call` unhashable crash on `rich`, `PYTHONPATH` shadowing on `mipcode` self-runs, `callee_qualname` + MRO resolution, `code.co_positions()` line disambiguation, `.<locals>.` normalization, and `max_events_per_site=1` default), jumping dynamic recall from `12/30 (40.0%)` $\rightarrow$ **`27/30 (90.0%)`** (`14/15 = 93.3%` on optional wrappers) at `+5.26%` cold / `+14.17%` warm overhead. Audited `ObligationLedger` across 20 multi-commit PRs: falsified the PR-boundary WIP discharge hypothesis (`13.21%` discharge, `0` precision lift over stateless `--base-ref`),Scoped `ledger.py` strictly to hook/push deduplication (`52.68%` re-alert suppression, `0` anchor churn across `19` line shifts), and eliminated `24/24` persistent false positives by excluding vendored paths (`vendor`, `_vendor`, `packages`, `_click`) and Invoke `@task` helpers.

  * **24-Repo Python Cold-Audit Sweep (`22/24` Silent):** Scanned `5,708` files (`77,052` candidate calls, `1,355.3 ms` median): `22/24 (91.7%)` repos emitted `0` findings (including `mipcode` itself after fixing `max_visible_bytes` in `gateway.py`), and Stage 2 confirmed `9/10` (`90%`) findings in `Textualize/rich` (`100%` kept precision for `$0.009854`).

### Phase 5: Solidity Cross-Language Expansion (`v0.6.3`–`v0.6.4`)

* **Zero-Dependency Solidity Contract-Delta Engine (`src/mipdelta/solidity.py`):** Implemented `--audit-solidity` and `--before`/`--after` delta analysis with 5 structural detectors (`try_catch_sink_review`, `state_sink_review`, `parameter_sink_review`, `delegating_wrapper_review`, `override_modifier_review`) requiring zero `solc`, `forge`, or LLM calls.

* **Benchmarks & Live Upstream Verification:**

  * **12-Target Contest/Bounty Corpus (`1,622` `.sol` files, `11,393` functions in `4.50 s`):** `7/12` targets silent; `8` total findings (`7/8 = 87.5%` verified dead state/parameters or cross-chain `try/catch` bug), independently matching OpenZeppelin PR `#276` (`WormholeGatewayAdapter._wormholeChainId`) and PR `#277` (`ERC7786OpenBridge.sendMessage`), and surfacing live upstream issues filed in `oz-community-contracts` (`#277` comment + adjacent `#321` `refundChain` bug) and `Strata-Markets/contracts#20` (`MidasStrategy.withdrawInner`, `IntegrationsLens.decimalsInternal`).

  * **Untouched `v0.6.4` Zero-Shot Holdout (`8` Out-of-Sample DeFi Repos):** Scanned `448` production `.sol` files (`467` contracts, `3,356` functions) in **`1.25 s`** with `solidity.py` frozen at `v0.6.4`: **`7/8` (`87.5%`) silent** (`v4-core`, `permit2`, `morpho-blue`, `metamorpho`, `solmate`, `limit-order-protocol`, `sablier-v2-core`), and the sole `2` flags were genuine upstream-deprecated private storage slots in `OpenZeppelin/openzeppelin-contracts` (`EIP712._nameFallback`, `_versionFallback`).

### Phase 6: Ailchemy Memory & Discovery Qualification + Public Ledger Design (`Nov 16, 2026`)

* **Ailchemy Long-Session Memory (`codex/context-memory-adapter`, `e2a5f60` / `0dcf46a`):**

  * Tested actual `Semantic LOD` IPE vs. `Pinned Lexical` retrieval vs. `ContextManager` across 48 real compression events (`12` sessions) at matched UTF-8 byte budgets (`64,000 B` / `16,000` fallback units).

  * **Verdict:** **Retired Native IPE** for literal-source memory (`Pinned Lexical` matched IPE at `93.06%` final anchor recall and `100%` critical pin retention while exposing `+0.80 pp` more source with zero framing complexity, crushing legacy truncation's `37.50%` anchor / `33.33%` pin retention).

  * Hardened `ContextMemoryStore` in real Redis with `5,500 B` packing (`7,871 B` actual / `7,981 B` reserved full JSON-RPC `turn/start` frames inside the `8,192 B` transport limit), `WATCH`-fenced single-writer leases, shared **8-retained-session** admission control, refusal latching, and persistent Redis caps (`512 MiB` `maxmemory`, `1.5 GiB` container RAM, `noeviction`, `appendfsync always`), passing `12/12` offline replays, `12/12` live shadow dispatches, and container restart survival (`3/3` reservations + `66/66` records intact).

* **Ailchemy Discovery & Blinded Reader Trial:** Full two-hop BRDF lifted offline hidden-target recall to `66.67% (8/12)` vs. `50.00%` graph and `16.67%` lexical, but a 16-prompt blinded Codex reader trial showed only `+0.875` points overall (`+3.00` on unsupported-premise checks, `-1.25` on ordinary investigations due to lexical displacement)—keeping BRDF strictly opt-in for research/audit rather than default context.

* **Public Surface (`coherion-web` `/mipcode` & `/mipcode/ledger`):** Designed and verified a static Astro landing page and audit-grade finding ledger backed by schema-validated, leak-scanned, hash-pinned importer scripts (`20` findings across `14` distinct `issue_key` sites, equal visual weight for `false_report` rows, run-level cost attribution, and `adjacent_reports[]` framing for `#321`).

### Phase 7: Distribution, Blind Sherlock Recall, Fork-Diff & Solana/Anchor (`v0.6.5`–`v0.6.6`, Nov 17–25, 2026)

* **PyPI Trusted Publishing & GitHub Marketplace (`338d4d8`, `488842a`, `d709f93`, `5ba42a7`):**

  * Published `coherion-mipcode` via PyPI Trusted Publishing (`pypi-v0.6.4` through `pypi-v0.6.7`) and pinned the root GitHub Marketplace action ([`action.yml`](../action.yml), example pinned to `v1.0.1`).

* **Pre-Registered Blind Sherlock Snapshot-Recall Study (`20841a1` $\rightarrow$ `397923e` / `b2ddcea`):**

  * Evaluated frozen `src/mipdelta` (`3ebdabd`, `--audit-solidity` single-snapshot mode with no diff) across 16 sampled 2024–2025 EVM Sherlock contests containing `156` judged High and Medium findings (`43` High).

  * **Structural Footprint vs. Snapshot Blind Spot:** `17.3%` (`27/156`) were classified in-class (`16.3%` of Highs) and `14.7%` (`23/156`) adjacent (`32.0%` total omission/consistency structure), while `67.9%` (`106/156`) were logic, math, economic, or oracle bugs outside class. Yet frozen snapshot recall on the baseline detectors was **`0/23` in-class** (Wilson 95% CI `0–14.3%`) and `0/16` adjacent, proving baseline snapshot rules alone do not catch paid EVM contest findings.

  * **Decision Rule Output:** Blind `would_catch_with` adjudication ranked **`sibling_guard_asymmetry`** #1 (`18` misses: `4` High, `14` Medium) ahead of `safety_param_weighting` (`10`) and `fork_upstream_diff` (`1`, reflecting snapshot rather than fork-commit evaluation). Reader agreement was measured and reported transparently (`class` $\kappa = 0.60$; post-hoc `pattern` $\kappa = 0.61$ on `32` in-class/adjacent pairs; one parser leak on `2024-02-jala-swap:M-1` disclosed explicitly).

* **Solidity Sibling Guards (`9992d38`), Fork-Diff (`421463a`) & Solana/Anchor (`452dcb2`, `0fb5f6d`):**

  * **Solidity `sibling_guard_asymmetry` v2.1 (`9992d38`):** Added cross-library `<Struct> storage` pooling and peer-consensus checks. On blind Sherlock evaluation across `16` contests, strict recall reached `1/30` (`3.3%`, catching `2024-11-teller-finance-update:M-3` and `2024-11-oku:H-8`, reported candidly as `inconclusive:low|partial`).

  * **Fork-vs-Upstream Invariant Differ (`--fork-diff`, `421463a`, `src/mipdelta/solidity_fork.py`):** Compares renamed/relocated forks against upstream baselines without `solc`: caught ZeroLend's dropped `ReserveData.cumulateToLiquidityIndex()` in `FlashLoanLogic._handleFlashLoanRepayment` across `100` matched functions vs. `aave-v3-core` (`846 ms`), caught Uniswap v4 `CustomHook` dropping `onlyPoolManager` (`16 ms`), and stayed **`0`-finding silent** across `58` matched functions on an untouched blind fork (`Uniswap/v3-core` vs. `pancakeswap/pancake-v3-contracts`).

  * **Solana/Anchor Constraint Asymmetry (`--audit-anchor`, `452dcb2`, `src/mipdelta/anchor.py`):** Zero-dependency Rust lexer/parser for `#[derive(Accounts)]` structs (`has_one`, `seeds`, `Signer`, `mut`, canonical state flags) with `0` parse errors across `~254k` PLOC (`coral-xyz/anchor`, `Kamino-Finance/klend`, `gmsol-labs/gmx-solana`), holding `gmx-solana` to `0.65` alerts per `10k` PLOC while catching `WithdrawFromTreasuryVault` omitting `treasury_vault_config()`, fixing quadratic regex backtracking on Raydium CLMM (`30.13 s` $\rightarrow$ `3.18 s`), and propagating `Context<Entry>` helper guards.

### Phase 8: Continuous Sweeps, FP Precision Sprints & Historical Sink Qualification (`v0.6.7`–`v0.6.8`, Nov 27 – Dec 5, 2026)

* **Whole-Repository Python Sweeps & Upstream Bug Discoveries (`ecdf4b0`, `e6c5db9`, `65138e8`):**

  * Initial sweep of **`187` unseen public Python repositories** (`13,347` files at `ecdf4b0`) kept **`172/187` (`92.0%`) completely silent** while surfacing verified upstream bugs in mature libraries: **`pypa/bandersnatch#2425`** (**Confirmed & Merged** in PR `#2427`, dropped `nulls_match: bool = True` inverting `none:match-null`), **`CZ-NIC/pyoidc#915`** (**Confirmed bug, PR requested**, `Provider.__init__` dropping `capabilities` and `jwks_uri` before `AProvider.__init__`), plus filed issues/PRs `Textualize/trogon#131`, `feyninc/chonkie#691`, `Azure-Samples/ai-rag-chat-evaluator#192`, `Strata-Markets/contracts#20`, and adjacent `oz-community-contracts#321` (community fix PR `#322`).

  * Automated Mission Control batches logged clean daily baselines (`daily_python_sweep_v066` `53f6026`: `17/18` silent across `1,696` scanned files; `daily_python_sweep_v067` `7917c41`: `13/14` silent across `1,993` scanned files, running `13` consecutive clean Python repos before firing on `CZ-NIC/pyoidc`), gated external disclosures behind interactive Ed25519 operator sign-off (`mipcode-approve`, first exercised on `ai-rag-chat-evaluator#192` `outcome_53c8221e`), and published the `unseen_python_sweep` + plain-writing GTM refactor on `coherion-web` (`0a47e6b`, `dfa9501`, expanding `mipcode-ledger.json` from `20` to `44` audited rows alongside `/mipcode/llms.txt` and `/mipcode/skill.md`).

* **Protocol-Blind-Spot Eliminations (`df81365`, `53f6026`, `3987bc2`, `dea785a`):**

  * Auditing `235` triaged sweep false positives and `24` public ledger `false_report` rows separated **deterministic language-protocol blind spots** (`NotImplementedError` stubs, leaf-unused compatibility callees, `ctypes.Structure` `_fields_`, `@property`/`__set__` descriptors, custom `__setattr__`, dynamic `getattr`/`vars`/`__slots__`, `@dataclass_transform`, sync/async MRO short-name collisions, Solidity storage-less `constant` registries, qualified aliases, `delegatecall`/`msg.data` forwarders, and multi-line `@deprecated`/`slither-disable-next-line` comments) from irreducible domain equivalences (`BandersnatchMirror.diff_full_path`, `smolagents`, permissionless accrue cranks) reserved for Stage-2 `--review`.

  * Result: Triaged sweep FPs fell **`235` $\rightarrow$ `10` (`-95.7%`)**, public ledger `false_report` rows fell **`24` $\rightarrow$ `5` (`-79.2%`)** (`4` / `-83.3%` with `--review`), and the untouched 8-repo DeFi holdout (`448` `.sol` files) hit **`8/8` (`100%`) silent**.

* **Historical Sink Qualification Gate (`8d2ea53`, `3632c18`, `d93352e`):**

  * Replaying standalone prototype `9318cf7` against all `67` pinned OSS commits (`10` repos) caught a regression that static unit tests missed: while removing `11` false reports, `9318cf7` lost **`5` previously adjudicated real omissions** in `Textualize/rich` (`Traceback.__init__` $\rightarrow$ `Traceback.extract` `locals_hide_dunder`/`locals_hide_sunder`/`locals_max_depth`; `set_cell_size` $\rightarrow$ `cell_len` `unicode_version`). Follow-up `05e6e42` and `main` (`c119040`) recovered all `13/13` real omissions and `5/5` review-worthy commits (`188` unique findings, `0/30` silent-control FPs). Also verified Ailchemy wire packets (`24/24` byte-for-byte, max `7,871` actual / `7,981` reserved bytes inside `8,192 B`) while explicitly flagging the live Docker/Redis restart gate as pending against a running container.

* **Closed-Loop Fix-It Precision Sprints (`docs/fixit_precision_loop.md`, Sprints #1–#3, `120e2e1`, `172c9d3`, `934ad13`, `5999a56`):**

  * Wired daily `fp-ledger.jsonl` triage directly into weekly four-layer precision sprints:
    1. **Layer 1 (Shared Semantic Primitives):** Recognized Solidity signature recovery (`ecrecover`/`ECDSA.recover`/`isValidSignatureNow`) and timelock execution barriers as `caller_auth`, made Python dead-store analysis abstain under `incomplete_coverage=True` (partial snapshot scans), suppressed polymorphic method-family `interface_parity_param` drops in `_cold_wrapper_findings`, and deduplicated multi-callsite wrapper emissions.
    2. **Layer 2 (Confidence Tiering & Proof Corroboration):** Indexed caller keyword arguments and secret-safe config files (`.gin`, `.yaml`, `.yml`, `.toml`, `.ini`, `.cfg`, `.json`) to promote corroborated sites (`RAVE` `.gin` proof) from `candidate` to `high` ahead of uncorroborated candidates in `finding_rank_key`—strictly preserving external-inheritance recall (`LightningModule`, `Dataset`).
    3. **Layer 3 (Two-Sided Golden Corpus):** Locked `tests/test_fixit_precision_loop.py` at **22 cases (`13` Must-Fire + `9` Must-Not-Fire)**.
    4. **Layer 4 (CLI Coverage & Explainability):** Emits `"confidence"` in JSON and GitHub annotations plus `coverage.partial_snapshot` and `coverage.badge` (`"Complete snapshot (N files)"` vs. `"Partial snapshot (M/N files)"`).
  * **Measured Lift:** Achieved `13/13` Must-Fire recall and `8/8` Sprint #1+#2 FP control suppression (`530 passed, 2 skipped` at `172c9d3`), lifting projected `c119040` precision from `8.33%` $\rightarrow$ `50.0%` (`20/22` FPs and `800 s` triage drag removed).

### Phase 9: Bounty-Ecosystem Slices & `v0.6.9` Multi-Language Parser Promotion (`37c0c44`–`eafffd9`, Dec 4–5, 2026)

* **Bounty-Ecosystem Slice 1 & Marinade Quorum Fix (`37c0c44`, `a96bfab`):**

  * Added advisory identifier tags (`value_surface.py`: `value`, `authority`, `accounting_boundary`, `sibling_or_delta`), `hypothesis`-locked runtime-proof qualification (`qualification.py`), explicit `parse_error_count` CLI diagnostics, and composite Anchor parent-flag propagation fixed (`a96bfab`) so helper flags populate `struct_sat_flags` without pushing shared `State` structs past the `2/3` quorum threshold (clearing Marinade `UpdateCommon` without false-alarming admin `State` structs).

* **Bounty-Ecosystem Slice 2 & 13-Repo Empirical Field Check (`ba27c42`, `e0deb0d`):**

  * Added **ERC-4626 `vault_rounding_asymmetry`** (`solidity.py`), **Anchor `anchor_unchecked_account_asymmetry`** (`anchor.py`: typed `Account` $\rightarrow$ `UncheckedAccount`/`AccountInfo` downgrades on domain fields + balanced-paren / scoped `prog_rem_fns` `remaining_accounts` validation checks that clear `lib.rs` entrypoint-stub collisions), and **optional tree-sitter `--audit-rust`** (`src/mipdelta/rust_audit.py`: `rust_trait_delegation_omission` catching `openhuman#7719`-class missing trait defaults while keeping core `pyproject.toml` `dependencies = []`).
  * **13-Repo Field Evaluation & Post-Eval Refinement (`e0deb0d`):** Testing against `8` holdout DeFi repos (`1,507` `.sol` files) + `5` fresh targets (`euler-vault-kit`, `tokenized-strategy`, `tower`, `alloy`, `whirlpools`) plus `4` Solana baselines (`marinade`, `kamino`, `raydium`, `jito`; `591` `.rs` files, `0` parse errors, `0` new FPs) uncovered two immediate precision/coverage bugs fixed in `e0deb0d`:
    1. Updated `_detect_vault_rounding_asymmetry` to include `abstract contract` bases (so OpenZeppelin `ERC4626` and Solmate `ERC4626` are actively checked across all 6 canonical functions with `0` FPs, alongside `EVault` and `TokenizedStrategy`).
    2. Filtered non-receiver associated factory defaults (`Provider::builder()`) and `self`/`Self::`-delegating defaults (`Either::with_chain_id`, `JoinFill`, `Encodable2718`) in `rust_audit.py`, cutting `alloy` (`435` files) from `23` $\rightarrow$ `1` alert (`AnyReceiptEnvelope` omitting low-severity hint `bloom_cheap`; `-95.7%` FPs), while `tower` (`133` files) stayed at `0`. Full `tests/` suite verified at `529 passed, 1 skipped` (`138.51 s`).

* **`v0.6.9` Promotion & Multi-Language Parser Coverage (`0e87225`, `26dc4de`, `f43cbf3`, `6cf6fde`, `1fa0bfe`, `eafffd9`):**

  * Promoted **Target 06** multi-chain parser coverage into `semantic_lod` (`compiler.py`, `declarations.py`): bounded Vyper, Cairo (with block-comment abstention matching compiler behavior), Aptos Move, and file-scoped Sui Move 2024 declaration inventories (`15/15` Sui functions matched across `6` modules) plus SQLite missing-cache rebuild restoration (`1fa0bfe`).

  * Merged into `v0.6.9` (`eafffd9`) and built/qualified Docker worker image `ailchemy-mipcode-worker:eafffd9f` (`57/57` runner & API tests passed) with preflight checks active in `daily-mipcode-dual-scan`.

### Phase 10: The 21-Target Research Portfolio & Contract-First `v0.7.0` (`8207297`–`95a0694`, Dec 4–6, 2026)

* **Deployed Mission Control Research Workbench (`60c5edf`, `0ce0282`, `e119ac8`, schema 111):**

  * Upgraded Mission Control on port `8001` (`81/82` verification checks passing; all `21` targets, `14` notes, and `46` evidence files migrated intact) so every target card tracks **Research direction** gate decisions, SHA-256 retained artifacts (up to `8` files per batch), and primary-source citations—advancing all `21` targets through G2 (Analysis), `Targets 1–5` through G3 (Synthesis), and promoting verified winners into `v0.6.9`/`v0.7.0`.

* **December 6 Contract-First Portfolio Discipline & `v0.7.0` Promotions (`e4af202`, `cfa858f`, `0c02118`, `95a0694`; `675 passed, 52 skipped`):**

  * Adopted an explicit promotion gate: prioritize checks where a reviewer can name the expected relation, identify the establishing input, inspect observed behavior, and propagate unresolved bindings as `unknown`:
    * **Target 07 — OpenAPI / FastAPI Schema-to-Handler (`8207297`, `mipdelta.api_contract`, `[api]` extra, `--python-nested`):** Bound `92/92` registered routes to source handlers (`TiTiler` supplied `81` against a same-release export; `4` discrepancies confirmed, `3` causing HTTP 422 and `1` working undocumented route).
    * **Target 12 — Named Signer/Role Obligations (`3aea58e`, `--auth-obligations`, `[auth-evidence]` extra):** Opt-in checks across `auth_evidence.py`, `anchor_auth.py`, `anchor_policy.py`, `solidity_auth.py`, and `solc_authorization.py` with byte-offset line safety (`1/4`, `0/3`, `2/2` on prospective cohorts; abstained cleanly when context withheld).
    * **Target 01 & Target 03 — ABI Slot Order & Foundry Receipts (`8b9e6be`):** `abi_roles.py` and `consumer_drift.py` qualified on ERC-20 `allowance` (`10/10` distinct-address client probes matched across `5` independent clients; `5/5` equal-address controls returned `unknown`), paired with `foundry_receipts.py` wired into `qualification.py` (retaining `6` named child frames and `2` unknown selectors with parent edges).
    * **Target 10 & Target 15 — Shadow Evaluation & Mutation Oracles (`989a44d`):** Added `mip-precision` (`precision_shadow.py` recording silent/candidate telemetry to `shadow-observations.sqlite3`) and `precision_controls.py` running `65,536`-input exhaustive mutation controls.
    * **Target 02 Path A & `tree-sitter 0.26.0` Fix (`cfa858f`):** Switched `rust_audit.py` line calculations to byte offsets (eliminating Windows `tree-sitter 0.26.0` `.point` crashes) and promoted 3 deterministic Rust rules (`rust_unused_builder_option`, `rust_option_match_omission`, `rust_default_input_delegation`).
    * **Target 21 — Non-Blocking CI Telemetry (`0c02118`):** Extended [`action.yml`](../action.yml) with `audit-rust`, `--auth-obligations`, and structured `.mipdelta-telemetry.json` outputs (`status`, `findings-count`, `parse-error-count`, `wall-ms`, `telemetry-path`).

  * **Candidly Parked or Held at G3:**
    * **Target 02 Dynamic TS Option Inference (`c7603d3`):** **Parked at G3** after **4 consecutive fresh cohorts returned `0/6`**; reopen only for an independently supplied contract obligation with observable failure behavior.
    * **Target 04 (Codec / PyPNG IHDR, `4279a98`):** Matched PyPNG encoder/decoder to standard IHDR slot order across 3 images (`0` drift; local swap/duplicate controls distinguished); retained at G3.
    * **Target 05 (Safety/Timeout Bounds, `b6320a3`):** Audited `6` render-timeout wrappers against `12` downstream calls (catching `2` deliberate replacements, recognizing fixed overrides, and abstaining on computed/undocumented parameters); retained at G3.

### Phase 11: Precision Sprints #4–#7, Target 12 Generalization, The 1B Falsification Campaign & `v0.7.1` (`ce4c0ca`–`ef6724a`, Dec 7–13, 2026)

* **PyPI `v0.7.0` Publication & Fix-It Precision Sprints #4–#7 (`ce4c0ca`, `21ec08f`, `9161515`, `2cb1116`, Dec 7–12):**

  * **Sprint #4 (`ce4c0ca`):** Added 2-hop/conditional Solidity caller-auth barrier recognition in `override_modifier_review` (`LSP20CallVerification`), fixed `_msgSender()` identifier boundaries, excluded `onlyEOA` anti-contract checks from privilege inference, and added loop-delegation + parameter-scoped `helper:*` compatibility to `sibling_guard_asymmetry` (eliminating `38` FPs and `475 s` of review drag; Golden Corpus `22` $\rightarrow$ `34`).
  * **Sprint #5 (`21ec08f`, worker `230c304`):** Suppressed `@custom:spacer` / `_LENGTH`/`_SIZE` layout constants and `onlyInitialized` lifecycle asymmetries, added field-sensitive disjoint-struct state-sync analysis (`Morpho`), indexed Jinja2/HTML template attribute reads (`_extract_template_attr_loads`) and external receiver attribute writes (`external_attr_stores`), added positional caller corroboration, and suppressed unexercised closed intra-class helper parameters (Golden Corpus `34` $\rightarrow$ `47`).
  * **Sprint #6 (`9161515`, worker `f07bf01`):** Distinguished privileged contract-role auth (`onlyOwner`, `AccessControl`) from caller-scoped peer checks (`_has_direct_privileged_role_auth`) and permissionless expiry/cooldown transitions, added Python `__getattribute__` dynamic-read suppression and optional `__init__` cold-wrapper suppression, and shipped Python `sibling_guard_asymmetry` (ORM soft-delete filter omissions, post-`await` uncaught state rechecks, ASGI `request.url.path` gating—catching `4` exact omissions across `319` files on `xLongLink/longlink` with `0` FPs across `doppler`, `yieldnest`, `cosmos`, and `nutshell`; Golden Corpus `47` $\rightarrow$ `59`).
  * **Sprint #7 (`2cb1116`):** Closed Target 15 policy-regression controls (`policy_controls.py`, `9/9`) and Target 14 multi-line Solidity deprecation comments + upgradeable proxy untouched storage slots (`state_sink_review`), expanding the Two-Sided Golden Corpus to **`73` cases (`34/34 = 100.0%` Must-Fire recall, `0/39` Must-Not-Fire FPs)** alongside `65,536`-input `precision_controls.py`.

* **Target 12 Non-Orca Anchor Generalization (`bd87e64`, worker `631cf10`, Dec 12 — Advanced to `G6`):**

  * Generalized `anchor_policy.py` beyond free-function entrypoints to `impl<'info> AccountStruct<'info>::process(&mut self, ...)` handlers and 1-hop `token_owner_or_delegate` helpers. Validated on `marinade-finance/liquid-staking-program@5948b2f` (`0/3` $\rightarrow$ **`3/3` positive obligations resolved**, `3/3` withheld-spec controls `unknown`, `3/3` negative authority mutants `unknown`), advancing **Target 12 to `G6`**, and reconciled `origin/main` daily sweep exports (`b98d36d`, `73a932a`, `a5bc764` merged at `fa3762b`).

* **The MipCode 1B Falsification Campaign (`codex/mipcode-1b-campaign` @ `8d93489` & `chains` @ `f8f7b7e`, Dec 13 — Decisive `G3` Closures):**

  * **Targets 09 & 11 (`surprise_calibration`, Parked at `G3`):** On a frozen `402`-row chronological review ledger (`256` calibration, `146` holdout across `26` repos), Beta peer-surprise and graph rankers moved Macro `P@1` only `11.54%` $\rightarrow$ `15.38%` (`+1` repo), tied `P@3` at `14.10%`, and saved `0 s` of `1,930 s` holdout FP drag; a bisected probability threshold lost `pyserde` (`4/5` recall) while cutting drag by only `23.83%` (`1,470 s`, failing the `50%` gate); and a 41-pair historical diff probe (`18` Py, `15` Rs, `8` Sol) localized `0` changed regions.
  * **Targets 04 & 05 (`codec_safety` + `codec_replay`, Parked at `G3`):** An `18`-library external holdout (`1,750` files, `153,489` calls) plus a `3`-library codec supplement (`1,165` files) produced `0` candidate alerts (`235+41` duplicate-argument, `3` codec, and `64+147` control baseline FPs), while historical replay across `6` upstream fixes scored `1/6` (`5` abstentions).
  * **Target 08 (`seam_bakeoff` + `seam_paths`, Sibling Rule Parked at `G3`):** Across `12` Kustomize parent repairs and `72` seeded mutations, direct relative-path resolution (`12/12` history, `36/36` seeds, `0` FPs) beat sibling consensus (`8` FPs on intentional dev/prod overlay splits), and across `8` fresh Kustomize repos (`124` edges) the sole missing-file alert was a Helm-generated `all.yaml` (`0/1` actionable).
  * **Targets 13 & 14 (`repair_cost_v2`, `fault_localization`, `setting_chains`):** Across `80` counterbalanced one-shot repair sessions (`16` defects + `4` clean controls across `20` repos), both unaided and assisted `gpt-6.2-sol` solved `32/32` defects (`8/8` controls clean; `+1.104 s` median overhead on the `3` exposed defects; `4` async lifecycle repairs retained as Target 14 behavioral controls at `G3`). In blinded 2-stage whole-repo localization across `16` Python projects (`981` files, `64` sessions / `128` calls), unaided beat assisted **`27/32` vs. `26/32`** (`+1.79 s` median overhead; benchmark harness graduated to **`G5`**, automatic injection parked). A pre-registered 10-project external cross-module setting-chain holdout (`SageMaker`, `fsspec`, `LlamaIndex`, `Glean`, `ThinkRL`, `Diffusers`, `statsmodels`, `Airflow`, `pytubefix`, `PyTorch Metric Learning`) scored **`0/10`** (`20/20 unknown` on the frozen graph due to multi-statement bodies, complex signatures, and config containers), confirming automatic advisory injection stays parked.

* **`v0.7.1` Release, `mipcode-action v1.0.2`, Mission Control Layer 4 & Target 10 Prospective Study (`cddda31` $\rightarrow$ `ef6724a`, `4f86374`, `6a8f816`, Dec 13):**

  * Extracted and shipped **Target 10 (`G5`)** offline shadow pair evaluation and atomic GitHub pair caching (`precision_shadow.py`, `shadow_daily.py`, `shadow_sources.py`, `shadow_snapshot.py`): reads both `python_runs` and `python_batches` daily manifests, prefetches SHA-verified `--depth=2 --filter=blob:none` commit pairs (`--prepare-cache`) with idempotent `metadata` $\rightarrow$ `snapshot` $\rightarrow$ `pair` reconciliation, replaces substring filename blocks with exact secret guards, and isolates FastAPI scalar path-binding checks + local `include_router` mounts (`6/6` missing, `8/8` clean controls, `11` $\rightarrow$ `109` checks on `fastapi/fastapi`). Launched the frozen 14-day prospective collector (`prospective/collect.py` pinned to `cddda31`, `Dec 13–27`, `12/12` Day-0 pairs collected cleanly).
  * Published **`coherion-mipcode 0.7.1`** (`ef6724a`, `752 passed, 52 skipped`, adding explicit `testpaths = ["tests"]`) and **`mipcode-action v1.0.2`** (`4f86374`, `9/9` wrapper tests + live Git comparison verified).
  * Deployed **Mission Control Layer 4** (`6a8f816`, Docker worker `0.7.1`, `63` API/worker + `23` UI tests passed), propagating per-finding `High`/`Candidate` confidence and per-language `Complete`/`Partial snapshot` badges through retained reports and live scans (smoke-verified live on `CZ-NIC/pyoidc`, `155` files, `0` skips).

### Phase 12: Contract-Pair External Qualification & `v0.7.2` Release (`c179e45` $\rightarrow$ `f978183` $\rightarrow$ `f317ec3`, Dec 13, 2026)

* **Target 07 — Pure-Static Cross-File FastAPI Boundary Ruling (`G6` OpenAPI Scope Retained; Static Mount Inference Parked):**

  * Built and hardened a zero-execution cross-module FastAPI mount resolver (`static_links.py`, `route_settings.py`, `linked_paths.py` supporting app factories, literal `BaseSettings` prefixes, `UUID`/`Annotated[..., Path(...)]`, package re-exports, and bounded `Depends(...)` resolution), lifting the 4-app development panel to `38` recovered mounts / `16` path checks (`3/3` seeded regressions caught, `0` unmodified-app FPs).
  * On an independently frozen 8-application external panel (`1,385` HTTP declarations across `Netflix Dispatch`, `Prefect`, `Open WebUI`, `Graphiti`, and 4 others), static inference recovered only **`16/1,385` routes** (`+0` over baseline; `2/207` checked-in `Dispatch` OpenAPI operations because dependency-bearing top-level `include_router` calls pruned downstream subtrees) and emitted **`4` alerts (`0/4` actionable)** because `Dispatch` consumes `{organization}` in middleware before handler dispatch. Formally parked pure-static mount/middleware inference off `main`, retaining exported OpenAPI comparison (`api_contract.py`, `G6`).

* **Target 03 — Foundry Deployment-Bound Trace Attribution Graduated & Shipped (`G3` $\rightarrow$ `G5` $\rightarrow$ `G6`, `src/mipdelta/foundry_receipts.py`, `c65c4cf`):**

  * After an initial 2-project external holdout (`Solmate` ERC-20 + `forge-template`, `14/14` edges, `100%` dual-build agreement) tied naive selector lookup due to unique selectors, pre-registered an independent shared-selector collision holdout on **`Vectorized/Solady@ca783f2`** (`ERC4626.t.sol`, offline `forge 1.5.1-stable` & `solc 0.8.30`): deployment-address binding outperformed selector-only lookup **`35/52` vs. `12/52`** frozen (`36/52` vs. `12/52` post-review), **`28/30` vs. `0/30` on shared-selector edges**, and **`20/20` vs. `0/20` on `balanceOf(address)`**, resolving **`42/42` (`100%`) deployed target methods** (`43/43` on `Solmate` ERC-4626).
  * Shipped in `v0.7.2` with 5 structured unresolved reasons (`caller_substituted` retaining the resolved `callee` across `vm.prank`, `reverted`, `disallowed_kind`, `unmapped_target`, `unknown_selector`) plus chronological execution-phase `CREATE` and `CREATE2` factory bindings with reverted-scope rollback (`4/4` factory method edges verified).

* **Target 01 — Anchor IDL $\leftrightarrow$ TS/Rust Client Historical Qualification & Opt-In Ship (`G3` $\rightarrow$ `G5`, `src/mipdelta/anchor_arguments.py`, `818e11e`):**

  * Implemented `compare_anchor_calls()` (`[ast]` extra, lazy `tree-sitter` TS/Rust loading, UTF-8 byte-offset line numbering, `BN`/`BigInt`/member-property unwrapping, multi-call-per-line extraction, and $\ge 2$-role displacement detection). Across `Drift`, `Meteora`, and `Raydium` SDKs, confirmed `238/469` same-revision agreements (`0` drift alerts), `75` multi-call sites (`22` matched, `53` abstained), and `41/41` seeded TS/Rust swap detections (`11/11` partial swaps with opaque arguments).
  * Mined **`1,583` historical revisions** (`1,688` client file versions, `613` changed pairs) across `Drift`, `Meteora`, `Raydium`, `Orca Whirlpools`, and `Kamino` (`0/182` on `Kamino` due to generated layouts, recorded explicitly): detected **`11/11` before-fix shape disagreements** (`7/11` strict `drift` $\rightarrow$ `matches` transitions including `Drift` `640ddaec`, `0c2b8fd4` and `Raydium` Rust `09df38cc` missing `open_time`, `4` post-fix abstentions, **`0` post-fix residual alerts**), with **`0/176` false alerts** on shape-consistent untouched controls (`1` untouched site independently flagging a real `Drift` missing argument repaired upstream later). Shipped opt-in in `v0.7.2` with `argument_count` / `field_set` historically qualified and `argument_role` kept advisory pending natural historical role-swap repairs.

* **`v0.7.2` Release Verification (`f317ec3`, Dec 13):**

  * Published `coherion-mipcode 0.7.2` (`784 passed, 52 skipped` locally; GitHub CI green on Python 3.10, 3.11, and 3.12; `34/34` tests passed against the downloaded public PyPI wheel with byte-for-byte SHA-256 verification, identical historical replay digest, and `0` research files in the distribution; `24`-file research archive retained cleanly on `codex/anchor-history-072` @ `f978183`).

### Phase 13: Daily Autonomous Verification, Target 10 Closure, Python 3.14 Worker Hardening & Precision Sprint #8 (`v0.7.3`, Dec 14–21, 2026)

* **Live Daily Sweeps & Telemetry Hardening (`ef6724a55fca`, Dec 15–20):**

  * Landed **6/6 consecutive days of verified OSS bugs** (`9` verified / `48` FPs = **`15.79%`** reconciled precision excluding `12` duplicates; Python `25.0%` [9/36], Solidity `0.0%` [0/21], all-time Solidity `0.30%` [1/335]), including the first live risk-gated low-risk auto-file (`karmab/kcli#914`).
  * Fixed sidecar telemetry accuracy and latency: excluded `duplicate`/`held` from `precision_pct` denominators, added `confidence` logging + `--lookback-days 7` auto-catchup + source-pair guard on `shadow-observations.sqlite3` in `mipcode_daily_client.py`, fixed nested `outcome_id` parsing in `mipcode_auto_executor.py` (`19/19` self-tests), filtered superseded `incomplete` parent runs in `mipcode_triage_summary.py`, switched sidecars to `http://127.0.0.1:8001` (eliminating Windows IPv6 `::1` ~2s/req overhead), and backfilled missing Dec 18–19 reviews (`484` ledger rows total).

* **Target 10 Prospective Shadow Study Closed (`Dec 13–20`, `60` Pairs, `finished=true, gate=true`):**

  * Materialized and adjudicated both silent candidates on `panxxpan/tela-h3-studio@0b3a7acb8612`: `callback_binding_review` (`studio/services/comfy_llm.py:1242`, `_compose_six_section`) and `parameter_truthiness_review` (`studio/services/completion_notify.py:188`, `ensure_windows_aumid`) were both `false_positive` (`0/1` verified each).
  * **Final verdicts:** `state_field_review` archived (`archive_zero_hits`, `0/60`, legacy key retained for replay compatibility); `callback_binding_review` & `parameter_truthiness_review` kept opt-in/parked (`1/60`, `0/1` verified); `api_path_binding` stayed `0/60` unevaluated (prospective collector lacked OpenAPI artifacts). Closure unblocks consolidated `v0.7.3` and the Docker worker upgrade.

* **Mission Control Worker Python `3.14-slim` Upgrade & Recall-Coupling Fix (`worker.py` + `Dockerfile`):**

  * Fixed a hidden recall bug where harmless non-source symlinks (`LICENSE`, `CLAUDE.md`, `docs/*`, `tests/*`) and test parse errors set `incomplete_coverage=True`, disabling `parameter_sink_review` across whole repositories. Restricted `is_incomplete`/`reasons` to `SOURCE_LIMITATIONS` keys, added PEP 263 `_decode_source`, deprioritized generated SDKs ahead of tests, and pinned `docker.io/library/python:3.14-slim` (`sha256:f184ac0582d6fbb935f7398493e0e2dc0a378afb0ee0ce9fe9cf42529e419f76`, Debian `trixie` snapshot `20261218T000000Z`).

* **Fix-It Sprint #8 (`7cf4ef8`, `v0.7.3`, Dec 21):**

  * Eliminated the triggered `delegating_wrapper_review / unexercised_dead_param` cluster (`12` FPs, `465s`) and tightened Python `delta.py`, Solidity `solidity.py` (`Permit2`, `staticcall`, 1-hop `msg.sender` aliases, time-liveness maturity, `onlyunpauser`, `executeSync*`, `wake`/`weird`/`example` dirs), and Anchor `anchor.py` (`_is_annotated_nested_helper`).
  * **Verification:** Full suite **`797 passed, 52 skipped`**; Golden Corpus expanded from `73` to **`95` cases (`40/40 = 100.0%` Must-Fire recall, `13/55 -> 0/55` Must-Not-Fire FPs fired, `mutation_controls.all_passed=true`)**; projected `ef6724a55fca` precision **`15.79% -> 36.0%` (`+20.21 pp`)**, eliminating **`32/48` FPs (`1,335s` review drag saved)**.

* **Track R2 — Differential Web3 Auditing Shipped & Field-Verified (`0a33523`, Dec 21):**

  * **Engine & CLI (`mipcode` `0a33523`):** Integrated `analyze_solidity_fork_diff()` directly inside `analyze_solidity_delta()` (so commit-delta scans now catch dropped guards, dropped state-syncs, flipped ERC-4626 rounding, and weakened slippage), aligned `solidity_fork.py` excluded dirs with Sprint #8, added `predeployed_addresses` + `discover_forge_artifacts()` to `foundry_receipts.py`, and shipped `--qualify-foundry` CLI.
  * **Governed Bounty & Sidecars (`agentlab-bounty-bridge` `4663c1b`):** Wired `mipdelta.foundry_receipts` into `evm_verifier.py` (`vm.prank` `caller_substituted`, execution-phase `CREATE2`, `unmapped_caller` compatibility), suppressed ephemeral self-fill `maker: address(this)` + `take(...)` deadlines (`Morpho MidnightAdapter` FP), added `upstream_repo_url`/`upstream_directory` to `bounty-repo-cohort.v1.json`, upgraded `bounty_daily_client.py` (`skipped_no_code_delta`, real `solidity_fork_diff+solidity_delta`, `foundry-qualify`), and added `gh-discover-forks` + `solidity-fork-diff` to `mipcode_daily_client.py` + differential-first Track A in `daily-mipcode-unified/sidecar.json`.
  * **Live Proofs:** (1) Real offline `forge 1.8.1` + `Solc 0.8.28` PoC verified identically via `foundry-qualify` and `--qualify-foundry` (`state="verified_execution"`, `holds=[]`, `caller_substituted` `vm.prank`, distinct negative-control SHA-256). (2) Live 8-target bounty sentinel skipped 2 zero-code-delta repos (`across`, `snowbridge`), ran clean `56`-file `solidity_delta` on `morpho-vault-v2` (`0` leads), and ran `solidity_fork_diff+solidity_delta` on `base/contracts` vs. `ethereum-optimism/optimism@107f14f685` (`80` files, `5` leads: `SystemConfig.setFeature` `ETH_LOCKBOX` architectural divergence + 4 `initialize` hardening divergences, all privately triaged in `:8001`). (3) Automated fork discovery + `solidity-fork-diff` stayed `0`-FP silent across `prestwich/v4-core` (`50` matched functions) and `joshieDo/v3-core` (`115` matched functions).

* **Tracks R1, R3, R4 & R5 Shipped & Verified (Dec 21):**

  * **Track R4 (Layer 2 Confidence Calibration & Two-Tier Audit Mode):** Recalibrated 7 cold single-snapshot Solidity rules (`try_catch_sink_review`, `state_sink_review`, `parameter_sink_review`, `override_modifier_review`, `delegating_wrapper_review`, and both `sibling_guard_asymmetry` paths) from `high` → `candidate` while preserving `vault_rounding_asymmetry` and differential `solidity_fork.py` (`fork_*`) at `high`. Added `filter_findings_by_confidence()`, `confidence_tier_counts()`, CLI `--min-confidence {candidate,high}` across all audit/diff modes, `mipcode_daily_client.py confidence-calibration`, and `mipcode_fixit_harness.py status` calibration output (`34/34` tests green; live ledger flagged `solidity/sibling_guard_asymmetry/high` at `0/19`, `885s` drag as `MISCALIBRATED_HIGH`).
  * **Track R1 (Bounded Stage-2 Micro-Triage):** Extended `src/mipdelta/review.py` with `COLD_TRIAGE_SYSTEM_PROMPT`, `MicroTriageItem`, `MicroTriageBatchResult`, `micro_triage_candidate()`, and fail-open `micro_triage_batch()` (`<=12` snippets, `<=3200` chars/snippet, `<=18000` chars total, controlled `fp_root_cause_hint`). Added `mipcode_daily_client.py micro-triage` and wired Phase 2 into `daily-mipcode-unified/sidecar.json`. Migrated Dec 22 off Claude/Anthropic completely to pure-`urllib` **Gemini** (`gemini-2.5-flash` via `GEMINI_API_KEY`/`GOOGLE_API_KEY`) and **OpenAI/Codex** (`gpt-4.1-mini` via `OPENAI_API_KEY`), with generic `--hook agent-post-edit` / `--hook agent-stop` hooks.
  * **Track R3 (Contract-Artifact Cohort Discovery — Zero App Boot):** Added stdlib-AST `load_openapi_document()`, `extract_python_route_handlers()`, and `compare_openapi_to_python_sources()` in `api_contract.py` (`--check-openapi`), plus `audit_anchor_idl_workspace()` in `anchor_arguments.py` (`--check-anchor-idl`), and `gh-discover-contract-repos` / `contract-artifact-audit` in `mipcode_daily_client.py` (`32/32` unit tests). Live read-only proof (`track-r3-contract-cohort-proof.json`) discovered OpenAPI & Anchor IDL cohorts (`datamodel-code-generator`, `openapi-python-client`, `clockwork-xyz/clockwork`, `lorisleiva/solana-wallets-vue`, `pyth-network/pyth-client-js`, `teal-finance/rainbow`, `rpcpool/yellowstone-shield`) and executed bounded zero-boot audits.
  * **Track R5 (Target 20 Durable SQLite/WAL Receipts, Target 16 `W3C PROV-DM` Study & MC Card Sync):** Wired `DurableFilingLedger` (`WAL`, `synchronous=FULL`, `BEGIN IMMEDIATE`, `intent_collision` fail-closed, probe-before-retry) into `mipcode_auto_executor.py` (`24/24` self-tests incl. real subprocess `os._exit(73)/(74)` crash recovery; proof `target-20-auto-executor-wal-results.json`). Built Target 16 synthetic G3 study in `experiments/prereq_read_airlock/` (`12/12` clinical/legal scenarios exact, `0` false admits/refusals vs `8` baseline false admits, `18/18` tests, byte-identical `sha256=68c439b4dc28a8a3f9c1cd3ed76020faa3b1bd0c33d306ae587c5b03029d9712`). Uploaded evidence & recorded `G2→G3` (Target 16) and `G4→G5` (Target 20) decision records plus progress notes (`01, 07, 10, 15, 21`) via Mission Control `:8001` API (awaiting operator gate-click confirmation in UI).

* **Target 22 — Boundary-aware semantic reconstruction (Dec 22, offline prototype).** Compared four ways to select review context on 90 historical Python findings from 36 repositories at equal per-finding byte ceilings. On the 34 later findings, prioritizing the parameter and operation kept both visible through all deterministic mutations in 34 cases. It also recovered the additional annotated review evidence in 7 cases, compared with 2 for a centered window and 3 for fixed relations. The study measured evidence coverage only. See `experiments/boundary_reconstruction/README.md` for the protocol, replay and limitations.

* **Target 22 follow-up (Dec 23, offline).** In 49 findings from 25 fresh repositories, local endpoint protection matched adaptive selection on all 48 uniquely bound cases. Adaptive selection also recovered the additional annotated lines in 18 of 47 cases versus 4 for endpoints alone. On the same 25 cases in two blinded AI panels, adaptive prompts yielded 17 and 18 correct decisions versus 11 and 11 with endpoints alone, with 4 and 3 false alarms versus 2 and 3. See `experiments/boundary_reconstruction/ablation/README.md` for the comparison, limitations and replay.

* **Target 22 usage trial (Dec 23, offline).** On 40 repositories in two blinded AI panels, requiring an explicit use path eliminated false alarms but cut verified detections from 6 and 7 to 2 and 2 out of 9 and dismissed the same verified case twice. A rubric-only control also eliminated false alarms. Keep adaptive review advisory. The source audit corrected the kcli example because an early return blocks the claimed tag effect. See `experiments/boundary_reconstruction/usage/README.md`.

* **Target 22 consequence trial (Dec 23, offline).** At equal per-case byte limits, adding control-flow lines and available reproduction observations to adaptive retrieval yielded 27 correct behavioral predictions out of 40 in both blinded AI panels, versus 22 and 21 with the baseline. On the 17 changed packets, the same five abstentions became correct predictions in each panel. All arms still made the same two verdict false alarms per panel. See `experiments/boundary_reconstruction/consequences/README.md` for the paired results and limitations.

* **Target 22 prospective transfer (Dec 23, offline).** Across 11 unseen repositories, both blinded panels gave GP 9/11 correct consequences and D 8/11 at equal byte ceilings. Both got 5/10 actionability decisions right and abstained on every actionable finding. GP took about twice the preparation time. Its sole gain came on a case without a binding observation, with the receiving call only partly visible. A separate synthetic control showed that an incorrect pinned observation survived until replay. Keep review advisory. See `experiments/boundary_reconstruction/prospective/README.md`.

* **Target 22 repeated review (Dec 23, offline).** Reconciled 648 review events into 644 observations and 622 candidate histories. Six verified histories ended with duplicate reviews. In two blinded AI panels across 26 projects, showing shared evidence once cut displayed source lines by 39.1% while retaining all 84 individual decisions. Each panel identified the same six of 14 verified cases, deferred eight and dismissed none under shared review. All 40 joint benign decisions came from earlier projects. Keep every alert reviewable. See `experiments/boundary_reconstruction/reconciliation/README.md`.

* **Target 22 timed review (Dec 23, offline).** On 24 alerts from 12 new repositories, shared evidence cut summed AI handling time including preparation and independent adjudication from 226.45 to 187.52 seconds (17.2%) versus one turn per alert. With 12 turns per workflow, shared review averaged 0.6% slower. No initial reader dismissed any of the 11 source-confirmed positives as benign. All four panels deferred both JAX MD positives in both workflows, and ten other alerts remained unresolved after adjudication. Keep individual decisions and independent follow-up. See `experiments/boundary_reconstruction/timed/README.md`.

* **Target 22 selective expansion (Dec 23, offline shadow replay).** At 36 calls per workflow in each of three panels, expanding only uncertain items saved 1.96 seconds of adjudication per 24 alerts (2.07%) versus full expansion with shared evidence. Preparation saved 2.10 seconds while the readers took 0.15 seconds longer. Shared full review confirmed all 11 known positives in each panel. Selective review confirmed 9, 6 and 11. All seven losses were deferrals of initially flagged positives. Keep full expansion for independent adjudication and retain the ten unresolved references. See `experiments/boundary_reconstruction/shadow/README.md`.

* **Target 22 seam experiment (Dec 23, offline).** Reproduced seven optional-argument warnings from four pinned repositories. In controlled edits at those sites, direct and inverted forwarding gave identical audits yet matched the requested branch on 14/14 and 0/14 Boolean inputs. Inverting both sides restored 14/14. Injected lookup tables also yielded identical retained parser records with different branch outcomes. These are conditional models, alongside executed synthetic controls. A coverage rule would reuse two previously inconclusive Thinc packets. Keep full adjudication pending independent trials. See `experiments/boundary_reconstruction/seams/README.md`.

* **Target 22 matched evidence (Dec 23, blinded offline trial).** On 24 fresh repository examples, 12 unedited and 12 controlled, two AI panels compared source order, paired endpoints, a value path and a counterfactual. Each used 16,041 bytes of matched evidence and framing and 24 decisions per panel. All four arms got 42/42 determinate repair effects right and abstained correctly on six. The counterfactual saved 0.39% against source order and the direction reversed between panels. Only two original sites raised a MipCode omission warning. No production advantage established. See `experiments/boundary_reconstruction/intervention/README.md`.

* **Target 22 competing relationships (Dec 23, blinded offline trial).** Two AI panels reviewed two same-option call sites in each of 24 held-out projects under controlled version and routing rules. Each arm got 32/32 determinate identities right and correctly abstained on 16, at 42,672 bytes and 24 calls per panel. Source order was fastest at 154.71 seconds combined. The counterfactual took 5.16% longer. In 10/16 uniquely resolved cases a different candidate reproduced both outputs. Retain a separate governing-path decision. See `experiments/boundary_reconstruction/governing/README.md`.

* **Target 22 Graduation & Precision Sprint #9 (Dec 24, shipped on `main`).** Graduated Target 22's proven endpoint-protected + adaptive snippet selector (`build_cold_triage_snippets`) and governing/output/edit/compliance distinction line into `src/mipdelta/review.py` (with regression test in `tests/test_review_flag.py`), retiring further offline micro-triage framing loops. Shipped Sprint #9 precision fixes eliminating 28/28 Dec 22–23 `fork_dropped_guard` FPs (`now` deadline alias, Compound v2.x early-return `UNAUTHORIZED` barrier, 1-hop delegated permission-checker modifiers, whole-tree upstream-only `mod:<Name>` suppression, Pass-2 legacy/mock contract suffix exclusion, arity-mismatch & deprecation-comment guards), fixed-size `private` gap array suppression on cold Solidity (preserving `immutable` and `view`/`pure` recall), and both triggered `22bec7af` Python Fix-It clusters (orphaned subpackages, generic 1-word domain nouns on `sibling_stem_read`, `@dsl_user_op`/MLIR `loc`/`ip` kwargs, and zero-caller unexported module helpers).

## Part 2: Discovered Use Cases (Inside & Outside Software Repositories)

1. **Zero-Overhead Post-Edit & Pre-Commit Seam Guard (`mip-delta --check-git` / `--check-merge`):**

   * Sits silently (`0` bytes) on routine local edits and emits single-line advisories (`<= 250 B`, now carrying `"high"` vs. `"candidate"` confidence tiers and caller/config proof citations) only when a signature, exception contract, return contract, or delegating wrapper drops an optional parameter across files—preventing AI coding agents and human PRs from declaring premature victory when unit tests pass green.

2. **Two-Stage CI / PR Micro-Triage, Mission Control Layer 4 & Non-Blocking Telemetry (`mip-delta --format github --review` + `mipcode-action v1.0.2`):**

   * Runs Stage 1 deterministically across 100% of PRs (`~1.3 s`, `$0`), invokes a cheap micro-model (`~$0.002–$0.009` per triggered repo) only on the `~3.5%–8%` of commits/repos where Stage 1 fires, emits inline GitHub PR annotations at `92%–100%` precision, outputs structured `.mipdelta-telemetry.json` + GitHub Action step outputs (`status`, `findings-count`, `parse-error-count`, `wall-ms`, `telemetry-path`), and powers Mission Control Layer 4 (`High`/`Candidate` confidence cards, per-language `Complete`/`Partial snapshot` badges, Ed25519 `mipcode-approve` disclosure gating, and atomic `mip-precision` shadow pair collection).

3. **Runtime-Augmented & Contract-First Verification (`--run-pytest`, `api_contract`, `--auth-obligations`, `abi_roles`, `anchor_arguments`, `foundry_receipts`):**

   * Uses PEP 669 (`sys.monitoring`, `max_events_per_site=1`, `~5%–14%` median overhead) during existing `pytest` runs to lift dynamic wrapper recall to `90.0%`, while `v0.7.0`–`v0.7.2` contract comparators verify exported OpenAPI/FastAPI schemas against source handlers (`--python-nested`), named Anchor/Solidity signer obligations across free functions and `impl` handlers (`--auth-obligations`), ERC-20 ABI slot order (`abi_roles`), pinned Anchor IDL $\leftrightarrow$ TypeScript/Rust client calls (`compare_anchor_calls`), and deployment-bound Foundry trace receipts across `CREATE`/`CREATE2` and `vm.prank` (`foundry_receipts`).

4. **Multi-Chain Smart-Contract, Fork, Python & Rust Sibling/Adapter Audits (`--audit-solidity`, `--fork-diff`, `--audit-anchor`, `--audit-rust`, Target 06 Inventories):**

   * Scans Solidity contracts (`contract` and `abstract contract` ERC-4626 bases, disjoint-struct state syncs, upgradeable proxy slots), fork-vs-upstream regressions (`--fork-diff`), Python ORM/ASGI/async `sibling_guard_asymmetry` + Jinja template reads, Solana/Anchor `#[derive(Accounts)]` peer/unchecked-account invariants (`--audit-anchor`), optional `tree-sitter-rust` trait/builder-option delegation omissions (`--audit-rust`), and bounded Vyper/Cairo/Aptos Move/Sui Move 2024 declaration inventories without `solc` or LLVM toolchains.

5. **Attention-Directing Human Audit Triage (The `#321` Pattern):**

   * Even when a deterministic detector flags an adjacent issue (e.g., dead `_wormholeChainId`), pointing a human reviewer at the exact file and span surfaces neighboring subtle logic bugs (e.g., duplicate `targetChain` in `refundChain`) that no automated rule encodes.

6. **Append-Only Source Journaling & Revisioned Critical-Pin Memory for Multi-Turn Agents (`Ailchemy`):**

   * Replaces destructive context truncation with an append-only Redis source journal, `WATCH`-fenced critical policy pins, and transport-budgeted lexical retrieval (`93.06%` anchor recall, `100%` critical-constraint retention across 48 compression events).

7. **One-Shot Task-Shaded Context Compilation (Where `ripgrep` Cannot Operate):**

   * Uses BRDF task-vector lighting and conical graph slicing (`Mip-Cone`) to project a single bounded briefing for air-gapped reviews, zero-tool chat interfaces, or unsupported-premise contradiction checks (`+3.00` reader points on unsupported premises).

8. **Cross-Domain Structural & Epistemic Applications (Graduated to G2 Targets 16–20 in Mission Control):**

   * **Target 16 — Prerequisite-Aware Document Review (`W3C PROV-DM`):** Distinguish derivation citations from recorded prerequisite-read events across versioned policy manuals and clinical/legal dossiers, scoring omitted exceptions and receipt-to-revision matches.

   * **Target 17 — Environmental Sensor Telemetry (`RFC 8428 SenML`):** Benchmark base-name/base-time SenML baselines against compact encodings across simulated dropouts at equal recoverability and full framing-byte budgets.

   * **Target 18 — Supply-Chain Graph Ranking (`NetworkX` Personalized PageRank):** Model direct vs. shared-vendor edges as separate weighted graphs, vary common-vendor degree, and treat the `70/30` axial/radial split as a testable parameter rather than a default assumption.

   * **Target 19 — Hardware / Systems Engineering Change Orders (`KiCad` CLI Netlists):** Pair exported netlists against revisioned interface tables to pinpoint dropped pin constraints separately from benign part-number substitutions.

   * **Target 20 — Portable State & Retry Receipts (`AWS Builders' Library` Idempotency):** Separate context snapshot hashes from caller-supplied action intent IDs so acknowledged writes, lost responses, and distinct intents never collide or accept stale receipts.

## Part 3: 21-Target Research Portfolio Matrix & Current Roadmap

### Current Status Across All 21 Research Targets

| Target | Capability / Study | Status (Dec 21, 2026) | Key Evidence / Next Measurement |
| ---: | --- | --- | --- |
| 01 | ABI & Anchor IDL client argument drift | **`G5` — Bounded (`v0.7.2`, `argument_role` advisory)** | `abi_roles.py` (`10/10` ERC-20 `allowance`) + `anchor_arguments.py` (`compare_anchor_calls`, `818e11e`): `238/469` SDK agreements (`0` false alerts), `41/41` seeded swaps, `1,583`-rev mining catching `11/11` shape repairs (`7/11` `drift` $\rightarrow$ `matches`, `0` post-fix alerts, `0/176` control FPs). Fresh 4-repo screen (`marginfi`, `jito`, `phoenix`, `Squads v4`: `433` paired calls, `18` changed) found `0` natural two-slot swaps; Codama/Kinobi/Solita generated-only layouts ruled unsupported rather than passing. |
| 02 | TS/Rust wrapper forwarding | **`G3` — Split: Rust Shipped / TS Parked** | Path A Rust option/delegation rules shipped (`cfa858f`); open-ended TS dynamic option inference **parked at `G3`** (`c7603d3`) after `4` consecutive fresh cohorts scored `0/6`. |
| 03 | Foundry deployment-bound call traces | **`G6` — Integrated & Published (`v0.7.2`)** | `foundry_receipts.py` (`c65c4cf`): `Solady` independent collision holdout beat selector-only `28/30` vs. `0/30` shared-selector edges (`20/20` `balanceOf`), `42/42` Solady & `43/43` Solmate target attribution (`caller_substituted` `callee` retained across `vm.prank`), plus `CREATE`/`CREATE2` & reverted-scope rollback (`4/4`). |
| 04 | Duplicate argument & codec drift | **`G3` — Parked (Negative Holdout)** | PyPNG IHDR local check (`4279a98`), then `21`-library external holdout (`2,915` files) emitted `0` candidate alerts (`276` duplicate + `3` codec baseline FPs) and `1/6` historical fix replay (`8d93489`). |
| 05 | Safety parameter forwarding | **`G3` — Parked (Negative Holdout)** | Local timeout check (`b6320a3`), then `21`-library external holdout emitted `0` candidate alerts (`211` baseline control FPs) and `0` historical catches beyond `1/6` combined replay (`8d93489`). |
| 06 | Move, Cairo & Vyper coverage | **`G6` — Shipped (`v0.6.9`)** | `semantic_lod` Vyper, Cairo (block-comment abstention), Aptos & Sui Move 2024 (`15/15` Sui fns) + SQLite missing-cache rebuild restoration (`eafffd9`). |
| 07 | OpenAPI/FastAPI schema vs. handler | **`G6` — OpenAPI Shipped / Static Mounts Parked** | Exported OpenAPI comparator `api_contract.py` shipped (`92/92` routes bound, `TiTiler` `81`, `4` discrepancies). Pure-static mount/middleware inference **parked** (`boundary-07.md`) after 8-app blind panel (`1,385` routes) recovered `16/1,385` (`2/207` `Dispatch`) with `0/4` actionable alerts (`Dispatch` middleware path consumption). |
| 08 | Infrastructure overlay differences | **`G3` — Sibling Rule Parked** | Relative-path check (`12/12` Kustomize repairs, `36/36` mutations, `0` FPs) beat sibling consensus (`8` FPs on intentional splits); `8`-repo fresh sweep (`124` edges) yielded `0/1` actionable (`Helm`-generated `all.yaml`). |
| 09 | Peer forwarding & top-3 ranking | **`G3` — Parked (Negative Holdout)** | Frozen `402`-row chronological ledger (`26` repos): Beta peer-surprise & graph rankers moved `P@1` `11.54%` $\rightarrow$ `15.38%`, tied `P@3` (`14.10%`), saved `0 s` of `1,930 s` FP drag, and hit `0/41` historical diffs. |
| 10 | Shadow evaluation of opt-in rules | **`G5` — Closed (`Dec 20`, `60` pairs)** | Frozen collector (`cddda31`) reached `finished=true, gate=true` (`60` pairs, `136` eligible, `Dec 15–19`): `state_field_review` archived (`archive_zero_hits`, `0/60`); `callback_binding_review` & `parameter_truthiness_review` kept opt-in/parked (`1/60`, `0/1` verified each on `panxxpan/tela-h3-studio`); `api_path_binding` `0/60` unevaluated (no OpenAPI artifacts supplied). Unblocked `v0.7.3` + Python `3.14` worker. |
| 11 | Forwarding threshold calibration | **`G3` — Parked (Failed Drag/Recall Gate)** | Calibration-fit probability threshold (`0.493`) lost `pyserde` (`4/5` recall) and cut holdout FP drag by only `23.83%` (`1,930 s` $\rightarrow$ `1,470 s`, missing `50%` gate). |
| 12 | Signer roles & nested helpers | **`G6` — Shipped (`v0.7.1`)** | `--auth-obligations` generalized to `impl<'info> Struct::process` + 1-hop token delegates (`bd87e64`), resolving `3/3` positive obligations on `Marinade` (`3/3` withheld + `3/3` negative mutants `unknown`) alongside `Orca`. |
| 13 | Counterfactual repair & localization | **`G5` Harness / Auto-Inject Parked** | One-shot repair tied `32/32` (`+1.104 s` overhead); 16-repo blinded localization unaided beat assisted `27/32` vs. `26/32` (`+1.79 s`); 10-project external setting-chain holdout scored **`0/10`** (`20/20 unknown`, `f8f7b7e`). Harness retained at `G5`; auto-injection parked. |
| 14 | Lifecycle timing & deprecation comments | **`G3` — Solidity Shipped / Async Parked** | Multi-line Solidity deprecation comments & upgradeable proxy storage slots shipped (`2cb1116`, `73`-case Golden Corpus `34/34` Must-Fire, `0/39` Must-Not-Fire); `4` Python async lifecycle cases retained as behavioral controls (`G3`). |
| 15 | Regression mutation & bounty controls | **`G4` Card · Execution-Proof Ladder Wired (`e7efe71`)** | `precision_controls.py` (`65,536`-input oracle) + `policy_controls.py` (`9/9`, `2cb1116`) + `qualify_with_foundry_trace()` (`e7efe71`, `AdmittedRunnerAttestation` + `foundry_target_ambiguous` collision guard) verified `4/4` on real Solady & Solmate offline Forge traces (`vm.prank` `caller_substituted` + `balanceOf` collision). Ready for Mission Control card update (`G4` $\rightarrow$ `G5`/`G6`). |
| 16 | Prerequisite-aware document review (`W3C PROV-DM`) | **`G3` — Synthetic Study Complete (Card Decision Recorded)** | [Prerequisite-read airlock](../experiments/prereq_read_airlock/README.md): separates `prov:wasDerivedFrom` citations from `prov:used` SHA-256 read receipts (`doc_id`, `revision`, `content_sha256`, `clauses_read`). `12/12` clinical/legal scenarios exact, `0` false admits/refusals vs `8` baseline false admits, `18/18` tests, byte-identical `sha256=68c439b4dc28...`. Evidence & `G2→G3` decision recorded on MC card. |
| 17–19 | Advanced Cross-Domain Targets | **`G2` — Primary-Source Grounded** | Grounded in `RFC 8428 SenML` (`17`), `NetworkX` PPR (`18`), and `KiCad` CLI netlists (`19`). |
| 20 | Portable snapshots and action receipts | **`G5` — Production Auto-Executor Wired (Card Decision Recorded)** | [In-memory `G3` study](../experiments/portable_receipts/README.md) (`12/12`) + [durable SQLite/WAL `G4` study](../experiments/portable_receipts/durable/README.md) (`6cb675a`, `38` tests) + **Dec 21 Track R5:** `DurableFilingLedger` wired into production `mipcode_auto_executor.py` (`WAL`, `synchronous=FULL`, `intent_collision` fail-closed, probe-before-retry; `24/24` self-tests incl. `os._exit(73)/(74)` crash recovery). Evidence & `G4→G5` decision recorded on MC card. |
| 21 | Non-blocking CI telemetry & flywheel | **Hosted Shadow CI Live (`a2e61de` / Action `v1.0.3`) · Notes Synced** | `mipcode-action v1.0.3` (`ee1cd9f`, `coherion-mipcode 0.7.2`) published & verified live on PR #2 + `coherion.net` (`403cb58`); [mipcode-shadow.yml](../.github/workflows/mipcode-shadow.yml) (`a2e61de`) passed hosted run `49213408111`. Dec 21 note synced on MC card covering Tracks R1 & R4. |

### Post-`v0.7.3` Research & Development Tracks (All 5 Shipped Dec 21, 2026)

1. **Track R1 — Automated Two-Stage Micro-Triage:** **Shipped Dec 21 (migrated to Gemini/OpenAI Dec 22)** — `review.py::micro_triage_batch()` + `mipcode_daily_client.py micro-triage` + `sidecar.json` Phase 2 wiring (`gemini-2.5-flash` / `gpt-4.1-mini`, zero Claude/Anthropic code, fail-open when keys are unset).
2. **Track R2 — Differential Web3 Auditing:** **Shipped Dec 21 (`41bf05c`, `4663c1b`)** — `analyze_solidity_delta` runs `solidity_fork` invariant diffs, `--qualify-foundry` + `foundry-qualify` verified end-to-end on offline `forge 1.8.1` + `Solc 0.8.28`, `gh-discover-forks` + `solidity-fork-diff` wired into Track A, live bounty sentinel active (`base/contracts` vs `optimism`).
3. **Track R3 — Contract-Artifact Cohort Discovery:** **Shipped Dec 21** — zero-boot `--check-openapi` (`api_contract.py`) & `--check-anchor-idl` (`anchor_arguments.py`), `gh-discover-contract-repos` + `contract-artifact-audit` in `mipcode_daily_client.py` (`32/32` unit tests + live read-only GitHub discovery/audits).
4. **Track R4 — Layer 2 Confidence Calibration & Two-Tier Audit Mode:** **Shipped Dec 21** — demoted 7 cold single-snapshot Solidity rules from `high` → `candidate` (keeping `vault_rounding_asymmetry` and `fork_*` at `high`), added `--min-confidence {candidate,high}` across CLI modes, plus `confidence-calibration` telemetry in `mipcode_daily_client.py` and `mipcode_fixit_harness.py status` (`34/34` tests green; caught live `solidity/sibling_guard_asymmetry/high` `0/19`, `885s` drag).
5. **Track R5 — Crash-Safe Autonomous Filing & Target 16 (`W3C PROV-DM`) + MC Card Sync:** **Shipped Dec 21** — `DurableFilingLedger` SQLite/WAL wired into `mipcode_auto_executor.py` (`24/24` self-tests incl. `os._exit(73)/(74)`), Target 16 G3 study complete (`12/12`, `0` false admits/refusals, `18/18` tests), and Mission Control target cards (`01, 07, 10, 15, 16, 20, 21`) synced with evidence and decision records.

## Part 4: Overall Engineering Lessons Learned

* **Never Compete With Native Agent Priors (`ripgrep` + `read_file`) Inside the Navigation Loop:**

  * Frontier models already excel at iterative lexical search and targeted file reads on local workspaces. Passive navigation MCP tools suffer near-zero adoption while imposing turn-over-turn schema and prompt-cache taxes. Structural tools win when placed **outside** the read loop—either upstream (compiling bounded context) or downstream at the **post-write / post-test / pre-commit seam**.

* **Graphics & Spatial Physics Are Great Design Scaffolding, Not Public UX:**

  * Mipmaps, BRDF shading, conical frustums, and MMU page faults were indispensable mental models for discovering *how* to compress graphs and enforce invariants, but exposing graphics jargon (`anisotropic_vector`, `brdf_score`) in tool schemas causes LLM hesitation and developer confusion. Keep spatial math under the hood and expose familiar developer verbs (`zoom`, `trace`, `check-git`, `audit-repo`).

* **Separate "Can the Model Find It?" From "Does the Model Know It Broke Something?":**

  * Models rarely fail because they cannot locate a symbol; they fail because after making a plausible edit and seeing green unit tests, they stop early without realizing a wrapper, subclass override, or `catch` block two files away silently dropped a parameter or zeroed a state slot.

* **Two-Stage Hybrid Architecture Beats Pure Static Analysis and Pure LLM Review:**

  * Pure static AST analysis is fast (`~5 ms`–`1.3 s`) and `$0` but sits around `48%–50%` commit precision; pure LLM diff review is noisy (`35%` precision, `46.7%` false positives on silent commits) and misses cross-file omissions not shown in the diff hunk. Using Stage 1 to silence `92%–96.5%` of changes for `$0` and feeding localized cross-file slices to Stage 2 achieves `92.3%–100%` precision for pennies.

* **Every Unaudited Line of Infrastructure Is a Liability:**

  * Auditing `monitoring.py` and `ledger.py` against real test suites (`rich`, `httpx`, `marshmallow`, `mipcode`) and 20 multi-commit PRs exposed a `Mock` crash, `PYTHONPATH` shadowing, MRO gaps, and a false hypothesis about PR-boundary WIP discharge—turning two liabilities into verified components (`90%` dynamic recall at `cap=1`, and `52.7%` hook re-alert deduplication) while eliminating `24/24` vendored/`@task` false positives.

* **Always Measure at the Actual Wire Boundary, Not Intermediate App Abstractions:**

  * In Ailchemy's `ContextManager`, assemblies that fit a `6,500 B` application cap still failed `12/12` live dispatches because intermediate `documents` + `source_documents` duplication inflated the envelope to `16.4 KB` before prompt serialization against an `8,192 B` transport limit. Accounting for the complete serialized RPC frame (`actual <= reserved <= 8,192 B`) and latching transport refusals eliminated silent failures completely.

* **Radical Empirical Honesty Is Your Strongest Distribution Asset:**

  * Preserving failed waves, retiring calibrated cohorts (`T24–T58`, `H09–H16`) whenever diagnostics inform code changes, keeping a strict wall between calibrated corpora and untouched zero-shot holdouts, never claiming unearned upstream causation (`#321`), and publishing false positives at equal visual weight on the public ledger builds immediate trust with skeptical systems engineers and auditors.

* **Contract-First Obligations Beat Speculative Inference (And Know When to Park):**

  * When open-ended TS option inference returned `0/6` across **four consecutive fresh cohorts** (`c7603d3`), parking it at G3 preserved focus for checks where a reviewer can name the expected relation, identify the establishing input, inspect what MipCode observed, and emit `unknown` whenever bindings are unresolved (OpenAPI-vs-FastAPI `92/92`, ERC-20 `allowance`, `--auth-obligations`).

* **Comparative & Named-Obligation Checks Outperform Blind Single-Snapshot Audits on Smart Contracts:**

  * A pre-registered `16`-contest blind Sherlock study showed baseline snapshot recall at `0/23` and v2.1 `sibling_guard_asymmetry` at `1/30` (`3.3%`), whereas comparing concrete pairs (`--fork-diff` vs. upstream, ABI slot tables vs. SDK clients, OpenAPI exports vs. FastAPI routes, `--auth-obligations` specs vs. handlers) achieves immediate, high-precision discrimination.

* **Never Suppress Real Bug Recall via Coarse Inheritance Heuristics:**

  * Triaging real bugs (`RAVE` on `pl.LightningModule`, `OfflineRL-Kit` on `Dataset`) proved that suppressing `parameter_sink_review` whenever a class inherits from an external library destroys verified recall; sound FP elimination handles *exact* language protocols (`@property`, `ctypes`, `abstract contract` bases, `self`-derived Rust defaults, Jinja template reads) and backs every rule with a two-sided Golden Corpus (`34/34` Must-Fire, `0/39` Must-Not-Fire) + historical commit replay (`8d2ea53`).

* **Explicit Contract-Artifact Pairs Scale Across Ecosystems, Whereas Whole-App Static Framework Reconstruction Collapses (And Keep Research Branches Off `main`):**

  * On external Python applications, trying to statically reconstruct multi-hop config forwarding (`0/10` across `SageMaker`, `LlamaIndex`, `Diffusers`, `Airflow`, etc.) or whole-app FastAPI factory/router/middleware graphs (`16/1,385` declarations recovered, `0/4` actionable alerts due to `Netflix Dispatch` middleware path consumption) collapsed simultaneously on recall and precision. Conversely, pairing source or offline execution traces against an explicit contract artifact—exported `app.openapi()` (`92/92`), pinned Anchor `idl.json` (`11/11` historical TS/Rust shape repairs across `1,583` mined revisions, `0/176` control FPs), named signer specs (`Orca` + `Marinade` `3/3`), or `forge test -vvvv --json` deployment traces (`Solady` `28/30` shared-selector edges vs. `0/30` selector-only, `42/42` target attribution)—delivers high-precision discrimination while keeping experimental corpora isolated on dedicated research branches (`codex/mipcode-1b-campaign`, `codex/anchor-history-072`) and out of published PyPI wheels.

* **Experiment Shipping Gate (Target 22 Post-Mortem Rule):**

  * Cap offline framing/ablation micro-studies at **2 follow-ups** after a mechanism wins (like Target 22's endpoint protection + source order). Once an experiment produces a clear winner—or hits diminishing returns with tied accuracy across arms—either **ship the winner straight into `src/mipdelta/`** and retire the experiment or park it explicitly. Spend remaining engineering cycles fixing live false-positive clusters and sidecar friction rather than iterating synthetic panels.