![MipCode — Seam & Boundary Analyzer](docs/mipcodeseamimg.webp)

# MipCode

[![CI](https://github.com/Nitefawkes/mipcode/actions/workflows/ci.yml/badge.svg)](https://github.com/Nitefawkes/mipcode/actions/workflows/ci.yml) [![PyPI](https://img.shields.io/pypi/v/coherion-mipcode.svg)](https://pypi.org/project/coherion-mipcode/) [![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://pypi.org/project/coherion-mipcode/) [![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)

**MipCode (`mip-delta`)** is a static seam and contract analyzer for **Python**, **Solidity**, **Solana/Anchor**, and optional **Rust** (`[ast]`), plus opt-in contract-first comparators (`[api]`, `[auth-evidence]`). Its core ships with zero third-party runtime dependencies and catches silent cross-file omissions that pass type checkers and unit tests—such as wrappers that accept an option and fail to forward it, unread `self.<param>` configuration stores, override signature drift, Solidity fork/rounding regressions, OpenAPI-to-FastAPI schema mismatches, and asymmetric Anchor account or signer constraints.

Run it before a commit, on a PR, after a merge, or cold against a resting codebase. Most clean changes produce `0 B` output; treat Stage-1 findings as prompts for review (emitted findings explicitly carry `"high"` vs. `"candidate"` confidence tiers and remain hypotheses until runtime proof).

## Quick start

Requires Python 3.10+ (zero third-party runtime dependencies for the core analyzer; install `[ast]`, `[api]`, or `[auth-evidence]` only for those opt-in modes).

```sh
python -m pip install coherion-mipcode

mip-delta --check-git --root . --json          # Python diff vs HEAD
mip-delta --check-merge --root . --json        # Broken cross-branch merges
mip-delta --audit-repo --root . --json         # Cold Python snapshot audit
mip-delta --audit-solidity --root contracts/   # Solidity structural, sibling & ERC-4626 checks
mip-delta --fork-diff --upstream up/ --root .  # Solidity fork-vs-upstream diff
mip-delta --audit-anchor --root programs/      # Solana/Anchor constraint & unchecked-account checks
mip-delta --audit-rust --root crates/          # Rust trait/option delegation checks (requires [ast])
mip-delta --audit-anchor --root programs/ --auth-obligations obligations.json  # Named signer/role proofs ([auth-evidence])
```

Try the bundled candidate check from a MipCode checkout (expects `required_keyword_missing` at `consumer.py:5`):

```sh
mip-delta --root examples/contract-delta/before --write-path formatter.py --candidate-file examples/contract-delta/after/formatter.py
```

## What it catches

In `httpx` (#1624, fixed in #3023), `Client(http1=False)` forwarded `http1=http1` everywhere except `AsyncClient._init_proxy_transport`—valid Python typing that `mypy` passes silently:

```diff
     def _init_proxy_transport(
         self, proxy: Proxy, verify: VerifyTypes = True, cert: CertTypes = None,
+        http1: bool = True,
         http2: bool = False, limits: Limits = DEFAULT_LIMITS, trust_env: bool = True,
     ) -> AsyncBaseTransport:
-        return AsyncHTTPTransport(verify=verify, cert=cert, http2=http2, limits=limits, trust_env=trust_env, proxy=proxy)
```

```text
[mip-delta] httpx/_client.py:1402 parameter_sink_review[static] AsyncClient._init_proxy_transport (new parameter http1 is not read in the function body; verify its intended behavioral sink)
```

| Mode | Target | Key Detectors | External Tools / Extras |
| :--- | :--- | :--- | :--- |
| `--check-git` / `--check-merge` | Python diffs & merges | Required-arg, wrapper forwarding, dead `self.<attr>`, override, exception/return contracts | `git` (`--run-pytest` optional on 3.12+) |
| `--audit-repo` | Python at rest | `delegating_wrapper_review`, `parameter_sink_review`, `override_signature_review` (with caller/config proof tiers & coverage badges) | None |
| `--audit-solidity` | Solidity contracts | `try_catch_sink_review`, `state_sink_review`, `parameter_sink_review`, `sibling_guard_asymmetry`, `vault_rounding_asymmetry` | None (zero `solc`) |
| `--fork-diff` | Forked Solidity vs upstream | `fork_dropped_guard`, `fork_dropped_sync`, `fork_sync_order_shift`, `fork_rounding_shift` | None |
| `--audit-anchor` | Solana / Anchor Rust | `anchor_sibling_constraint_asymmetry`, `anchor_unchecked_account_asymmetry` (`has_one`, `seeds`, `Signer`, `mut`, `remaining_accounts`) | None |
| `--audit-rust` | General Rust crates | `rust_trait_delegation_omission`, `rust_unused_builder_option`, `rust_option_match_omission`, `rust_default_input_delegation` | `[ast]` (`tree-sitter-rust`) |
| `--auth-obligations` | Anchor / Solidity roles | Named signer/role proofs (abstain-safe `unknown` when context is withheld) | `[auth-evidence]` |
| `mipdelta.api_contract` | OpenAPI ↔ FastAPI | Schema-to-handler parameter & route registration drift (`--python-nested`) | `[api]` (`fastapi`, `pydantic`, `pyyaml`) |

**Empirical highlights:**
- **Quiet by default:** `93.1%–97.4%` silent across `1,045` contract-changing Python commits (`96.5%` post-fix baseline), `91.7%`–`92.0%` silent across cold Python sweeps, `0` `vault_rounding_asymmetry` FPs across OpenZeppelin, Solmate, Euler EVK, Yearn, and `8/8` DeFi holdout repos, `0` parse errors across `591` Solana/Anchor `.rs` files (Marinade, Kamino, Raydium, Jito), and `23 → 1` (`-95.7%`) alert reduction on `alloy` (`435` Rust files).
- **Verified real-world catches & public ledger:** Flagged real bugs fixed or confirmed upstream in [`pypa/bandersnatch#2425`](https://github.com/pypa/bandersnatch/issues/2425) (merged in [`#2427`](https://github.com/pypa/bandersnatch/pull/2427)), [`CZ-NIC/pyoidc#915`](https://github.com/CZ-NIC/pyoidc/issues/915), `httpx#3023`, `scrapy#7730`, [`Textualize/rich#3301`](https://github.com/Textualize/rich/issues/3301), [`Textualize/trogon#131`](https://github.com/Textualize/trogon/pull/131), [`feyninc/chonkie#691`](https://github.com/feyninc/chonkie/issues/691), [`Azure-Samples/ai-rag-chat-evaluator#192`](https://github.com/Azure-Samples/ai-rag-chat-evaluator/issues/192), `openzeppelin-community-contracts` ([`#276`](https://github.com/OpenZeppelin/openzeppelin-community-contracts/pull/276), [`#277`](https://github.com/OpenZeppelin/openzeppelin-community-contracts/pull/277#issuecomment-6907989982), [`#321`](https://github.com/OpenZeppelin/openzeppelin-community-contracts/issues/321)), [`Strata-Markets/contracts#20`](https://github.com/Strata-Markets/contracts/issues/20), `ultralytics/yolov3`, `acids-ircam/RAVE`, `across-protocol/contracts`, `tinytuya`, `OfflineRL-Kit`, and OpenAPI/FastAPI mismatches (`92/92` routes bound, `3` HTTP 422 bugs). Every evaluated finding and false report is published at [`coherion.net/mipcode/ledger`](https://coherion.net/mipcode/ledger).
- **Precision loop, `--review` & mutation oracles:** Opt-in Stage-2 micro-triage (`--review`, via `GEMINI_API_KEY`/`GOOGLE_API_KEY` or `OPENAI_API_KEY`) prioritizes real omissions and suppresses false alarms (historical Experiment 1 achieved `92.3%` commit precision, `0/30` silent-control FPs, `$0.0882` across 67 commits; `100%` kept precision for `$0.009854` in cold audits). Weekly Fix-It sprints lock recall with a 122-case two-sided Golden Corpus (`mipdelta.precision_controls` `65,536`-input mutation checks and `mip-precision` shadow telemetry).
- **Dynamic & session options:** `--run-pytest` adds PEP 669 call edges (`+5.26%` cold / `+14.17%` warm overhead, `90.0%` mutation recall); `--ledger` deduplicates open sites across agent edits and pushes (`52.7%–66.2%` fewer repeat alerts, `0` anchor churn).

## Where to run it

- **Before a commit:** Add [`.pre-commit-hooks.yaml`](.pre-commit-hooks.yaml) (`rev: v0.7.6`, `id: mip-delta`) and `--waive` intentional sites (see [usage guide](docs/usage.md#run-before-a-commit)).
- **On a pull request:** Pin the [MipCode PR Caller Check on GitHub Marketplace](https://github.com/marketplace/actions/mipcode-pr-caller-check) or [`action.yml`](action.yml) (`check-git`, `check-merge`, `audit-repo`, `audit-solidity`, `audit-anchor`, `audit-rust`, `--auth-obligations`, emitting GitHub warning annotations + Target 21 telemetry outputs `status`, `findings-count`, `parse-error-count`, `wall-ms`, `telemetry-path`).
- **After a merge:** Run `mip-delta --check-merge` (auto-resolving `MERGE_HEAD`, `HEAD^1`/`HEAD^2`, or `--base-ref`) for conflict-free broken merges ([usage guide](docs/usage.md#check-a-merge)).

## With coding agents

*(Looking for v0.5? MipCode began as an experimental MCP architectural-mipmap server in [`src/mipcode/`](src/mipcode/) and [`src/semantic_lod/`](src/semantic_lod/); benchmarks showed custom navigation tools lost to `ripgrep`, so v0.6+ pivoted to post-edit `mip-delta`—see [`docs/release-notes-v0.6.md`](docs/release-notes-v0.6.md).)*

Agents often stop early when edited files compile and unit tests stay green; frontier models with `ripgrep` already cover local tasks well ([pilot](results/pilot/README.md)), while `mip-delta` acts as a silent post-edit/pre-commit safety net. See [`SKILL.md`](SKILL.md), experimental [agent lifecycle hooks](docs/usage.md#run-as-agent-hooks), and public discovery endpoints ([`coherion.net/mipcode`](https://coherion.net/mipcode), [`llms.txt`](https://coherion.net/mipcode/llms.txt), [`skill.md`](https://coherion.net/mipcode/skill.md), [`findings.json`](https://coherion.net/mipcode/findings.json)).

## Benchmarks and docs

- **Guides & Architecture:** [Usage guide](docs/usage.md) · [Fix-It precision loop](docs/fixit_precision_loop.md) · [v0.6 release notes](docs/release-notes-v0.6.md) · [Engineering article](docs/engineering_blog_post_mipdelta.md) · [Docs index](docs/README.md)
- **Evaluations:** [Cold repo audit](results/cold_audit/README.md) · [Solidity & Web3 evaluation](results/solidity_bounty/README.md) · [Sherlock snapshot recall](results/sherlock_recall/README.md) · [Sink qualification](results/sink_qualification/README.md) · [Two-stage `--review` sieve](results/two_stage_sieve/README.md) · [`--run-pytest` & ledger audit](results/audit_rt_ledger/README.md) · [Held-out R1](results/held_out/README.md) / [R2](results/held_out/round2/README.md) / [Regression](results/held_out/regression/README.md) · [History replay](results/history_replay/README.md) · [Evidence index](results/v2_delta_readout/README.md) · [One-shot brief pilot](results/one_shot/README.md)

```sh
python -m pip install -e ".[test]"
python -m pytest tests -q
```

[Apache 2.0 license](LICENSE)
