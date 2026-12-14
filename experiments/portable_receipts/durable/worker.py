"""Child processes for the paired local crash trials."""

from contextlib import closing
from dataclasses import asdict, replace
import json
import os
from pathlib import Path
import sqlite3
import sys

from ..airlock import Request, canonical
from ..measure import publish
from .store import WalAirlock


def inspect(db):
    """Read independently of the adapter, before it can initialize or mutate anything."""
    revision, frame = db.execute("SELECT revision, frame FROM context WHERE id=1").fetchone()
    return {
        "integrity": db.execute("PRAGMA integrity_check").fetchone()[0],
        "revision": revision,
        "frame": json.loads(frame),
        "effects": [list(row) for row in db.execute("SELECT * FROM effects ORDER BY effect_id")],
        "receipts": [
            [caller, token, json.loads(body)]
            for caller, token, body in db.execute("SELECT caller, token, body FROM receipts")
        ],
    }


def write(db, request, point):
    if point not in {"before_commit", "after_commit", "acknowledge"}:
        raise ValueError("unknown writer phase")
    store = WalAirlock(db)
    db.execute("PRAGMA wal_autocheckpoint=0")
    if point == "before_commit":
        # SQLite invokes this after both inserts while the transaction is open.
        db.create_function("interrupt_writer", 0, lambda: os._exit(73))
        db.execute("""CREATE TEMP TRIGGER interrupt_receipt AFTER INSERT ON receipts
                     BEGIN SELECT interrupt_writer(); END""")
    result = store.submit(request)
    if result.status != "committed" or db.in_transaction:
        raise RuntimeError("writer did not commit")
    if point == "after_commit":
        os._exit(74)  # No acknowledgement, connection close or Python cleanup.
    sys.stdout.buffer.write(canonical(asdict(result)).encode())


def recover(db, request):
    recovered = inspect(db)
    store = WalAirlock(db)
    probe = store.probe(request)
    retry = store.submit(request)
    new_frame = publish(store, "revised")
    after = {
        "probe": store.probe(request),
        "retry": store.submit(request),
        "changed_payload": store.submit(replace(request, payload="replacement")),
        "rebound": store.submit(replace(request, frame=new_frame)),
        "stale": store.submit(replace(request, intent_id="B")),
    }
    return {
        "before": recovered,
        "probe": asdict(probe),
        "retry": asdict(retry),
        "new_frame": new_frame,
        "after": {name: asdict(result) for name, result in after.items()},
    }


if __name__ == "__main__":
    path, phase = sys.argv[1:]
    req = Request(**json.loads(sys.stdin.buffer.read()))
    uri = Path(path).resolve().as_uri() + "?mode=rw"
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        if phase == "recover":
            sys.stdout.buffer.write(canonical(recover(connection, req)).encode())
        else:
            write(connection, req, phase)
