![MipCode — Seam & Boundary Analyzer](docs/mipcodeseamimg.webp)

# MipCode

[![CI](https://github.com/Nitefawkes/mipcode/actions/workflows/ci.yml/badge.svg)](https://github.com/Nitefawkes/mipcode/actions/workflows/ci.yml) [![PyPI](https://img.shields.io/pypi/v/coherion-mipcode.svg)](https://pypi.org/project/coherion-mipcode/) [![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://pypi.org/project/coherion-mipcode/) [![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)

**MipCode (`mip-delta`)** is a zero-dependency static seam and contract analyzer for **Python**, **Solidity**, and **Solana/Anchor**. It catches silent cross-file omissions that pass type checkers and unit tests—such as wrappers that accept an option and fail to forward it, unread `self.<param>` configuration stores, override signature drift, Solidity fork guard regressions, and asymmetric Anchor account constraints.

Run it before a commit, on a PR, after a merge, or cold against a resting codebase. Most clean changes produce `0 B` output; treat Stage-1 findings as prompts for review.

## Quick start

Requires Python 3.10+ (zero third-party runtime dependencies).

```sh
python -m pip install coherion-mipcode

mip-delta --check-git --root . --json          # Python diff vs HEAD
mip-delta --check-merge --root . --json        # Broken cross-branch merges
mip-delta --audit-repo --root . --json         # Cold Python snapshot audit
mip-delta --audit-solidity --root contracts/   # Solidity structural & sibling audit
mip-delta --fork-diff --upstream up/ --root .  # Solidity fork-vs-upstream diff
mip-delta --audit-anchor --root programs/      # Solana/Anchor constraint asymmetry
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

| Mode | Target | Key Detectors | External Tools Required |
| :--- | :--- | :--- | :--- |
| `--check-git` / `--check-merge` | Python diffs & merges | Required-arg, wrapper forwarding, dead `self.<attr>`, override, exception/return contracts | `git` (`--run-pytest` optional on 3.12+) |
| `--audit-repo` | Python at rest | `delegating_wrapper_review`, `parameter_sink_review`, `override_signature_review` | None |
| `--audit-solidity` | Solidity contracts | `try_catch_sink_review`, `state_sink_review`, `parameter_sink_review`, `sibling_guard_asymmetry` | None (zero `solc`) |
| `--fork-diff` | Forked Solidity vs upstream | `fork_dropped_guard`, `fork_dropped_sync`, `fork_sync_order_shift`, `fork_rounding_shift` | None (research preview) |
| `--audit-anchor` | Solana / Anchor Rust | `anchor_sibling_constraint_asymmetry` (`has_one`, `seeds`, `Signer`, `mut`, flag guards) | None (research preview) |

**Empirical highlights:**
- **Quiet by default:** `93.1%–97.4%` silent across `1,045` contract-changing Python commits (`96.5%` post-fix baseline), `91.7%` (`22/24`) silent across mature Python cold audits (`5,708` files, `1.36 s` median), and `87.5%` (`7/8`) on the frozen `v0.6.4` Solidity holdout (`8/8` on `v0.6.7` after multi-line `@deprecated` / `slither-disable-next-line` support).
- **Verified real-world catches:** Flagged real omissions fixed or filed in `httpx#3023`, `scrapy#7730`, [`Textualize/rich#3301`](https://github.com/Textualize/rich/issues/3301), [`Textualize/trogon#131`](https://github.com/Textualize/trogon/pull/131), [`feyninc/chonkie#691`](https://github.com/feyninc/chonkie/issues/691), [`Azure-Samples/ai-rag-chat-evaluator#192`](https://github.com/Azure-Samples/ai-rag-chat-evaluator/issues/192), `openzeppelin-community-contracts` ([`#276`](https://github.com/OpenZeppelin/openzeppelin-community-contracts/pull/276), [`#277`](https://github.com/OpenZeppelin/openzeppelin-community-contracts/pull/277#issuecomment-6907989982), [`#321`](https://github.com/OpenZeppelin/openzeppelin-community-contracts/issues/321)), and [`Strata-Markets/contracts#20`](https://github.com/Strata-Markets/contracts/issues/20).
- **Two-stage precision (`--review`):** Stage-1 AST alone sits at `22.1%–48.6%` useful precision (`mypy` covers stale calls as well or better, while missing optional parameter omissions). Opt-in Stage-2 Haiku triage (`--review`, via `ANTHROPIC_API_KEY` or `claude` CLI) runs only on flagged changes, lifting useful precision to **`92.3%`** (`0/30` silent-control FPs, `$0.0882` across 67 commits; `100%` kept precision for `$0.009854` in cold audits)—outperforming unguided Haiku diff review (`35.0%` precision, `14/30` silent FPs).
- **Dynamic & session options:** `--run-pytest` adds PEP 669 call edges (`+5.26%` cold / `+14.17%` warm overhead, `90.0%` mutation recall); `--ledger` deduplicates open sites across agent edits and pushes (`52.7%–66.2%` fewer repeat alerts, `0` anchor churn).

## Where to run it

- **Before a commit:** Add [`.pre-commit-hooks.yaml`](.pre-commit-hooks.yaml) (`rev: v0.6.7`, `id: mip-delta`) and `--waive` intentional sites (see [usage guide](docs/usage.md#run-before-a-commit)).
- **On a pull request:** Pin the [MipCode PR Caller Check on GitHub Marketplace](https://github.com/marketplace/actions/mipcode-pr-caller-check) or [`action.yml`](action.yml) (`--format github`, workflow example in [usage guide](docs/usage.md#run-on-a-pull-request)).
- **After a merge:** Run `mip-delta --check-merge` (auto-resolving `MERGE_HEAD`, `HEAD^1`/`HEAD^2`, or `--base-ref`) for conflict-free broken merges ([usage guide](docs/usage.md#check-a-merge)).

## With coding agents

*(Looking for v0.5? MipCode began as an experimental MCP architectural-mipmap server in [`src/mipcode/`](src/mipcode/) and [`src/semantic_lod/`](src/semantic_lod/); benchmarks showed custom navigation tools lost to `ripgrep`, so v0.6+ pivoted to post-edit `mip-delta`—see [`docs/release-notes-v0.6.md`](docs/release-notes-v0.6.md).)*

Agents often stop early when edited files compile and unit tests stay green; frontier models with `ripgrep` already cover local tasks well ([pilot](results/pilot/README.md)), while `mip-delta` acts as a silent post-edit/pre-commit safety net. See [`SKILL.md`](SKILL.md), experimental [Claude Code hooks](docs/usage.md#run-as-claude-code-hooks), and public discovery endpoints ([`coherion.net/mipcode`](https://coherion.net/mipcode), [`llms.txt`](https://coherion.net/mipcode/llms.txt), [`skill.md`](https://coherion.net/mipcode/skill.md), [`findings.json`](https://coherion.net/mipcode/findings.json)).

## Benchmarks and docs

- **Guides & Architecture:** [Usage guide](docs/usage.md) · [v0.6 release notes](docs/release-notes-v0.6.md) · [Engineering article](docs/engineering_blog_post_mipdelta.md) · [Docs index](docs/README.md)
- **Evaluations:** [Cold repo audit](results/cold_audit/README.md) · [Solidity & Web3 evaluation](results/solidity_bounty/README.md) · [Two-stage `--review` sieve](results/two_stage_sieve/README.md) · [`--run-pytest` & ledger audit](results/audit_rt_ledger/README.md) · [Held-out R1](results/held_out/README.md) / [R2](results/held_out/round2/README.md) / [Regression](results/held_out/regression/README.md) · [History replay](results/history_replay/README.md) · [Evidence index](results/v2_delta_readout/README.md) · [One-shot brief pilot](results/one_shot/README.md)

```sh
python -m pip install -e ".[test]"
python -m pytest tests -q
```

[Apache 2.0 license](LICENSE)
