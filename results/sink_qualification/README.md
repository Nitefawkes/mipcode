# Qualification of the 9318cf7 sink and wrapper changes

**Decision on `9318cf7`** — hold the standalone prototype. On the 67-commit replay it lost five previously adjudicated real omissions. The follow-up `05e6e42` and the tested snapshot of `main` at `c119040` recovered all five. Every result labeled `main` in this report and its data files refers to that snapshot.

## Historical replay

We ran each analyzer's own history-replay entry point on the parent and child Python trees for the same 67 OSS commits in ten repositories. Each engine ran in a separate process with default detector settings. We resolved all 67 commits and parents from the local bare repositories and checked availability of the Python blobs in those trees. Production-path filtering follows the original sieve. Scores use its existing commit labels and both rounds of site adjudication. The scoring script verifies the recorded engine-module hashes against each named Git revision.

| Revision | Previously labeled omission commits flagged / 13 | Review-worthy commits flagged / 5 | False-only commits flagged / 19 | Silent controls flagged / 30 | Unique findings |
|---|---:|---:|---:|---:|---:|
| Parent `dfb9674` | 13 | 5 | 18 | 0 | 188 |
| Prototype `9318cf7` | 11 | 5 | 13 | 0 | 172 |
| Follow-up `05e6e42` | 13 | 5 | 18 | 0 | 188 |
| `main` at `c119040` | 13 | 5 | 18 | 0 | 188 |

A flagged commit can contain an unrelated report. We therefore also compared exact findings using repository, commit, detector, path, line, symbol and evidence text. The prototype removed 16 findings and added zero. The previous adjudications classified 11 removed findings as false reports and five as real omissions. The follow-up and main exactly matched the parent's finding set. Of the parent's 188 findings, 59 lacked an exact match to the archived site adjudications. They remain unscored.

| Lost Rich finding | Commit | Affected input |
|---|---|---|
| `Traceback.__init__` to `Traceback.extract` | `c856e6b46901` | `locals_hide_dunder` and `locals_hide_sunder` |
| `Traceback.__init__` to `Traceback.extract` | `e8e797d19d84` | `locals_max_depth` |
| `set_cell_size` to `cell_len` | `5ffec68c91d4`, `7001a52a356f` | `unicode_version` |

The five lost sites span four commits. Two of those commits still triggered other findings. All 67 commits are calibration material previously used in development. No untouched holdout was scored, and the replay supplies no external recall estimate for newly detectable wrapper-side omissions.

## Edge cases and pragmas

The prototype passed its eight original tests. We also loaded the committed edge tests from `05e6e42` against the frozen prototype. Both additional tests failed on `9318cf7` and passed on `05e6e42`.

* The prototype flagged `wrap_cfg` and `wrap_branch_endpoint` in both diff and cold modes. The predicate `use_v2` changes the constructed configuration or the destination path, so the fixtures expect silence. The dictionary subscript example and the branch-selected callable emitted no findings.
* In the reduced traceback and cell-width positives, the prototype emitted a parameter-sink finding, but missed the expected wrapper finding at the downstream call. A nonempty result alone would have scored these incorrectly.
* On an actual file added by pytest commit `58d8b55beb7b`, the unmodified source yielded two wrapper reports in both modes. Adding a scoped `ignore(verbose)` comment suppressed only the selected wrapper. A different parameter name or the same directive in a string suppressed neither. The inserted pragmas are controlled edits and are not upstream changes.

## Runtime proof and promotion

Nine Ailchemy packet tests passed, including UTF-8 escaping, exact transport boundaries and refusal latching. The current serializer reproduced all 24 archived native JSON-RPC frames byte for byte. For every frame we checked the capture hash, archived receipt, and `actual <= reserved <= 8192`. The maxima were 7,871 actual bytes and 7,981 reserved bytes. This run made no new model calls. Fourteen selected admission tests also passed against a Redis test double, covering fencing, transaction failure and damage to retained state.

We checked the sealed receipts for the November 17 container restart and a separate persistence exercise. The restart receipt records a changed Redis run ID, the same container image and volume, all three retained reservations, 66 source/pin records, preserved deadlines, a released writer and zero evictions. The persistence exercise records healthy AOF writes, nonempty AOF files and equal receipts through crash, restore and original restart. These are historical results.

**Current Redis restart gate: unverified.** The local Docker daemon and WSL denied access in this session. Standalone disposable Redis launches also failed during Windows process initialization. We did not restart any deployed service. A deployment promotion still needs a fresh receipt from the intended runtime with its actual AOF settings, restart identity, retained deadlines and readback. Historical receipts and test-double results cannot clear that gate.

## Evidence and next decision

Raw per-commit rows are in `parent.json`, `candidate.json`, `followup.json`, and `main.json`. Exact-site comparisons are in `summary.json`. The controlled edge results, pragma outcomes and byte receipts are in `edges.json`, `pragma.json` and `wire.json`. Reproduction from the checkout:

```
python experiments/sink_qualification/replay.py ENGINE_CHECKOUT BARE_OSS_REPOS OUTPUT_JSON
python experiments/sink_qualification/score.py
python experiments/sink_qualification/pragma_probe.py PYTEST_BARE_REPO
python experiments/sink_qualification/verify_transport.py AILCHEMY_ENGINE PACKET_ARCHIVE PERSISTENCE_ARCHIVE OUTPUT_JSON
```

For the next rule, select a specific decision that consumes a value, authority flag, or state transition. Freeze the candidate, case list and expected downstream behavior before opening a separate holdout. Include both a dropped input and a case where the input legitimately changes the decision without being forwarded. Require an executable invariant for any effect claim. Report detector signals, observed application effects, upstream acceptance and bounty payouts as separate outcomes. This replay measured no payout, severity, win rate or cost savings.
