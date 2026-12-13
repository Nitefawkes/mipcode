"""Coverage is evidence of a check. An ambiguous registration cannot earn it."""
import json
import sqlite3

import pytest

from mipdelta.precision_shadow import observe, record_daily_run, weekly

META = dict(repository="example/project", commit="a" * 40, run_id="scan_" + "1" * 32,
            mipcode_commit="b" * 40)
API = """from fastapi import APIRouter, FastAPI
app = FastAPI()
@app.get('/ok/{id}')
def ok(id: int): pass
"""


@pytest.mark.parametrize("declaration", [
    "app = APIRouter()", "app = APIRouter(prefix='/foo')",
    "app = FastAPI(dependencies=[Depends(f)])", "app = other",
])
def test_uncertain_owner_abstains_and_counts(declaration):
    receipt = observe(dict(META, files={"a.py": API + declaration + """
@app.get('/bad/{id}')
def missing(): pass
"""}))
    assert receipt["snapshot_coverage"]["api_contract"] == {"path_checks": 1, "unsupported": 1}
    assert all(not row["candidate_ids"] for row in receipt["rows"])
    path, = [r for r in receipt["rows"] if r["rule"] == "api_path_binding"]
    assert path["status"] == "partial"


def detail():
    return {"run": {"id": META["run_id"], "target": dict(META, profile="python"),
                    "tool": {"mipcode_commit": META["mipcode_commit"]}}}


@pytest.mark.parametrize("field", ["commit", "repository", "mipcode_commit", "run_id"])
def test_daily_identity_must_agree_when_report_present(tmp_path, field):
    event = detail()
    event["report"] = {"target": {**event["run"]["target"]}, "tool": dict(event["run"]["tool"]),
                       "run_id": META["run_id"]}
    group = {"mipcode_commit": "tool", "run_id": None}.get(field, "target")
    (event["report"][group] if group else event["report"])[field] = "different"
    with pytest.raises(ValueError, match="identity"):
        record_daily_run(tmp_path / "ledger", tmp_path, event)
    assert not (tmp_path / "shadow-observations.sqlite3").exists()


def test_cache_miss_can_be_retried_then_filled(tmp_path):
    ledger = tmp_path / "ledger"
    ledger.touch()
    record_daily_run(ledger, tmp_path, detail())
    (tmp_path / "checkouts.json").write_text(json.dumps({META["repository"]: str(tmp_path / "absent")}))
    record_daily_run(ledger, tmp_path, detail())
    source = tmp_path / (META["run_id"] + ".json")
    source.write_text(json.dumps(dict(META, files={"a.py": API})))
    record_daily_run(ledger, tmp_path, detail())
    source.write_text(json.dumps(dict(META, before={}, after={"a.py": API}, base_commit="c" * 40)))
    record_daily_run(ledger, tmp_path, detail())
    assert weekly(ledger)["advisory_bytes"] == 0
    with sqlite3.connect(tmp_path / "shadow-observations.sqlite3") as db:
        payload, = db.execute("SELECT payload FROM observations").fetchall()
        assert json.loads(payload[0])["source_mode"] == "pair"
