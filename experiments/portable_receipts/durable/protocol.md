# Target 20 · Durability protocol

The G4 question is whether the G3 receipt contract survives abrupt process
exit. Keep the G3 fixture, runner and source hashes unchanged. Use independent
temporary SQLite files for two paired trials. Require WAL mode and FULL
synchronous writes. Seed two context revisions and send the same serialized
request for revision 2 to each writer.

| Exit point | Required observations before retry in a fresh process |
| --- | --- |
| After both inserts, inside the transaction | No effects or receipts, probe returns `unknown` |
| After commit, before sending a reply or closing SQLite | A nonempty WAL before reopen, one effect and one matching receipt, probe returns that receipt |

Require the intended abrupt exit code and no acknowledgement bytes. Inspect
the raw tables and run SQLite's integrity check before recovery writes.
Require the exact revision and frame, including omitted source names and
critical pins. The pre-commit retry must commit once. The post-commit retry
must replay the original result. Both trials must end with a single effect
and receipt for that request.

Advance to revision 3. Probe and retry the old request without another
effect. Changing the payload or rebinding that intent to revision 3 must
return `intent_collision`. A new intent on revision 2 must return
`stale_snapshot`. Reopen once more and compare the persisted frame and
receipt with the observed results. Exercise two simultaneously open
connections, distinct intents with equal inputs and rollback in separate tests.

Pass only if every expectation holds. The failure model is a local process
exit. Power loss, disk failure, Redis and external service effects are outside
this study.
