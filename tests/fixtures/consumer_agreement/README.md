# Account-slot compatibility fixtures

Run from the checkout with Node.js available. The following commands install the test dependencies in your active Python environment and exercise the offline SDK fixtures.

```
python -m pip install -e ".[test]" solders==0.26.0
python -m pytest -q --runxfail tests/test_consumer_agreement.py tests/test_consumer_drift.py
```

The synthetic builders use distinct input values in the Node.js execution test. That test checks the array each fixture passes through an identity helper. Install Node.js to run it. The IDL variations in the parametrized tests cover an extra required slot, a missing required slot, and both spellings of optionality.

## Reading a result

Pass the IDL's immutable source revision as `producer_rev`. For each instruction, supply a `ConsumerSource(producer_rev, consumer_rev, source)` or a sequence of candidate sources. Use a full Git object ID or a content digest. The pairing is an explicit caller assertion about the supplied bytes. The comparator does not fetch revisions or establish deployment identity.

- `name_order_status` compares IDL account names with the literal properties referenced in the builder's account list. A locally renamed property can produce structural drift.
- `input_role_status` compares the IDL's ordered names with the input properties traced into those slots. Here “role” means that source property only. `status` mirrors this verdict for callers and serialized reports.
- `unknown` carries a reason. Multiple candidate artifacts, absent pins and mismatched producer pins preclude both verdicts. Unsupported role tracing can still leave a structural observation. An optional IDL account stays unresolved because the checker does not model omission, defaulting or sentinel conventions.

Role tracing recognizes direct object bindings in a straight-line builder and the tested Kinobi initialization pattern. It assumes IDL names label the expected input roles. Amount meanings, authorization, helper execution, instruction bytes and on-chain invariants require separate evidence.

## Verification handoff

`check.verification_request()` returns the instruction, the exact producer and consumer revisions, and the expected and observed slots. Input-role drift takes precedence. A structural difference with unresolved roles produces a `name_order` request. A proven local alias, a match, or an entirely unknown comparison produces no request. Source results label their scope as `source_account_slots`. New requests carry `execution_status=not_run`, `invariant_status=not_run`, and `impact_status=unverified`.

The Node replay test checks both artifact pins before it executes the swapped fixture. It verifies the ordered input values against the request. Its observation applies only to that builder invocation.

## Jito fixture provenance

The source is [jito-foundation/restaking at db9084012f7e520d9c68bcfaa502da415bd38278](https://github.com/jito-foundation/restaking/tree/db9084012f7e520d9c68bcfaa502da415bd38278), licensed under Apache-2.0 (see the repository's `LICENSE`).

| Local fixture | Upstream path | Upstream Git blob | Extraction |
|---|---|---|---|
| `jito/setConfigAdmin.ts` | `packages/vault-sdk/src/instructions/setConfigAdmin.ts` | `1910fab3ca92d0d86099310aff261e24addde167` | Entire generated file |
| `jito/interface.json` | `idl/jito_vault.json` | `38b8e4fec8fec425890676be8411dd5d4f15ee05` | Complete `SetConfigAdmin` instruction, wrapped in an instruction list and reformatted |
| `jito/initializeConfig.ts` | `packages/vault-sdk/src/instructions/initializeConfig.ts` | `1ddc550236abf0fafccca9f4babba6441595e7bc` | Entire generated file, including the conditional system-program default |
| `jito/initializeConfig.json` | `idl/jito_vault.json` | `38b8e4fec8fec425890676be8411dd5d4f15ee05` | Complete `InitializeConfig` instruction, wrapped in an instruction list and reformatted |

All four files came from the Git objects at that revision. The tests check the LF-normalized SHA-256 of each fixture. The SDK tests parse the TypeScript locally and leave the SDK and on-chain program unexecuted.

The Jito controls edit one artifact at a time and give the edited artifact its own SHA-256. They add or remove a required IDL slot, add an optional slot, and permute two declaration fields in the consumer while retaining the emitted order. These are controlled edits to upstream fixtures.

## AnchorPy fixture provenance

The second generator is [AnchorPy at 8d36e883421fb6638c57d845b264d3aa599e97b2](https://github.com/kevinheavey/anchorpy/tree/8d36e883421fb6638c57d845b264d3aa599e97b2). Its MIT license is included in `anchorpy/LICENSE`. The Python modules are complete upstream files. Each JSON fixture contains the complete indicated instruction extracted from the upstream IDL. The tests pin the LF-normalized SHA-256 of the IDL excerpts, builders and program-ID modules.

| Local artifact under `anchorpy/` | Upstream path at the pinned revision |
|---|---|
| `basic_2.json`, instruction `increment` | `tests/idls/basic_2.json` |
| `basic_2/instructions/increment.py` and `basic_2/program_id.py` | Corresponding files under `examples/client-gen/basic_2/` |
| `clientgen_example_program.json`, instruction `incrementStateWhenPresent` | `tests/idls/clientgen_example_program.json` |
| `example_program_gen/instructions/increment_state_when_present.py` and `example_program_gen/program_id.py` | Corresponding files under `tests/client_gen/example_program_gen/` |

The TypeScript reader abstains on both Python builders. A separate test imports each pinned builder and inspects its actual `solders.Instruction` offline. It checks the declared slot order and flags, reversed input dictionary order, a trailing caller-supplied account, a missing required input, and both branches of an optional slot. Passing `None` for that input leaves the program ID in its slot. The test stops at instruction construction.
