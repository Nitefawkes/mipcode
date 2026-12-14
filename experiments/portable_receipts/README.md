# Target 20 · Portable snapshots and action receipts

**December 13, 2026 · Synthetic G3 approved · Mission Control update pending**

After a lost reply and a change to the review, the original caller recovered
effect 1 twice. The ledger still contained one row. A fresh intent carrying an
old snapshot got `stale_snapshot`. This distinction lets an operator recover
history while keeping the current review in control of each new action.

All **12 synthetic cases** matched the [protocol](protocol.md). Across fresh
in-memory stores, the candidate recorded seven expected effects, zero duplicate
effects, zero missing distinct effects and zero stale receipt acceptances.
The [results](target-20-results.json) include the statuses, delivered effect
IDs, stored receipts and two examples of the exact hydration frame.

| Check | Candidate | Deliberately weakened control |
| --- | --- | --- |
| Different intent IDs on the same frame with identical inputs | Two effects, IDs 1 and 2 | Using the snapshot as the key merged B into A and lost one effect |
| Lost response, probe, resubmit | One effect, ID 1 on both reads | A key per attempt produced a second effect |
| Superseded context, including a change back to the original text | Both refused | Skipping the freshness check accepted both stale requests |

Each control ran only its indicated cases. The remaining cases checked an
acknowledged retry, lost response across a revision change, two intent
collisions, edits to delivered text or omissions, and inactive or conflicting
pins. All cases share one authored fixture. These counts measure behavior on
that fixture and cannot estimate a field error rate.

## Receipt contract

1. The trusted publisher hashes the full source map, critical pins and increasing
   revision. The delivered frame includes that snapshot hash, revision, visible
   sources, pins and the sorted names of omitted sources. Its SHA-256 covers
   compact UTF-8 JSON with sorted object keys, including exact text whitespace.
   The report retains this evidence even for a refused action.
2. The caller supplies an intent ID. Within a caller's scope, a committed ID
   binds the frame digest and the digest of action, destination and payload.
   Reusing it with either binding changed yields `intent_collision`.
3. A read-only probe returns `unknown` for an absent record. An exact match
   returns the original receipt with status `replayed`. This grants no authority
   to dispatch. For a new ID, the store checks the current snapshot, projection
   and critical pins, then commits the synthetic append and receipt together.
   A failed receipt insert rolls back the append.

The [AWS Builders’ Library article on idempotent APIs](https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-APIs/)
grounds the caller identifier, parameter comparison and atomic recording.
The frame, pin checks and refusal codes are local design choices. The original
measurement comes from the Ailchemy portfolio at `011aece6`,
`research/mipcode-capabilities/advanced/target-20.md`.

## Implications for Ailchemy

- **ContextMemoryStore** already compares the event digest and returns a prior
  stream ID before applying revision checks (`Ailchemy@3a7974d`,
  `services/context_memory_store.py`). Test that ordering against a second
  implementation using the same request sequence before proposing integration.
- **mipcode-approve** checks current review evidence and the operator key.
  Keep those checks on new approvals and handoffs. The CLI files an issue and
  records the outcome in separate calls (`sprite-dashboard@2cbe476`,
  `control_plane/repo_scan/review.py` and `operator_approve.py`). If the filing
  result is ambiguous, reconcile with the provider before any retry. A missing
  local receipt alone leaves the outcome unknown.

This experiment uses a single thread, trusted synthetic caller names and one
SQLite in-memory connection per case. The effect is a local row. No credentials,
signatures, external writes, concurrent workers, retention limits, Redis restart
or cross-process durability were exercised in this study. The separate
[SQLite WAL follow-up](durable/README.md) tests recovery after forced process
exit before commit and after commit but before acknowledgement.

## Reproduce from the MipCode root

~~~powershell
python -m experiments.portable_receipts.measure target-20-replay.json
python -m pytest -q experiments/portable_receipts
Get-FileHash target-20-replay.json, experiments/portable_receipts/target-20-results.json
~~~

The runner uses the Python standard library and exits nonzero on a failed
expectation or missed control. The recorded run used Python 3.12.6 and SQLite
3.45.3. Two additional processes with different Python hash seeds reproduced
the same bytes. Source digests in the JSON use LF line endings.

The focused suite passed 26 tests. The repository suite passed 795 with 52
skipped outside the Windows sandbox. Four Git fixture tests failed inside
the sandbox and passed on that rerun. They were
`test_public_cache_preflight_and_offline_callback`,
`test_clone_at_local_file_repo_and_reuse`,
`test_git_calls_use_longpaths_and_no_prompt_env` and
`test_clone_at_recovers_from_failed_checkout`.
