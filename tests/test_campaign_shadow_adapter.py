import json
import sqlite3
import subprocess

import pytest

from mipdelta.precision_shadow import observe, record_daily_run, weekly, write_observation
from mipdelta.shadow_daily import daily_runs, main
from mipdelta.shadow_sources import MAX_SOURCE, allowed, cached_sources

META = {"repository": "fixture/library", "run_id": "scan_" + "a" * 32,
        "commit": "1" * 40, "mipcode_commit": "2" * 40}
API = """from fastapi import FastAPI
app = FastAPI()
@app.get('/item/{ident}')
async def item(count: int):
    raise AssertionError('must never be imported')
raise AssertionError('must never be imported')
"""


def as_record(meta):
    row = {k: meta[k] for k in ("repository", "run_id", "commit")}
    return {"preflight": {"runtime_mipcode_commit": meta["mipcode_commit"]},
            "python_batches": [{"targets": [dict(row, status="completed"), {"status": "pending"}]}]}


def test_both_shapes_without_fabricating_run_ids():
    record = as_record(META)
    target = record["python_batches"][0]["targets"][0]
    record["python_runs"] = [target, {"status": "incomplete"}, {"status": "completed"},
                             dict(target, directory="subdirectory")]
    runs, counts = daily_runs(record)
    assert runs == [META]
    assert counts == {"completed": 4, "incomplete": 1, "unsupported_scope": 1,
                      "missing_identity": 1, "pending": 1, "duplicate": 1}
    record["python_runs"].append(dict(target, commit="8" * 40))
    with pytest.raises(ValueError, match="conflicting"):
        daily_runs(record)


def test_silent_single_head_feedback_exact_id_and_pair_upgrade(tmp_path, capsys):
    ledger = tmp_path / "fp-ledger.jsonl"
    files = {"routes.py": API}
    receipt = observe(dict(META, files=files))
    assert "must never" not in json.dumps(receipt)
    row, = [r for r in receipt["rows"] if r["candidate_ids"]]
    assert row["rule"] == "api_path_binding" and row["status"] == "evaluated"
    assert all(r["status"] == "unevaluated" for r in receipt["rows"] if r != row)
    assert capsys.readouterr().out == ""
    write_observation(ledger, observe(META))
    write_observation(ledger, receipt)
    review = dict(META, rule=row["rule"], candidate_id=row["candidate_ids"][0], disposition="verified")
    ledger.write_text(json.dumps(review), encoding="utf-8")
    report = weekly(ledger)
    assert sum(g.get("verified", 0) for g in report["groups"]) == 1
    pair = observe(dict(META, before={}, after=files, base_commit="f" * 40,
                        snapshot_rules=["api_contract"]))
    db = write_observation(ledger, pair)
    write_observation(ledger, receipt)
    with sqlite3.connect(db) as conn:
        payload, = conn.execute("SELECT payload FROM observations").fetchone()
        assert json.loads(payload)["source_mode"] == "pair"
    with pytest.raises(ValueError, match="conflicting"):
        write_observation(ledger, observe(dict(META, files={})))
    ledger.write_text(json.dumps(dict(review, commit="9" * 40)), encoding="utf-8")
    with pytest.raises(ValueError, match="identity"):
        weekly(ledger)


def test_static_openapi_and_abstention():
    op = {"parameters": [{"in": "path", "name": "ident", "schema": {"type": "string"}, "required": True}]}
    document = {"paths": {"/item/{ident}": {"get": op}}}
    simple = API.replace("count: int", "ident: int")
    result = observe(dict(META, files={"route.py": simple}, openapi=document))
    assert [r["rule"] for r in result["rows"] if r["candidate_ids"]] == ["api_type"]
    opaque = API.replace("count: int", "count: int = Depends(load)")
    rows = observe(dict(META, files={"app.py": opaque}, openapi=document))["rows"]
    assert all(r["status"] == "unevaluated" and not r["candidate_ids"] for r in rows)
    result = observe(dict(META, files={"app.py": API, "bad.py": "def bad(:"}))
    assert [r["status"] for r in result["rows"] if r["candidate_ids"]] == ["partial"]
    with pytest.raises(ValueError, match="unqualified"):
        observe(dict(META, files={}, snapshot_rules=["codec_drift"]))


@pytest.mark.parametrize("path", ["a/Secret.py", "credential.py", "private.pem/a.py", "server.key/a.py",
                                  ".env/config.py", "a/../other.py", "notes.txt"])
def test_path_admission_before_object_selection(path):
    assert not allowed(path)
    with pytest.raises(ValueError, match="permitted"):
        observe(dict(META, files={path: ""}))


def test_inline_bounds():
    with pytest.raises(ValueError, match="limit"):
        observe(dict(META, files={"f.py": "x" * (MAX_SOURCE + 1)}))


def test_local_cli_and_daily_fallback_to_head(tmp_path, capsys):
    def git(*args):
        return subprocess.check_output(["git", "-c", "user.name=Fixture", "-c",
                                        "user.email=fixture@example.invalid", *args],
                                       cwd=tmp_path).decode().strip()

    git("init", "-q")
    (tmp_path / "api.py").write_text(API, encoding="utf-8")
    git("add", "api.py")
    git("commit", "-qm", "first")
    meta = dict(META, commit=git("rev-parse", "HEAD"))
    cache = cached_sources(tmp_path, meta["commit"])
    assert cache["files"] == {"api.py": API} and "gap" in cache
    registry = tmp_path / "checkouts.json"
    registry.write_text(json.dumps({meta["repository"]: str(tmp_path)}), encoding="utf-8")
    record = tmp_path / "run-record.json"
    record.write_text(json.dumps(as_record(meta)), encoding="utf-8")
    output = tmp_path / "sidecar"
    argv = [str(record), "--checkouts", str(registry), "--output", str(output)]
    assert main(argv) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["input"]["mode_snapshot"] == 1
    assert sum(g.get("no_feedback", 0) for g in report["groups"]) == 1
    with pytest.raises(FileExistsError):
        main(argv)
    detail = {"run": {"id": meta["run_id"], "target": dict(meta, profile="python"),
                      "tool": {"mipcode_commit": meta["mipcode_commit"]}}}
    ledger = tmp_path / "fp-ledger.jsonl"
    ledger.touch()
    record_daily_run(ledger, tmp_path, detail)
    assert any(g.get("no_feedback") for g in weekly(ledger)["groups"])
    assert cached_sources(tmp_path, "0" * 40) == {"gap": "cached revision unavailable"}



def test_legacy_gap_and_legacy_pair_are_immutable_on_retry(tmp_path):
    from mipdelta.precision_shadow import report_text

    assert report_text("abcdef", 3) == "ab\u2026"
    ledger = tmp_path / "fp-ledger.jsonl"
    pair = observe(dict(META, before={}, after={"m.py": "x = 1"}, base_commit="a" * 40))
    metadata = observe(META)
    for i, receipt in enumerate((metadata, pair)):
        dest = tmp_path / str(i)
        dest.mkdir()
        ledger = dest / "fp-ledger.jsonl"
        legacy = {k: receipt[k] for k in ("schema", "input_sha256", "base_commit", "coverage_note", "rows")}
        db = write_observation(ledger, legacy)
        write_observation(ledger, receipt)
        write_observation(ledger, metadata)
        with sqlite3.connect(db) as conn:
            assert json.loads(conn.execute("SELECT payload FROM observations").fetchone()[0]) == legacy
        if i:
            with pytest.raises(ValueError, match="conflicting"):
                write_observation(ledger, observe(dict(META, before={}, after={}, base_commit="c" * 40)))
        else:
            write_observation(ledger, pair)
            with sqlite3.connect(db) as conn:
                assert json.loads(conn.execute("SELECT payload FROM observations").fetchone()[0]) == pair
