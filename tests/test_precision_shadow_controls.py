import contextlib
import io
import json
import sqlite3
import subprocess

import pytest

from mipdelta.delta import analyze_delta
from mipdelta.precision_controls import evaluate_mutants
from mipdelta.precision_shadow import cached_pair, observe, weekly, write_observation


def fixture():
    return {"run_id": "scan_" + "a" * 32, "repository": "Owned/Palette", "commit": "1" * 40,
            "mipcode_commit": "1234abcd", "base_commit": "2" * 40,
            "before": {"codec.py": "def label(x):\n    return str(x)\n"},
            "after": {"codec.py": "def label(x, prefix=None):\n    if prefix:\n        return prefix + str(x)\n    return str(x)\n"}}


def test_feedback_and_duplicate_runs(tmp_path):
    ledger = tmp_path / "fp-ledger.jsonl"
    snap = fixture()
    native = analyze_delta(snap["before"], snap["after"])
    assert native == []
    stream = io.StringIO()
    with contextlib.redirect_stdout(stream):
        first = observe(snap)
        db = write_observation(ledger, first)
        write_observation(ledger, first)
    assert stream.getvalue() == ""
    assert not ledger.exists()
    hit, = [r for r in first["rows"] if r["candidate_ids"]]
    with sqlite3.connect(db) as conn:
        assert conn.execute("select count(*) from observations").fetchone()[0] == 1
    review = {k: hit[k] for k in ("run_id", "repository", "commit", "mipcode_commit", "rule")}
    for disposition in (None, "verified", "waived", "false_positive", "held"):
        row = dict(review, disposition=disposition, candidate_id=hit["candidate_ids"][0])
        ledger.write_text(json.dumps(row) + "\n" if disposition else "", encoding="utf-8")
        groups = weekly(ledger)["groups"]
        truth, = [r for r in groups if r["rule"] == hit["rule"]]
        assert truth[disposition or "no_feedback"] == 1
        assert truth["advisory_bytes"] == truth["display_weight"] == 0
        assert truth["reviewed_precision"] == (1 if disposition == "verified" else 0 if disposition == "false_positive" else None)
        assert len([r for r in groups if r.get("zero_hit_runs") == 1]) == 2
    with pytest.raises(ValueError, match="conflicting snapshot"):
        write_observation(ledger, observe(dict(snap, before={})))
    # Absence of a source pair is a coverage gap, even on retry after a paired run.
    gap = {k: v for k, v in snap.items() if k not in ("before", "after", "base_commit")}
    write_observation(ledger, observe(gap))
    new = dict(gap, run_id="scan_" + "b" * 32)
    write_observation(ledger, observe(new))
    assert all(g["unevaluated"] == 1 for g in weekly(ledger)["groups"])
    write_observation(ledger, observe(dict(snap, run_id=new["run_id"])))
    assert all(g["evaluated"] == 2 for g in weekly(ledger)["groups"])


def test_unknown_partial_and_empty_pairs():
    x = fixture()
    with pytest.raises(ValueError):
        observe({k: v for k, v in x.items() if k != "before"})
    assert all(r["status"] == "partial" for r in observe(dict(x, after={"f.py": "def bad(:"}))["rows"])
    assert all(r["candidate_ids"] == [] and r["status"] == "evaluated" for r in observe(dict(x, before={}, after={}))["rows"])


def test_owned_mutants_gate_the_observable_behavior_and_detector():
    report = evaluate_mutants()
    assert report["all_passed"]
    rows = {r["id"]: r for r in report["cases"]}
    assert len({r["sha256"] for r in rows.values()}) == 4
    assert rows["drop_forwarded_field"]["different_outputs"] == rows["swap_fields"]["different_outputs"] == 65280
    assert rows["drop_forwarded_field"]["detectors"] == ["delegating_wrapper_review"]
    assert rows["equivalent_container"]["different_outputs"] == 0
    assert rows["swap_fields"]["detector_gate"] == "exploratory"


def test_local_pair_reads_pinned_git_objects_and_marks_missing_parent(tmp_path):
    def git(*args):
        return subprocess.check_output(["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid",
                                        *args], cwd=tmp_path).decode().strip()
    git("init", "-q")
    file = tmp_path / "codec.py"
    file.write_bytes(b"value = 1\n")
    git("add", "codec.py")
    git("commit", "-qm", "first")
    base = git("rev-parse", "HEAD")
    assert "gap" in cached_pair(tmp_path, base)
    file.write_bytes(b"value = 2\n")
    git("add", "codec.py")
    git("commit", "-qm", "second")
    file.write_bytes(b"value = 3\n")
    pair = cached_pair(tmp_path, git("rev-parse", "HEAD"))
    assert pair == {"base_commit": base, "before": {"codec.py": "value = 1\n"},
                    "after": {"codec.py": "value = 2\n"}, "partial": False}
