"""Behavioral checks for the offline Target 20 store and its measurement."""

from contextlib import closing
from dataclasses import replace
import hashlib
import json
import sqlite3

import pytest

from experiments.portable_receipts.airlock import Airlock, Request, Result


@pytest.fixture
def store():
    with closing(sqlite3.connect(":memory:")) as db:
        yield Airlock(db)


def review(store, text="draft α", state="active", hidden="unseen", version=1):
    return store.publish(
        {"draft": text, "notes": hidden},
        omissions=["notes"],
        pins={"review": {"revision": version, "state": state, "text": "local only"}},
    )


@pytest.fixture
def request_a(store):
    return Request("alice", "A", review(store), "append", "queue", "item")


def effects(store):
    return store.db.execute(
        "SELECT caller, intent_id, action, destination, payload FROM effects ORDER BY effect_id"
    ).fetchall()


def test_receipt_reconstructible_from_portable_frame(store, request_a):
    frame = request_a.frame
    assert frame["context"] == {
        "sources": {"draft": "draft α"},
        "pins": {"review": {"revision": 1, "state": "active", "text": "local only"}},
    }
    assert frame["omissions"] == ["notes"]
    assert "unseen" not in json.dumps(frame)
    transported = Request(**json.loads(json.dumps(vars(request_a))))
    committed = store.submit(transported)
    assert committed.status == "committed"
    encoded = json.dumps(frame, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    assert committed.receipt["hydration_sha256"] == hashlib.sha256(encoded.encode()).hexdigest()
    assert committed.receipt["snapshot_sha256"] == frame["snapshot_sha256"]
    assert store.submit(request_a) == Result("replayed", committed.receipt)
    assert effects(store) == [("alice", "A", "append", "queue", "item")]


def test_unknown_probe_never_dispatches(store, request_a):
    assert store.probe(request_a) == Result("unknown")
    assert effects(store) == []


def test_publisher_can_reuse_pin_object_without_rewriting_prior_request(store):
    pins = {"review": {"revision": 1, "state": "active", "text": "local only"}}
    frame = store.publish({"draft": "one"}, omissions=[], pins=pins)
    req = Request("alice", "A", frame, "append", "queue", "item")
    committed = store.submit(req)
    pins["review"].update(revision=2, state="inactive")
    store.publish({"draft": "one"}, omissions=[], pins=pins)
    assert store.probe(req) == Result("replayed", committed.receipt)


def test_snapshot_binds_hidden_sources_and_pin_revisions():
    def first(**changes):
        with closing(sqlite3.connect(":memory:")) as db:
            return review(Airlock(db), **changes)["snapshot_sha256"]

    assert len({first(), first(hidden="new hidden text"), first(version=2)}) == 3


@pytest.mark.parametrize("omissions", [["unknown"], ["draft", "draft"]])
def test_omissions_must_identify_specific_sources(store, omissions):
    with pytest.raises(ValueError):
        store.publish({"draft": "one"}, omissions=omissions, pins={})


def test_lost_response_recovers_history_without_readmitting_old_frame(store, request_a):
    store.submit(request_a)  # discard the acknowledgement
    review(store, state="inactive", version=2)
    recovery = store.probe(request_a)
    assert recovery.status == "replayed"
    assert recovery.receipt["effect_id"] == 1
    assert store.submit(request_a) == recovery
    assert store.submit(replace(request_a, intent_id="B")) == Result("stale_snapshot")
    assert len(effects(store)) == 1


def test_equal_inputs_independent_intents_and_callers(store, request_a):
    for req in (request_a, replace(request_a, intent_id="B"), replace(request_a, caller="bob")):
        result = store.submit(req)
        assert result.status == "committed"
        assert (result.receipt["caller"], result.receipt["intent_id"]) == (
            req.caller,
            req.intent_id,
        )
        assert store.probe(req) == Result("replayed", result.receipt)
    assert [row[:2] for row in effects(store)] == [("alice", "A"), ("alice", "B"), ("bob", "A")]


@pytest.mark.parametrize("field", ["destination", "action", "payload", "frame"])
def test_changed_binding_never_replays_or_overwrites(store, request_a, field):
    first = store.submit(request_a)
    changed = replace(request_a, **{field: review(store) if field == "frame" else "other"})
    assert store.probe(changed) == Result("intent_collision")
    assert store.submit(changed) == Result("intent_collision")
    assert store.probe(request_a) == Result("replayed", first.receipt)
    assert len(effects(store)) == 1


def test_revision_prevents_aba_and_refusal_leaves_id_free(store, request_a):
    review(store, "another")
    restored = review(store)
    assert restored["snapshot_sha256"] != request_a.frame["snapshot_sha256"]
    assert store.submit(request_a) == Result("stale_snapshot")
    assert store.probe(request_a) == Result("unknown")
    assert store.submit(replace(request_a, frame=restored)).status == "committed"
    assert len(effects(store)) == 1


@pytest.mark.parametrize("field", ["context", "omissions"])
def test_correct_snapshot_hash_cannot_hide_changed_delivery(store, request_a, field):
    frame = request_a.frame
    if field == "context":
        frame["context"]["sources"]["draft"] += " "
    else:
        frame["omissions"].clear()
    assert store.submit(request_a) == Result("invalid_hydration")
    assert effects(store) == []


@pytest.mark.parametrize(
    ("state", "reason"),
    [
        ("inactive", "inactive_pin"),
        ("conflict", "conflicting_pins"),
        ("unknown", "inactive_pin"),
    ],
)
def test_refuse_unresolved_policy(store, request_a, state, reason):
    frame = review(store, state=state, version=2)
    assert store.submit(replace(request_a, frame=frame)) == Result(reason)
    assert effects(store) == []


@pytest.mark.parametrize("change", [{"caller": " "}, {"intent_id": ""}, {"intent_id": None}])
def test_missing_scope_or_intent_cannot_become_default_key(store, request_a, change):
    with pytest.raises(ValueError):
        store.submit(replace(request_a, **change))
    assert effects(store) == []


def test_failed_receipt_insert_rolls_back_effect(store, request_a):
    store.db.execute("""CREATE TRIGGER fail_receipt BEFORE INSERT ON receipts
                        BEGIN SELECT RAISE(ABORT, 'simulated failure'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="simulated failure"):
        store.submit(request_a)
    assert effects(store) == []
    assert store.probe(request_a) == Result("unknown")
    store.db.execute("DROP TRIGGER fail_receipt")
    assert store.submit(request_a).status == "committed"
    assert len(effects(store)) == 1


def test_measurement_counts_independent_effects_and_detects_controls():
    from experiments.portable_receipts.measure import measure

    report = measure()
    assert report["passed"]
    assert report["candidate"]["counts"] == {
        "cases": 12,
        "matched": 12,
        "duplicate_effects": 0,
        "missing_distinct_effects": 0,
        "stale_receipt_acceptances": 0,
    }
    cases = report["candidate"]["observations"]
    assert cases["lost_after_revision"]["statuses"] == ["lost", "replayed", "replayed"]
    assert cases["lost_after_revision"]["effects"] == ["A"]
    assert cases["equal_inputs"]["effects"] == ["A", "B"]
    controls = report["controls"]
    assert controls["snapshot_key"]["counts"]["missing_distinct_effects"] == 1
    assert controls["per_attempt"]["counts"]["duplicate_effects"] == 1
    assert controls["unchecked"]["counts"]["stale_receipt_acceptances"] == 2


def test_scorer_detects_returning_other_intents_receipt_after_correct_writes():
    from experiments.portable_receipts.measure import study

    class WrongReply(Airlock):
        def submit(self, request):
            result = super().submit(request)
            if request.intent_id == "B":
                prior = self.probe(replace(request, intent_id="A"))
                return Result("committed", prior.receipt)
            return result

    assert study(WrongReply, ["equal_inputs"])["counts"]["matched"] == 0


def test_scorer_counts_a_receipt_leaked_on_a_stale_refusal():
    from experiments.portable_receipts.measure import study

    class LeakedReceipt(Airlock):
        def submit(self, request):
            return Result("stale_snapshot", {"effect_id": 1})

    assert study(LeakedReceipt, ["stale"])["counts"]["stale_receipt_acceptances"] == 1


def test_report_preserves_hydration_independent_of_action_outcome():
    from experiments.portable_receipts.measure import measure

    cases = measure()["candidate"]["observations"]
    for name in ("acknowledged", "inactive"):
        hydration = cases[name]["hydration"]
        assert hydration["frame"]["omissions"] == ["notes"]
        assert hydration["frame"]["context"]["sources"] == {"draft": "draft α"}
        wire = json.dumps(
            hydration["frame"], sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
        assert hashlib.sha256(wire.encode()).hexdigest() == hydration["hydration_sha256"]
    accepted = cases["acknowledged"]
    assert accepted["receipts"][0]["hydration_sha256"] == accepted["hydration"]["hydration_sha256"]
    assert cases["inactive"]["receipts"] == []
