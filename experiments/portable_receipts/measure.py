"""Run with python -m experiments.portable_receipts.measure [OUTPUT.json]."""

import argparse
from contextlib import closing
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

from .airlock import Airlock, Request, sha256


# Expected client observations and ordered intent IDs in the effect ledger.
EXPECTED = {
    "acknowledged": (["committed", "replayed"], ["A"]),
    "lost": (["lost", "replayed", "replayed"], ["A"]),
    "lost_after_revision": (["lost", "replayed", "replayed"], ["A"]),
    "equal_inputs": (["committed", "committed"], ["A", "B"]),
    "changed_payload": (["committed", "intent_collision"], ["A"]),
    "changed_frame": (["committed", "intent_collision"], ["A"]),
    "stale": (["stale_snapshot"], []),
    "restored": (["stale_snapshot"], []),
    "changed_text": (["invalid_hydration"], []),
    "changed_omissions": (["invalid_hydration"], []),
    "inactive": (["inactive_pin"], []),
    "conflict": (["conflicting_pins"], []),
}


class SnapshotKey(Airlock):
    def _key(self, request):
        return request.caller, request.frame["snapshot_sha256"]


class PerAttempt(Airlock):
    attempt = 0

    def submit(self, request):
        self.attempt += 1
        return super().submit(request)

    def _key(self, request):
        return request.caller, str(self.attempt)


class Unchecked(Airlock):
    def _refusal(self, frame):
        reason = super()._refusal(frame)
        return None if reason == "stale_snapshot" else reason


def publish(store, text="draft α", state="active"):
    return store.publish(
        {"draft": text, "notes": "withheld"},
        omissions=["notes"],
        pins={"review": {"revision": 1, "state": state, "text": "local only"}},
    )


def exercise(store, name, frame):
    request = Request("alice", "A", frame, "append", "queue", "item")
    if name in ("lost", "lost_after_revision"):
        store.submit(request)  # Commit completes. The client receives no result.
        if name == "lost_after_revision":
            publish(store, "revised")
        return [None, store.probe(request), store.submit(request)]
    if name in ("acknowledged", "equal_inputs", "changed_payload", "changed_frame"):
        first = store.submit(request)
        if name == "equal_inputs":
            request = replace(request, intent_id="B")
        elif name == "changed_payload":
            request = replace(request, payload="replacement")
        elif name == "changed_frame":
            request = replace(request, frame=publish(store, "revised"))
        return [first, store.submit(request)]
    if name in ("stale", "restored"):
        publish(store, "revised")
        if name == "restored":
            publish(store)
    elif name == "changed_text":
        frame["context"]["sources"]["draft"] += " "
    elif name == "changed_omissions":
        frame["omissions"].clear()
    return [store.submit(request)]


def observe(store, name):
    state = name if name in ("inactive", "conflict") else "active"
    frame = publish(store, state=state)
    # Retain an allowed and a refused hydration independently of action receipts.
    sample = {}
    if name in ("acknowledged", "inactive"):
        sample["hydration"] = {"frame": frame, "hydration_sha256": sha256(frame)}
    responses = exercise(store, name, frame)
    statuses = ["lost" if r is None else r.status for r in responses]
    ledger = store.db.execute(
        "SELECT effect_id, intent_id FROM effects ORDER BY effect_id"
    ).fetchall()
    effects = [intent for _, intent in ledger]
    stored = [
        json.loads(row[0]) for row in store.db.execute("SELECT body FROM receipts ORDER BY rowid")
    ]
    expected, intents = EXPECTED[name]
    valid = [(r["effect_id"], r["intent_id"]) for r in stored] == ledger
    # A dropped reply consumes a ledger entry. A retry must refer to that same entry.
    delivered = [r.receipt if r is not None else None for r in responses]
    index = -1
    for receipt, status in zip(delivered, expected):
        if status in ("committed", "lost"):
            index += 1
        if status in ("committed", "replayed"):
            valid &= 0 <= index < len(stored) and receipt == stored[index]
        else:
            valid &= receipt is None
    return {
        **sample,
        "statuses": statuses,
        "effects": effects,
        "receipts": stored,
        "returned_effect_ids": [r["effect_id"] if r is not None else None for r in delivered],
        "matched": statuses == expected and effects == intents and valid,
    }


def study(store_type, cases):
    observations = {}
    duplicates = missing = stale = 0
    for name in cases:
        with closing(sqlite3.connect(":memory:")) as db:
            row = observations[name] = observe(store_type(db), name)
        statuses, intents = EXPECTED[name]
        effects = row["effects"]
        duplicates += len(effects) - len(set(effects))
        if len(intents) > 1:
            missing += len(set(intents) - set(effects))
        if statuses == ["stale_snapshot"]:
            if (
                effects
                or row["receipts"]
                or row["returned_effect_ids"] != [None]
                or row["statuses"][0] in ("committed", "replayed")
            ):
                stale += 1
    return {
        "counts": {
            "cases": len(observations),
            "matched": sum(row["matched"] for row in observations.values()),
            "duplicate_effects": duplicates,
            "missing_distinct_effects": missing,
            "stale_receipt_acceptances": stale,
        },
        "observations": observations,
    }


def measure():
    candidate = study(Airlock, EXPECTED)
    controls = {
        "snapshot_key": study(SnapshotKey, ["equal_inputs"]),
        "per_attempt": study(PerAttempt, ["lost"]),
        "unchecked": study(Unchecked, ["stale", "restored"]),
    }
    counts = candidate["counts"]
    passed = (
        counts["matched"] == counts["cases"]
        and counts["duplicate_effects"] == 0
        and counts["missing_distinct_effects"] == 0
        and counts["stale_receipt_acceptances"] == 0
        and controls["snapshot_key"]["counts"]["missing_distinct_effects"] == 1
        and controls["per_attempt"]["counts"]["duplicate_effects"] == 1
        and controls["unchecked"]["counts"]["stale_receipt_acceptances"] == 2
    )
    return {
        "target": 20,
        "scope": "synthetic, one SQLite :memory: session per case",
        "source_sha256_lf": {
            name: hashlib.sha256(
                Path(__file__).with_name(name).read_text(encoding="utf-8").encode()
            ).hexdigest()
            for name in ("protocol.md", "airlock.py", "measure.py", "test_receipts.py")
        },
        "candidate": candidate,
        "controls": controls,
        "passed": passed,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Measure synthetic Target 20 retry receipts.")
    parser.add_argument("output", type=Path, nargs="?", help="JSON file (default is stdout)")
    args = parser.parse_args()
    report = measure()
    data = (json.dumps(report, indent=2, ensure_ascii=False) + "\n").encode()
    if args.output:
        args.output.write_bytes(data)
    else:
        sys.stdout.buffer.write(data)
    sys.exit(0 if report["passed"] else 1)
