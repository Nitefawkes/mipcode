# Target 20 · Local measurement protocol

The question is whether a caller can recover a committed effect after losing the
response while a different action still has to pass a current context check.
Use one synthetic operator, one draft review, and an in-memory SQLite store.
The only action appends a row to a local ledger. It does not change the observed
review. The trusted publisher advances the review separately.

A snapshot identifies the complete source state, including revision and critical
pins. A hydration receipt binds the snapshot, exact delivered context and
omitted source names. A caller provides an intent ID independently of both hashes.
Bind it within that caller's scope to the hydration, action, destination and
payload. Treat a different binding of a committed ID as `intent_collision`.
A probe can recover the original receipt, including after a revision change.
An unknown probe never writes. Only the first execution checks the current
snapshot, exact projection and active pins. Refusals leave the ID unspent.

## Cases and expectations

Start each row with an empty store and a published review. Observe effect rows
independently of response labels. For response loss, discard the returned value
at the client boundary after commit, then probe by the original request.

| Case | Expected observation | Final effects |
| --- | --- | ---: |
| Acknowledged write, same request submitted twice | Original receipt on replay | 1 |
| Lost reply, probe, resubmit | Same stored receipt recovered twice | 1 |
| Lost reply, new revision, probe and resubmit old request | Historical receipt only | 1 |
| Two IDs with identical inputs and snapshot | Two distinct receipts | 2 |
| Same ID with changed payload | `intent_collision` | 1 |
| Same ID with refreshed context | `intent_collision` | 1 |
| New ID with superseded context | `stale_snapshot` | 0 |
| New ID after context changes and changes back | `stale_snapshot` | 0 |
| Alter delivered text or omission list, retain snapshot hash | Reject both projections | 0 |
| Inactive or conflicting critical pin | `inactive_pin` or `conflicting_pins` respectively | 0 |

Count extra effect rows per logical write, missing effects for distinct intents,
and stale acceptances (any new effect or successful receipt for a fresh intent
using a stale snapshot). An exact historical replay is scored separately.
Require every case to match and all three counts to be zero. Check sensitivity
by keying on the snapshot alone, issuing a new key per attempt, and removing
the freshness check separately. Each control must expose its corresponding
failure. Also exercise caller isolation, a failed receipt insert, and an
unknown probe in tests.

This is a synthetic G3 decision rule for one store lifetime. It says nothing
about restart durability, external dispatch, authentication or approval.
