# Target 20 · SQLite crash recovery

**Local G4 candidate · December 13, 2026**

After the writer committed and exited without sending a reply, a fresh Python
process found the exact revision 2 frame, one effect and its receipt. Repeating
the request returned the original receipt. The paired exit before commit left
both tables empty. Both cases finished with one effect, one receipt and the
expected revision 3 frame.

| Writer exit | Reply bytes | Effects / receipts on reopen | Probe | Retry |
| --- | ---: | ---: | --- | --- |
| After both inserts, before commit (73) | 0 | 0 / 0 | `unknown` | `committed` |
| After commit, before acknowledgement (74) | 0 | 1 / 1 | `replayed` | `replayed` |

[Protocol](protocol.md) · [Retained results](target-20-wal-results.json) · [G3 study](../README.md)

## What the two trials establish

- The [adapter](store.py) stores the current frame and revision together.
  It reloads them under SQLite's writer lock before publishing a revision or
  admitting a new effect. It reuses the G3 transaction for the effect and
  receipt. Each connection verifies WAL mode and FULL synchronization.
- The [writer](worker.py) calls `os._exit` inside a temporary SQLite trigger
  or immediately after commit. A normal run of the same code path returns a
  readable acknowledgement. The parent closes its seed connection before
  launching the child and checks for WAL data before reopening in the
  post-commit trial.
- A new interpreter queries both tables, the context and SQLite integrity
  before creating the adapter. After the retry it advances the context.
  Historical probe and retry still recover effect 1. A changed payload or
  rebinding the original intent to revision 3 yields `intent_collision`.
  A fresh ID on revision 2 yields `stale_snapshot`. The parent then reopens
  the file to check the final state independently.
- As a separate compatibility check, all 12 WAL observations matched the
  [retained G3 observations](../target-20-results.json) from `4627212`,
  including the delivered effect IDs and stored receipt contents.

These results cover a synthetic effect inside one local SQLite transaction.
An unknown probe is actionable here because the ledger and effect share that
transaction. For an ambiguous remote filing, first reconcile with the provider.
Host power loss, Redis recovery, concurrent process races and external dispatch
remain untested. No change to the Mission Control gate is implied.

## Reproduce from the checkout root

~~~powershell
python -B -m experiments.portable_receipts.durable.measure replay.json
Get-FileHash replay.json, experiments/portable_receipts/durable/target-20-wal-results.json
python -m pytest -q experiments/portable_receipts
~~~

The [runner](measure.py) uses temporary files and the Python standard library.
It exits nonzero on an unexpected child exit, failed comparison or missing
post-commit WAL. The [focused tests](test_durable.py) also exercise two open
connections, rollback, schema loss and rejection of a memory-only fallback.
Python 3.12.6 with SQLite 3.45.3 produced byte-identical reports in two further
runs with different Python hash seeds. The JSON includes LF-normalized source
hashes. Its SHA-256 is
`7a971b67ac81b80c4999dc9a01201fbb3d5fcc7e9617227ac07d35fb64252d65`.
