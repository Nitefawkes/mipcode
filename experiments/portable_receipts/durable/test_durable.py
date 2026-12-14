"""Persistence checks for the Target 20 WAL adapter."""

from contextlib import closing, contextmanager
from dataclasses import replace
import json
import sqlite3

import pytest

from experiments.portable_receipts.airlock import Request, Result
from experiments.portable_receipts.durable.store import WalAirlock
from experiments.portable_receipts.measure import publish


@contextmanager
def connect(path):
    with closing(sqlite3.connect(path)) as db:
        yield WalAirlock(db)


def test_wal_and_full_sync_on_every_connection(tmp_path):
    for _ in range(2):
        with connect(tmp_path / "store.db") as store:
            assert store.db.execute("PRAGMA journal_mode").fetchone() == ("wal",)
            assert store.db.execute("PRAGMA synchronous").fetchone() == (2,)


def test_a_memory_fallback_cannot_count_as_durable():
    with closing(sqlite3.connect(":memory:")) as db, pytest.raises(RuntimeError, match="WAL"):
        WalAirlock(db)


def test_ordinary_subprocess_produces_a_readable_acknowledgement(tmp_path):
    from experiments.portable_receipts.durable.measure import child

    path = tmp_path / "store.db"
    with connect(path) as store:
        request = Request("alice", "A", publish(store), "append", "queue", "item")
    reply = child(path, "acknowledge", request)
    assert reply.returncode == 0, reply.stderr
    with connect(path) as reopened:
        assert json.loads(reply.stdout) == {
            "status": "committed",
            "receipt": reopened.probe(request).receipt,
        }
        assert reopened.db.execute("SELECT count(*) FROM effects").fetchone() == (1,)


def test_reopening_recovers_frame_and_does_not_merge_equal_intents(tmp_path):
    path = tmp_path / "store.db"
    with connect(path) as first:
        publish(first, "initial")
        frame = publish(first)
        request = Request("alice", "A", frame, "append", "queue", "item")
        original = first.submit(request)
    with connect(path) as second:
        assert second.current_frame() == frame
        assert second.revision == 2
        assert second.submit(request) == Result("replayed", original.receipt)
        other = second.submit(replace(request, intent_id="B"))
        assert other.status == "committed"
        assert other.receipt["effect_id"] == 2
    with connect(path) as third:
        assert third.probe(request) == Result("replayed", original.receipt)
        assert third.probe(replace(request, intent_id="B")) == Result("replayed", other.receipt)


def test_already_open_writer_sees_new_state_before_admission_and_publish(tmp_path):
    path = tmp_path / "store.db"
    with connect(path) as one, connect(path) as two:
        frame = publish(one)
        stale = Request("alice", "A", frame, "append", "queue", "item")
        assert publish(two, "new")["revision"] == 2
        assert one.submit(stale) == Result("stale_snapshot")
        assert one.probe(stale) == Result("unknown")
        restored = publish(one)
        assert restored["revision"] == 3
        assert two.submit(stale) == Result("stale_snapshot")
        assert two.submit(replace(stale, frame=restored)).status == "committed"


def test_failed_publish_does_not_advance_persisted_revision_or_frame(tmp_path):
    path = tmp_path / "store.db"
    with connect(path) as store:
        frame = publish(store)
        store.db.execute("""CREATE TEMP TRIGGER fail_update BEFORE UPDATE ON context
                            BEGIN SELECT RAISE(ABORT, 'write failed'); END""")
        with pytest.raises(sqlite3.IntegrityError, match="write failed"):
            publish(store, "second")
        assert store.revision == 1
        assert store.current_frame() == frame
    with connect(path) as reopened:
        assert reopened.current_frame() == frame
        assert publish(reopened, "third")["revision"] == 2


def test_reopening_partial_store_never_silently_recreates_receipts(tmp_path):
    path = tmp_path / "store.db"
    with connect(path) as store:
        frame = publish(store)
        store.submit(Request("alice", "A", frame, "append", "queue", "item"))
        store.db.execute("DROP TABLE receipts")
    with pytest.raises(RuntimeError, match="schema"):
        with connect(path):
            pytest.fail("opened incomplete ledger")


def test_ignored_context_update_must_not_return_an_unstored_frame(tmp_path):
    with connect(tmp_path / "store.db") as store:
        original = publish(store)
        store.db.execute("""CREATE TEMP TRIGGER skip BEFORE UPDATE ON context
                            BEGIN SELECT RAISE(IGNORE); END""")
        with pytest.raises(RuntimeError, match="update lost"):
            publish(store, "not stored")
        assert store.current_frame() == original


def test_inconsistent_persisted_revision_cannot_be_used_for_a_new_write(tmp_path):
    with connect(tmp_path / "store.db") as store:
        frame = publish(store)
        with store.db:
            store.db.execute("UPDATE context SET revision=42")
        with pytest.raises(RuntimeError, match="revision mismatch"):
            store.submit(Request("alice", "A", frame, "append", "queue", "item"))
        assert store.revision == 1
        assert store.db.execute("SELECT count(*) FROM effects").fetchone() == (0,)


@pytest.mark.parametrize(
    ("point", "code", "rows", "probe", "retry"),
    [
        ("before_commit", 73, 0, "unknown", "committed"),
        ("after_commit", 74, 1, "replayed", "replayed"),
    ],
)
def test_real_process_exit_and_recovery(point, code, rows, probe, retry):
    from experiments.portable_receipts.durable.measure import trial

    result = trial(point)
    assert result["exit_code"] == code
    assert result["ack_bytes"] == 0
    if point == "after_commit":
        assert result["wal_before_reopen"]
    assert result["before_retry"] == {
        "integrity": "ok",
        "revision": 2,
        "frame_matches": True,
        "effects": rows,
        "receipts": rows,
    }
    assert result["probe"] == probe
    assert result["retry"] == retry
    assert result["after_revision"] == {
        "probe": "replayed",
        "retry": "replayed",
        "changed_payload": "intent_collision",
        "rebound": "intent_collision",
        "stale": "stale_snapshot",
    }
    assert result["final"] == {
        "integrity": "ok",
        "revision": 3,
        "frame_matches": True,
        "effects": 1,
        "receipts": 1,
    }
    assert result["receipt"]["effect_id"] == 1
    assert result["passed"]


def test_wal_observations_match_retained_g3_cases():
    from experiments.portable_receipts.durable.measure import measure

    report = measure()
    assert len(report["matches_g3"]) == 12
    assert all(report["matches_g3"].values())
    assert report["passed"]
