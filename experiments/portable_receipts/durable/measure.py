"""Run with python -m experiments.portable_receipts.durable.measure [OUTPUT.json]."""

import argparse
from contextlib import closing
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

from ..airlock import Request, canonical, sha256
from ..measure import EXPECTED, observe, publish
from .store import WalAirlock
from .worker import inspect


EXIT = {"before_commit": 73, "after_commit": 74}
HERE = Path(__file__).resolve().parent


def child(path, phase, request):
    return subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "experiments.portable_receipts.durable.worker",
            str(path),
            phase,
        ],
        cwd=HERE.parents[2],
        input=canonical(asdict(request)).encode(),
        capture_output=True,
        timeout=30,
    )


def summary(rows, frame):
    return {
        "integrity": rows["integrity"],
        "revision": rows["revision"],
        "frame_matches": rows["revision"] == frame["revision"] and rows["frame"] == frame,
        "effects": len(rows["effects"]),
        "receipts": len(rows["receipts"]),
    }


def trial(point):
    committed = point == "after_commit"
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "study.db"
        with closing(sqlite3.connect(path)) as db:
            store = WalAirlock(db)
            publish(store, "initial")
            frame = publish(store)
        request = Request("alice", "A", frame, "append", "queue", "item")
        writer = child(path, point, request)
        if writer.returncode != EXIT[point] or writer.stdout:
            raise RuntimeError(f"unexpected writer exit {writer.returncode}: {writer.stderr!r}")
        wal = path.with_name(path.name + "-wal")
        has_wal = wal.exists() and wal.stat().st_size > 32
        restart = child(path, "recover", request)
        if restart.returncode:
            raise RuntimeError(f"recovery failed: {restart.stderr!r}")
        recovered = json.loads(restart.stdout)
        with closing(sqlite3.connect(path)) as db:
            final = inspect(db)

    before = recovered["before"]
    after = recovered["after"]
    new_frame = recovered["new_frame"]
    receipt = {
        "caller": "alice",
        "intent_id": "A",
        "effect_id": 1,
        "snapshot_sha256": frame["snapshot_sha256"],
        "hydration_sha256": sha256(frame),
        "action_sha256": sha256({"action": "append", "destination": "queue", "payload": "item"}),
    }
    effects = [[1, "alice", "A", "append", "queue", "item"]]
    receipts = [["alice", "A", receipt]]
    replay = {"status": "replayed", "receipt": receipt}
    collision = {"status": "intent_collision", "receipt": None}
    before_summary = summary(before, frame)
    final_summary = summary(final, new_frame)
    passed = (
        (not committed or has_wal)
        and before_summary["integrity"] == final_summary["integrity"] == "ok"
        and before_summary["frame_matches"]
        and before_summary["revision"] == 2
        and before["effects"] == (effects if committed else [])
        and before["receipts"] == (receipts if committed else [])
        and recovered["probe"] == (replay if committed else {"status": "unknown", "receipt": None})
        and recovered["retry"]
        == (replay if committed else {"status": "committed", "receipt": receipt})
        and after
        == {
            "probe": replay,
            "retry": replay,
            "changed_payload": collision,
            "rebound": collision,
            "stale": {"status": "stale_snapshot", "receipt": None},
        }
        and final_summary["frame_matches"]
        and final_summary["revision"] == 3
        and final["effects"] == effects
        and final["receipts"] == receipts
    )
    return {
        "exit_code": writer.returncode,
        "ack_bytes": len(writer.stdout),
        "wal_before_reopen": has_wal,
        "before_retry": before_summary,
        "probe": recovered["probe"]["status"],
        "retry": recovered["retry"]["status"],
        "after_revision": {name: row["status"] for name, row in after.items()},
        "final": final_summary,
        "receipt": recovered["retry"]["receipt"],
        "passed": passed,
    }


def compare_g3():
    archive = json.loads((HERE.parent / "target-20-results.json").read_text(encoding="utf-8"))
    retained = archive["candidate"]["observations"]
    if retained.keys() != EXPECTED.keys() or not retained:
        raise RuntimeError("G3 case inventory changed")
    matches = {}
    with TemporaryDirectory() as tmp:
        for i, name in enumerate(retained):
            with closing(sqlite3.connect(Path(tmp) / f"{i}.db")) as db:
                matches[name] = observe(WalAirlock(db), name) == retained[name]
    return matches


def measure():
    cases = {point: trial(point) for point in EXIT}
    matches = compare_g3()
    sources = [
        "protocol.md",
        "store.py",
        "worker.py",
        "measure.py",
        "test_durable.py",
        "../airlock.py",
        "../measure.py",
        "../target-20-results.json",
    ]
    return {
        "target": 20,
        "scope": "SQLite WAL / FULL, abrupt local process exit",
        "source_sha256_lf": {
            name: hashlib.sha256((HERE / name).read_text(encoding="utf-8").encode()).hexdigest()
            for name in sources
        },
        "cases": cases,
        "matches_g3": matches,
        "passed": all(row["passed"] for row in cases.values()) and all(matches.values()),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Measure Target 20 SQLite WAL crash recovery.")
    parser.add_argument("output", type=Path, nargs="?")
    args = parser.parse_args()
    report = measure()
    data = (json.dumps(report, indent=2) + "\n").encode()
    if args.output:
        args.output.write_bytes(data)
    else:
        sys.stdout.buffer.write(data)
    sys.exit(0 if report["passed"] else 1)
