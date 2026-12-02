# Why We Stopped Trying to Beat ripgrep for Coding Agents

For a few months, we were sure coding agents needed a better way to search code.

Watching an LLM work inside a repository with `ripgrep` (`rg`) and file reads looks clumsy at first. It greps for a function name, gets forty hits, opens three files it didn't need, and eventually lands on the right call site. As systems engineers, our instinct was to give the model a structural index. We built custom tools (`mip_open`, `mip_impact`, `mip_refs`) so it could query call graphs, symbol definitions, and impact trees directly.

Then we ran controlled, head-to-head benchmarks against plain `rg` plus `read_file`, and the results humbled us. 

On routine single-file edits, a frontier model with nothing but `rg` and `read_file` was already fast, cheap, and accurate. The custom tools made things worse. Once an agent had extra navigation tools, it used them, or spent tokens deciding whether to, even on a three-line bugfix. We called this the **local-edit tax**. We were adding friction to ordinary edits in exchange for help on cross-file contract changes.

At that point we had two options: keep tuning tool descriptions and hope to beat `rg` at search, or read the failure transcripts and work out what was actually going wrong. 

We read the transcripts.

---

## The Failure Mode We Kept Seeing: Premature Completion

When we went through the transcripts where `gpt-6.1-sol` (running in Codex) failed our multi-file tasks, the pattern was clear. The model rarely failed because it couldn't use `rg`. When it knew a caller existed, it found the caller and fixed it. 

Where it went wrong was **stopping too early**.

One example from the real 22-file source tree of `pypa/packaging` (the standard library that parses `pip` requirements) shows the dynamic clearly. We asked the agent to update `parse_requirement` in `packaging/_parser.py` so that whitespace-only strings raise a dedicated `EmptyRequirementError` instead of a generic syntax error.

In our control run (Arm A, using standard `rg`, `read`, and `write`), the agent did three things:
1. It read `packaging/errors.py` and added `class EmptyRequirementError(Exception)`.
2. It read `packaging/_parser.py` and raised the new error when the input was empty.
3. It declared the task done and finalized.

The run took 41.39 seconds, and the diff looked clean. It was also broken at the public caller. 

Two files over, `packaging/requirements.py:102` wraps `_parse_requirement(requirement_string)` in a narrow `try ... except ParserSyntaxError:` block so it can re-raise a user-facing `InvalidRequirement`. `EmptyRequirementError` didn't inherit from `ParserSyntaxError`, and nobody had added it to that `except` clause. Calling `Requirement("   ")` let an internal exception escape straight through the public API.

The agent didn't fail because `rg` couldn't find `_parse_requirement`. It failed because the local edit looked complete, so **it never ran the search**.

Across our contract-change tasks, we saw four recurring kinds of silent drift:
1. **Return and exception drift.** A function starts returning a 3-tuple where callers unpack two values (`a, b = verify_token()`), or raises a new exception that slips past a caller's narrow `try/except`.
2. **Wrapper and subclass drift.** Someone adds `base_iri=None` to `Graph.parse()`, but `ConjunctiveGraph.parse()` overrides or wraps it without forwarding the argument.
3. **Callback and descriptor tables.** A required keyword-only argument (`*, strict: bool`) goes onto `dump_header` in `werkzeug/http.py`. Direct calls get updated, but `header_property(..., dump_func=dump_header)` in `werkzeug/sansio/response.py` passes `dump_header` as a bare reference, so that binding goes stale.
4. **Dynamic dispatch and chained attributes.** A change to `NTSerializer.serialize` or `OptionValidator.validate` breaks callers that reach it through a plugin registry (`plugin.serialize(...)`, `v.validate(...)`) or a multi-hop chain like `self.session.token_store.issue(...)`.

The test suite misled the agent, too. In the dynamic plugin tasks, the agent ran the configured unit tests after changing `NTSerializer.serialize`. The existing tests called `exporter.serialize("nt", triples)` with the old default arguments, so the command exited with `exit_code=0`. Green tests convinced the agent it was finished. Passing the new `base_iri` argument through `GraphExporter.serialize` would have crashed with a `TypeError`.

---

## What We Changed: Remove the Search Tools, Watch the Write and Test Steps

Once we framed the problem as premature completion after a contract-changing edit, the architecture flipped upside down:

1. We removed the custom `mip_*` search tools from the agent's prompt entirely. It uses `rg`, `read`, `write`, and `test` as usual.
2. We attached a delta detector, `mipdelta`, to the `write` and `test` responses. Each time the agent writes a file, `mipdelta` compares the file's AST before and after the edit against a warm in-memory symbol index.
3. It stays quiet unless something matters. If the edit doesn't change a tracked contract, the output gains zero bytes.
4. If the edit opens a candidate cross-file seam, `mipdelta` appends one advisory line of at most 250 UTF-8 bytes. The line names the affected consumer's file and line, the detector, a provenance tag (`[static]`, `[rt-obs]`, or `[type-cand]`), and the specific mismatch evidence when there is room.

For the packaging failure, the `write` response came back with 197 extra bytes at the bottom:

```text
[mip-delta] packaging/requirements.py:102 exception_contract_review[static] parse_requirement (parse_requirement newly raises EmptyRequirementError, bypassing caller try/except (ParserSyntaxError))
```

The advisory points at one specific failure: the new exception gets past this caller's handler. That gives the agent a concrete reason to keep working before it finalizes.

---

## Going Beyond Pure Static Analysis

Pure AST diffing catches direct calls, subclass overrides, and callback tables like `header_property(..., dump_header)`. It stays silent when a callback is already wrapped in a `lambda` or `functools.partial`, and it can't always resolve the receiver of a method call. We added two more sources of evidence.

**Runtime observation (`[rt-obs]`).** Python 3.12 added [PEP 669](https://peps.python.org/pep-0669/), `sys.monitoring`, an efficient hook into VM events. We wrote a small `sitecustomize` collector, `mipdelta.monitoring`, that switches on when the agent runs tests. When a repo function calls a method on an object, the collector logs an edge: the caller's file and line, the receiver's runtime type, and the method name. Each call site is capped to keep overhead down, trading completeness for speed.

When a test command finishes, `mipdelta` reads the runtime edges from that run and re-checks any files the agent already changed in the session.

In the `rdflib_pkg` plugin task (OSS05), the agent added `*, base_iri=None` to `NTSerializer.serialize` and ran the unit tests. They passed with `exit_code=0` because they only exercised the default call. The control arm saw green and finished. The `mipdelta` arm got the same passing test run, but `sys.monitoring` had recorded `GraphExporter.serialize` in `rdflib_pkg/exporter.py:7` calling `NTSerializer.serialize` during that run. Below the passing test output, `mipdelta` added:

```text
[mip-delta] rdflib_pkg/exporter.py:7 delegating_wrapper_review[rt-obs] GraphExporter.serialize (delegating wrapper GraphExporter.serialize calls NTSerializer.serialize without forwarding optional parameter base_iri)
```

The agent opened `rdflib_pkg/exporter.py`, forwarded `base_iri`, and passed the post-episode oracle.

**Stub-typed chains (`[type-cand]`).** When a workspace includes `.pyi` stubs or inline attribute annotations, `mipdelta` reads them and folds attribute and return types into its symbol resolver. We tested this on a 109-file `docutils` workspace with benchmark-supplied stubs (OSS07) and a 9-file `web_pkg` fixture (OSS08). When the agent modified `Reporter.attach_observer` or `TokenStore.issue`, `mipdelta` followed typed chains like `self.document.reporter.attach_observer` and flagged `docutils/parsers/__init__.py:87` and `web_pkg/views.py:5`.

---

## Early Synthetic and Codex Benchmarks

In paired evaluations with `codex-cli` (`gpt-6.1-sol`) across 14 tasks (28 episodes):
- Arm A (standard `rg`, `read`, `write`, `test`) passed **8/14** tasks.
- Arm B (same tools + 250-byte advisory) passed **14/14** tasks.
- On routine local edits, Arm B added **0 bytes** of overhead.
- In all 9 tasks where `mipdelta` triggered, the agent subsequently edited the flagged file.

To isolate whether the advantage came from repository analysis or simply interrupting the agent after a contract change, we built **Arm R**, a generic contract reminder that fires on any signature change without repository analysis:

```text
[reminder] Contract change detected in this file: before finalizing, check callers, delegating wrappers, subclass overrides, return unpackers, and try/except handlers across the repository.
```

On the six tasks Arm A had failed, Arm R recovered 5 of 6, but used 22.0% more calls and 14.4% more returned bytes than Arm B. The reminder proved that a well-timed interrupt has enormous value on its own—and set the stage for testing whether the engine generalized beyond our development fixtures.

---

## The Reality Check: 10 Unseen Repositories and 1,045 Commits

Constructed benchmarks and development fixtures will always overstate real-world performance. To test what `mipdelta` actually does on code nobody tuned it on, we froze the engine, wrote pre-registered evaluation plans, and replayed the tool over 800 non-merge commits across **10 mature, independently maintained open-source repositories**:
- **Round 1:** `attrs`, `httpx`, `marshmallow`, `rich`, `mkdocs`
- **Round 2:** `requests`, `urllib3`, `pytest`, `scrapy`, `paramiko`

Across all 10 repositories, there were **1,045 commits that altered a function's contract**.

### 1. It is quiet
Across the 10 repositories, the default check stayed silent on **1,008 of 1,045 contract-changing commits (96.5% silence)**. It does not spam the author on everyday refactorings.

### 2. When it reports, roughly half the flagged commits are actionable
Across those 1,045 commits, the tool flagged 37 commits. Independent model and human readers adjudicating each site found that **18 of the 37 flagged commits (48.6%) contained a real omission or a site well worth a reviewer's look**.

### 3. It caught real, unforced omissions in mature software
These were not synthetic tasks. These were commits that had already passed peer review and landed in production upstream repositories:
- **`paramiko` (`AgentKey.sign_ssh_data`):** An author added an `algorithm` parameter and never read it in the body, continuing to sign with SHA-1 when SHA-2 was requested (a subtle crypto/security bug, fixed upstream the very next commit).
- **`paramiko` (`SSHClient.connect` / `Transport.__init__`):** Accepted and documented `disable_algorithms` but forgot to forward it to the transport layer (fixed 2–3 commits later).
- **`scrapy` (`FeedExporter.item_scraped`):** A helper function was converted from synchronous to `async`. A caller stored the unstarted coroutine object instead of scheduling or awaiting it, silently dropping batch flushes during crawls (fixed upstream in #7730).
- **`httpx` (`AsyncClient._init_proxy_transport`):** The synchronous client forwarded a new `http1` parameter, while the async client accepted it and dropped it (fixed upstream in #3023).
- **`rich` (`Traceback.__init__`):** A caller passing options to `Traceback` had five locals parameters (`locals_max_length`, `locals_max_string`, `locals_max_depth`, `locals_hide_dunder`, `locals_hide_sunder`) silently ignored because `__init__` forwarded only `show_locals` to `self.extract(...)`. Furthermore, recursive `ExceptionGroup` unwrapping on Python 3.11 dropped string and depth limits. **This bug was still unpatched in `rich` today.** We verified it with a standalone reproduction script and reported the details on [Textualize/rich#3301](https://github.com/Textualize/rich/issues/3301).

---

## What a Type Checker Does—and What It Misses

A natural question is: *why not just run `mypy` or `pyright` in a hook or CI check?*

To answer that rigorously, we built an automated stale-file recall harness (`experiments/recall_mutation/typecheck_baseline.py`) and ran `mypy 2.4.1` on 428 ground-truth mutation sites across the evaluated repositories.

The results showed a clear architectural division:

1. **Where `mypy` wins:** For broken calls to removed or renamed functions, `mypy` catches the broken top-of-file import in typed codebases. In our recall corpus, `mypy` reported 70 of 81 unique-name breaking/removed sites, compared to 67 for `mipdelta`. (At the exact call line, `mypy` reported only 8 of 81, because flagging the import binds the name to `Any` and silences errors at downstream function calls; `mipdelta` names each downstream call site directly.)
2. **Where `mypy` is blind:** Every single one of the real upstream omissions we found in `httpx`, `paramiko`, `scrapy`, and `rich` was **100% type-correct Python**. Omitting an optional keyword parameter (`http1=...`, `disable_algorithms=...`, `locals_max_string=...`) from a wrapper or override is valid typing. Unit tests passed because existing tests exercised the default path. `mypy` recall on those real upstream bugs was **0% by definition**.

In short: type checkers enforce static type contracts. They do not enforce **semantic propagation**—ensuring that a parameter accepted at layer A actually reaches the sink at layer B.

---

## What We Learned from a $2.31 Live Pilot

With real upstream omissions in hand, we designed a live pilot using `claude-opus-5-5` running headlessly in isolated repository clones. We built tickets matching the exact omissions that human maintainers of `rich` and `httpx` had shipped.

The pilot plan included a strict stopping rule: if the unaided frontier model did not make the omission on baseline tasks, stop immediately rather than spending the $50 evaluation budget.

We ran Stage 1 (six episodes, two per task, unaided with standard tools and no hooks). Two independent graders evaluated the resulting patches blind.

**The unaided model covered the missing forwarding in 6 out of 6 episodes.** 
Total spend: **$2.31**.

Why did the model succeed where human maintainers slipped? In a focused 1-minute edit on a short ticket, a frontier model proactively grepped for callers of the function it was editing before declaring victory. It didn't experience the context fatigue, split attention, or multi-day PR sprawl that human maintainers face.

That was a clarifying result: **the primary failure mode is not a frontier model on a 1-minute, single-ticket task.** 

The failure mode occurs when humans or agents work across **long, multi-file sessions, refactorings, and PR boundaries** where subtle optional parameter drops and unawaited coroutines pass code review and green CI checks unnoticed.

---

## Two-Stage Precision Sieve (Optional LLM Micro-Triage)

Once deterministic AST checks stay silent on 96.5% of contract-changing commits and surface half the flagged ones as useful (~48.6% precision), the obvious next question is: *why not skip the AST detector and just ask a cheap, fast LLM to inspect every git diff?*

We tested that head-to-head in [Experiment 1](../results/two_stage_sieve/README.md) across `N = 67` blinded commits from the `f4361fd` replay (`37` flagged commits — `13` real omissions, `5` review-worthy, `19` false-only — plus `30` silent contract-changing controls, three per repository, with `--tools ""` isolation):

| Arm | Flagged Kept (`R+RW+F+S`) | Useful Prec | Strict Prec | Real Recall (`/13`) | Silent FP (`/30`) | LLM Calls | Nominal Cost |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| **Arm A:** `mip-delta` deterministic (`f4361fd`) | `13+5+19+0 = 37` | 48.6% | 35.1% | 13/13 (100.0%) | 0/30 (0.0%) | 0 | `$0.0000` |
| **Arm B:** Two-stage (`mip-delta` + `--review` Haiku, keep) | `10+2+1+0 = 13` | **92.3%** | **76.9%** | 10/13 (76.9%) | **0/30 (0.0%)** | 37 | `$0.0882` |
| **Arm C:** Unguided Haiku on diff (`confirm` + `review_worthy`) | `11+3+12+14 = 40` | 35.0% | 27.5% | 11/13 (84.6%) | **14/30 (46.7%)** | 67 | `$0.1367` |
| **Arm C (strict):** Unguided Haiku (`confirm_omission` only) | `6+1+2+0 = 9` | 77.8% | 66.7% | **6/13 (46.2%)** | 0/30 (0.0%) | 67 | `$0.1367` |

The failure modes are complementary, and running Stage 1 before Stage 2 fixes both:
- **Unguided diff review cannot navigate the noise/recall cliff alone.** When Haiku is allowed to warn on `review_worthy` contract changes (Arm C), it flags **46.7% (`14/30`) of clean silent commits** (`35.0%` precision). When restricted to `confirm_omission` only (`Arm C strict`), silent false positives drop to zero, but **real-omission recall collapses to 46.2% (`6/13`)** — missing `httpx#3023` (`AsyncClient._init_proxy_transport`) and similar silent drops.
- **Stage 1 gives Stage 2 pinned cross-file targets and `$0` silence everywhere else.** Because `mip-delta` names the exact unedited caller/override/wrapper and supplies only bounded post-change site snippets (`~$0.0024` per flagged commit), Haiku triage suppresses **94.7% (`18/19`)** of Stage-1 false alarms and raises flagged precision to **92.3%** (`100.0%` useful precision / `9/13` real recall on `confirm_omission` alone).

Following Experiment 1, we shipped that flow behind `mip-delta --review` (zero external dependencies: uses `ANTHROPIC_API_KEY` over stdlib `urllib` or local `claude -p`, costing `$0` whenever Stage 1 is silent) and landed three follow-on refinements verified offline: demoting `state_field_review` to opt-in (`37 -> 36` flagged commits across the 8,000-commit replay, `50.0%` precision, zero recall loss), detecting dead `self.<param>` attribute stores (`0` new false positives across 8,000 commits while pinning `rich:c856e6b46901` and `urllib3:52392654b301`), and broadening the `--review` async rubric to catch eager-to-deferred timing shifts (`scrapy:9bfa58e36cca`).

---

## Auditing the Runtime Observer & Ledger (Experiment 2)

A lean tool should either justify every subsystem on real repositories or delete it. In [Experiment 2](../results/audit_rt_ledger/README.md), we audited our two stateful/runtime subsystems at `$0` API cost against real test suites (`marshmallow`, `rich`, `httpx`, `mipcode`) and `20` multi-commit upstream PRs (`74` commits across 8 repositories):

1. **Part A — Opt-in `--run-pytest` (`monitoring.py`, PEP 669):** Auditing the original `as-shipped` observer uncovered 5 real bugs (`unittest.mock._Call` unhashability crashing `rich`, `PYTHONPATH` `src_root` shadowing hiding `mipcode`'s own production edges, missing `callee_qualname`/MRO fallback, fused instruction offsets, and `<locals>` qualname mismatch). Fixing those 5 bugs and defaulting `max_events_per_site=1` brought runtime overhead to **`+5.26%` cold / `+14.17%` median warm** with **`0` tool-ID collisions or `Mock` crashes**, **`1209` `mipcode` production edges recovered**, and **`27/30 (90.0%)` mutation recall** — including **`14/15 (93.3%)`** on optional delegating wrappers where installed `mypy` is `0.0%` (`+56.7%` net recall lift over static AST + `mypy`). It earns its place strictly as an **opt-in dynamic supplement** while default checks stay ~5 ms pure AST.
2. **Part B — `ObligationLedger` (`ledger.py`) & Noise Filters:** Across 20 real multi-commit PRs, WIP refactoring only naturally discharged `9.1%–13.2%` of opened flags before merge — so `ObligationLedger` does **not** raise merge-head PR precision over a stateless `mip-delta --check-git --base-ref <merge-base>` check. Where it earns its keep is **multi-push and hook session deduplication** (`52.7%–66.2%` repeat notification reduction and **`0` anchor churn across `19` line shifts**). Meanwhile, adding vendored-path (`vendor/`, `<pkg>/packages/`) and `@task` context-arg exclusions directly removed **`24/24` targeted persistent PR false positives** (`70 -> 46` merge-head open sites) with **`0/33` TP loss** and full preservation of Experiment 1's `13/13` real omissions and `5/5` review-worthy commits.

---

## From Commits to Whole Repositories: 187 Unseen Repos and the Public Ledger

Diff-only checks answer a local question: *did this commit break a seam?* Once the Stage-1 and Stage-2 pipeline stabilized, we wanted to know what already sits broken inside mature open-source repositories—so we added whole-repository snapshot auditing (`--audit-repo`), wrapped it in a network-disabled isolated Docker worker, and began publishing every evaluated run (including every false report, rendered at equal visual weight) to the public ledger at [coherion.net/mipcode/ledger](https://coherion.net/mipcode/ledger).

Across an initial sweep of **187 unseen public Python repositories (`13,347` files)** at frozen engine `ecdf4b0`, **172 of 187 repositories (92.0%) stayed completely silent**. And on the minority where a single static rule fired, real, unpatched, 100%-type-correct bugs kept surfacing in widely used packages:
- **[`Textualize/trogon#131`](https://github.com/Textualize/trogon/pull/131) (Open PR):** `CommandForm.focus` and `ParameterControls.focus` both accept `scroll_visible`, and both drop it when forwarding `.focus()`. Calling `focus(scroll_visible=False)` quietly scrolls the form anyway.
- **[`feyninc/chonkie#691`](https://github.com/feyninc/chonkie/issues/691) (Open Issue):** `WeaviateHandshake.__init__` accepts and stores `self.batch_dynamic = batch_dynamic` (default `True`), while `write()` unconditionally calls `collection.batch.fixed_size(...)` and ignores `self.batch_dynamic`.
- **[`Azure-Samples/ai-rag-chat-evaluator#192`](https://github.com/Azure-Samples/ai-rag-chat-evaluator/issues/192) (Open Issue):** `DiffApp.__init__` stores `self.changed`, but `DiffApp.on_mount` calls `diff_directories(self.directories)` without passing `self.changed`, silently disabling `--changed` in the default interactive TUI.
- **[`pypa/bandersnatch#2425`](https://github.com/pypa/bandersnatch/issues/2425) (Confirmed & Merged in [`PR #2427`](https://github.com/pypa/bandersnatch/pull/2427)):** `RegexFilter._match_none_patterns` accepts `nulls_match: bool = True` from `_match_node_at_path` and drops it on the floor when delegating to `_match_any_patterns`, inverting `none:match-null` so missing/`None` metadata blocks packages instead of passing.
- **[`CZ-NIC/pyoidc#915`](https://github.com/CZ-NIC/pyoidc/issues/915) (Confirmed bug, PR requested):** `oic.oic.provider.Provider.__init__` accepts `capabilities=None` and `jwks_uri=""`, omits both when calling `AProvider.__init__`, and falls back to default `provider_features()` and `""` (silently ignoring even `--capabilities` in `oidc_example/op2/server.py`).

None of those five bugs failed a type checker or an existing unit test suite. Every one of them sat across a parameter-forwarding or `self.<attr>` sink boundary.

---

## The False-Positive Conundrum: Structural Blind Spots vs. Semantic Equivalence

Running continuous sweeps at scale surfaced the other half of the problem immediately: noisy edge cases that rarely show up in a 10-repo study appear reliably across hundreds of repositories. Auditing every recorded false positive—**235 triaged `false_positive` reviews** from continuous sweeps plus **24 historical `false_report` ledger rows**—divided Stage-1 false positives cleanly into two buckets:

1. **Deterministic language-protocol blind spots (safe to fix in Stage 1 with zero recall loss).** Static AST analysis had stopped too early whenever Python or Solidity consumed a symbol through a standard protocol rather than a direct load: `NotImplementedError` stubs (`cohere-python`), leaf-unused callees (`python-kasa`, `xArm-Python-SDK`), `ctypes.Structure` `_fields_` FFI structs (`scrapli`), `@property` setters and data-descriptor `__set__` protocols (`urwid`, `wyze-sdk`, `python-gitlab`, `nicegui`), custom `__setattr__`, dynamic `getattr(self, expr)` / `vars(self)` / `__slots__` lookups (`prompt-toolkit`, `boltons`), inline signature `# unused` / `@dataclass_transform` annotations (`strawberry`), sync-vs-async type/MRO collisions (`litellm`, `redis-py`), and Solidity storage-less `constant` registries, qualified constant aliases, inline-assembly `delegatecall` `msg.data` forwarders, and multi-line `@deprecated` / `slither-disable-next-line` blocks.
2. **Irreducible semantic and domain-intent equivalences (must remain for Stage-2 `--review`).** Some sites *genuinely* store an unused `self.<attr>` for test/legacy signature parity while an outer orchestrator reads a local copy (`BandersnatchMirror.diff_full_path`, `smolagents` `additional_imports`), or act as intentional permissionless accrual cranks (`Midnight.updatePosition`). Structurally, these look indistinguishable from `chonkie#691` or `ai-rag-chat-evaluator#192`. Suppressing them in Stage 1 would trade away real bug recall.

Fixing Bucket 1 across `v0.6.6` → `v0.6.7` (`df81365`, `53f6026`, `3987bc2`) produced steep, recall-preserving precision gains:
- **Triaged sweep false positives:** **`235` → `10` (`-95.7%`)**.
- **Public ledger `false_report` rows:** **`24` → `5` (`-79.2%`)**, or **`4` (`-83.3%`)** with Stage-2 `--review` enabled.
- **Untouched 8-repo DeFi holdout (`448` `.sol` files):** **`7/8` → `8/8` (`100%`) silent**.
- **First live `v0.6.7` (`7917c41`) batch run:** **13 consecutive clean Python repositories (`0` candidates)** before firing on target 14 (`CZ-NIC/pyoidc`, where 2 of 3 candidates were verified net-new bugs).

---

## Testing Where the Primitive Transfers: Solidity, Fork Diffs, and Solana/Anchor

To avoid building brittle single-purpose linters, we applied a strict **90-minute kill/build gate** (*primitive reuse × competitive vacuum*, checked against real historical bugs, zero external dependencies, zero hardcoded protocol names) to test where contract-seam primitives transfer outside Python:

1. **Solidity snapshot audits & the blind Sherlock study (`--audit-solidity`).** Across a `12`-target contest/bounty corpus (`1,622` `.sol` files scanned in `4.50 s`), structural dead-state/param checks verified **`7/8`** findings—matching upstream fixes in OpenZeppelin PRs `#276` and `#277` and surfacing live issues (`Strata-Markets/contracts#20` and adjacent `OpenZeppelin/openzeppelin-community-contracts#321`, which drew community fix PR `#322`). However, pre-registered blind studies across `16` Sherlock 2024–2025 contests (`156`–`163` judged High/Medium findings) showed an important boundary: while **`32.0%`** of paid audit findings share omission or consistency structure, single-snapshot `sibling_guard_asymmetry` v2.1 achieved **`1/30` (`3.3%`) strict recall** (catching `2024-11-teller-finance-update:M-3` and `2024-11-oku:H-8` cleanly, recorded honestly as `inconclusive:low|partial`).
2. **Fork-vs-upstream invariant differ (`--fork-diff`).** Reusing ~85% of the Solidity AST/guard primitives across renamed or relocated files proved far sharper than single-snapshot guessing: on `aave-v3-core` vs. ZeroLend `2024-06-new-scope`, `--fork-diff` surfaced **`1` exact catch across `100` matched functions** (`FlashLoanLogic._handleFlashLoanRepayment` dropping `ReserveData.cumulateToLiquidityIndex()` in `846 ms`); on Uniswap `v4-periphery` `BaseHook` vs. a renamed `CustomHook`, it caught dropped `onlyPoolManager` in `16 ms`; and on an untouched blind fork (`Uniswap/v3-core` vs. `pancakeswap/pancake-v3-contracts`, `58` matched functions), it stayed **`0`-finding silent**.
3. **Solana / Anchor sibling constraint asymmetry (`--audit-anchor`).** Porting the peer-consensus check (≥ 2 peers, ≥ 2/3 quorum) via a custom zero-dependency Rust parser for `#[derive(Accounts)]` structs delivered **`0` parse errors across `~254k` PLOC** (`coral-xyz/anchor`, `Kamino-Finance/klend`, `gmsol-labs/gmx-solana`), held `gmx-solana` to **`0.65` alerts per `10k` PLOC** (`123,093` PLOC) while catching `WithdrawFromTreasuryVault` omitting `treasury_vault_config()`, fixed a `30.13 s` regex backtracking timeout on `raydium-io/raydium-clmm` (`77` files) down to `3.18 s`, and generalized `Context<Entry>` helper-struct constraint propagation across Kamino (`has_one`) and Marinade (`not_paused`).

---

## Where This Leaves MipCode

We started this project trying to invent an interactive graph search tool to beat `ripgrep`. We failed, because search was not the bottleneck.

We pivoted to building a post-edit contract check for agents. In doing so, we found that frontier models on small tasks often check their own callers—but human maintainers and agents across real codebases routinely ship silent, type-correct contract omissions that neither type checkers nor existing test suites catch.

Today, **`coherion-mipcode` (`v0.6.7`)** ships as a lightweight tool (`pip install coherion-mipcode`, GitHub Marketplace `mipcode-action v1.0.1`) focused on that exact seam:
- **As a pre-commit, PR, and merge check (`mip-delta --check-git`):** Zero-dependency static AST analysis (`~5 ms` on diffs, `--format github` annotations, stateless `--base-ref`) with language-protocol FP guards that sits quiet on ~92–96% of changes and flags parameter sinks, delegating wrapper drops, override mismatches, and async/exception leaks.
- **With optional Stage-2 micro-triage (`--review`):** Adds bounded Haiku confirmation (`~$0.002` per flagged diff, `$0` when silent) to separate irreducible semantic equivalences from real omissions (`92.3%` useful precision in Experiment 1).
- **With opt-in runtime & ledger precision (`--run-pytest`, `--ledger`):** Uses CPython 3.12+ PEP 669 (`cap=1`, `+14.17%` median warm overhead) to lift dynamic attribute/wrapper recall to `90.0%`, paired with AST-anchored `ObligationLedger` deduplication across hook and multi-push sessions.
- **For whole-repository & smart-contract audits (`--audit-repo`, `--audit-solidity`, `--fork-diff`, `--audit-anchor`):** Extends seam and peer-consistency checks across full Python packages, EVM forks, and Solana/Anchor crates—with transparent evidence, reproducible benchmarks, and live finding status tracked at [coherion.net/mipcode/ledger](https://coherion.net/mipcode/ledger) and [github.com/Nitefawkes/mipcode](https://github.com/Nitefawkes/mipcode).
