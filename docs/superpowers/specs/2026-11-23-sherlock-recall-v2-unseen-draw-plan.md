# Pre-Registered Plan: Blind 16-Contest Unseen Sherlock Snapshot-Recall Evaluation (`sibling_guard_asymmetry` v2.1)

This plan is written and committed **before** cloning or running any analyzer on any of the 16 newly drawn unseen Sherlock contests. It freezes the v2.1 engine, the paired baseline engine, the disjoint 16-contest sample, the unmodified PR #10 harness/prompts, and the evaluation measures for one blind out-of-sample measurement round.

## 1. Frozen Artifacts

- **Candidate Engine (v2.1, with `sibling_guard_asymmetry`):**
  - Branch: `feat/solidity-sibling-guard-asymmetry`
  - Frozen commit: `b7de125a9bab1e9b1a48c46e4f563afb33e550da`
  - Frozen `src/mipdelta` tree SHA: `5eccba262c007d14d43729dc782a267818e975db`
  - Default `--audit-solidity` detector set (including `sibling_guard_asymmetry` v2.1: intra-contract consensus & opposite/batch/versioned pairs, intra-library and cross-library tier-0 production `<StructType> storage` pooling, and unconditional state-sync step fingerprinting).
- **Paired Baseline Engine (without `sibling_guard_asymmetry`):**
  - Branch: `main`
  - Frozen commit: `ecdf4b0d471b8a869e746e34e3f06d54508a1308`
  - Frozen `src/mipdelta` tree SHA: `40f725219a8cbbec17659fd44eebdf3ce3bab0ab`
  - Run deterministically on the exact same 16 unseen clones to yield a zero-extra-labeling-cost paired A/B delta (`ecdf4b0` vs `b7de125`) on volume, runtime, and recall.
- **Unmodified PR #10 Harness & Prompts:**
  - Scripts in `experiments/sherlock_recall/` (`sherlock_report.py`, `build_set.py`, `match_hits.py`, `run_recall.py`, `llm.py`, `label.py`, `score.py`), unmodified from PR #10 (`main`).
  - `prompts/class_reader.md` prompt+schema key (`CLASS_SHA`): `be144c156c6cdefb4c37e7af37325b878256a65a1756743cdb6c0876c65a4107`
  - `prompts/same_defect.md` prompt+schema key (`SAME_DEFECT_SHA`): `907a0349707030c0f219a7de1187c4df7efff5d9b7fb08a04e3567421dd7fac3`
- **No-tuning rule:** `src/mipdelta` must remain byte-identical to tree `5eccba262c007d14d43729dc782a267818e975db` through the completion of this study. Any detector or threshold change made in response to these 16 contests requires a new disjoint draw from the remaining 53 eligible contests.

## 2. Strictly Disjoint Unseen 16-Contest Draw

- **Eligible parent pool:** The 89 eligible Sherlock Solidity contests (`2024-01` to `2025-12`) frozen in `results/sherlock_recall/contests.json`.
- **Excluded (PR #10 used):** All 4 dev contests + all 16 PR #10 measurement contests (`20` contests excluded).
- **Remaining strictly disjoint pool:** `69` contests, sorted alphabetically.
- **Seed & sample:** `random.Random(20261123).sample(remaining_pool, 16)` → `16` unseen contests (`53` eligible contests remain untouched for future rounds).
- **Manifests committed prior to any companion cloning:**
  - `results/sherlock_recall_v2/contests.json`
  - `results/sherlock_recall_v2/recall_set.json`

| # | Unseen Contest | H/M Findings | High | With Companion `.sol` Site | Pinned Commit |
| ---: | :--- | ---: | ---: | ---: | :--- |
| 1 | `2025-05-yearn-ybold` | 3 | 2 | 2 | `88a3b89c05` |
| 2 | `2024-04-titles` | 17 | 3 | 17 | `d7f60952df` |
| 3 | `2024-05-elfi-protocol` | 57 | 33 | 56 | `8a1a01804a` |
| 4 | `2024-03-amphor` | 5 | 3 | 3 | `6c797025ff` |
| 5 | `2024-11-teller-finance-update` | 11 | 3 | 10 | `0c8535728f` |
| 6 | `2024-11-vvv-exchange-update` | 1 | 1 | 1 | `1791f41b31` |
| 7 | `2024-11-oku` | 19 | 8 | 11 | `ee3f781a73` |
| 8 | `2025-06-symbiotic-relay` | 7 | 0 | 5 | `435a21fd81` |
| 9 | `2024-01-rio-vesting-escrow` | 1 | 1 | 1 | `2d14c2b84b` |
| 10 | `2024-08-winnables-raffles` | 8 | 3 | 6 | `81b28633d0` |
| 11 | `2024-02-optimism-2024` | 4 | 0 | 2 | `f216b0d3ad` |
| 12 | `2024-02-radicalxchange` | 3 | 1 | 1 | `459dfbfa73` |
| 13 | `2024-05-tokensoft-distributor-contracts-update` | 2 | 0 | 2 | `67edd89961` |
| 14 | `2025-04-burve` | 15 | 9 | 13 | `44cba36e2a` |
| 15 | `2024-03-woofi-swap` | 9 | 1 | 5 | `65185691c9` |
| 16 | `2024-10-morpho-x-index` | 1 | 0 | 1 | `2f125406e0` |
| | **Total** | **163** | **68** | **136** | |

## 3. Execution Stages & Measures

1. **Stage 1 — Deterministic Paired Analyzer Execution (\$0 external cost):**
   - Clone each of the 16 pinned companion commits into a disposable cache (`C:\tmp\sherlock-v2-clones`, cleaned up after Stage 1 / Stage 2).
   - Run frozen `b7de125` (`--audit-solidity --json`) → `results/sherlock_recall_v2/hits_measurement.json`.
   - Run frozen paired baseline `ecdf4b0` (`--audit-solidity --json`) → `results/sherlock_recall_v2/hits_measurement_baseline_ecdf4b0.json`.
   - Record per-contest production finding counts, `sibling_guard_asymmetry` counts, advisory UTF-8 byte lengths (all must be `<= 250 B`), wall times, and deterministic URL-site candidate counts (`match_hits.candidates_for`).
2. **Stage 2 — Blind Class Labeling & Same-Defect Verification (Requires Operator Confirmation for Claude CLI Subscription Quota):**
   - Run `experiments/sherlock_recall/label.py` on `results/sherlock_recall_v2` via Claude Code CLI (`2.1.322`, Reader A `claude-sonnet-5-5` low, Reader B `claude-haiku-5-5` low, Tie-breaker `claude-opus-5-5` medium, Same-defect `claude-sonnet-5-5` medium; ~326 base class calls + tie-breaks + candidate same-defect calls).
   - Operator human spot-check on every `same_defect` hit (`agree` / `disagree`).
3. **Measures & Reporting:**
   - **Primary (strict PR #10 parity):** Unmodified `match_hits.py` + `score.py` on `hits_measurement.json` (`b7de125`): class coverage, miss-bucket ranking, in-class snapshot recall (`full_human` headline + Wilson 95% CI, alongside `strict` and `full`), and paired delta vs `hits_measurement_baseline_ecdf4b0.json` (`ecdf4b0`), especially on `sibling_guard_asymmetry`-tagged findings.
   - **Secondary diagnostic (inline-snippet gap audit):** Logged separately without altering primary recall — checks whether any `sibling_guard_asymmetry` finding matches an inline-quoted function name in `Root Cause` / `Code Snippet` / `Attack Path` whose file lacked a GitHub permalink in `sites` (the dev-set `2024-06-new-scope:M-5` pattern).
   - **Precision & volume guard:** Report total production findings and `sibling_guard_asymmetry` volume per contest (and per 10k production LOC) alongside recall to verify no volume explosion on unseen code.
