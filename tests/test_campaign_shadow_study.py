"""Self-contained shadow coverage and preparation controls. No research packages or network."""
import ast
import json
import subprocess

import pytest

from mipdelta.shadow_snapshot import api_snapshot
from mipdelta.shadow_sources import allowed


@pytest.mark.parametrize("name", ["tokens.py", "keys.py", "keywords.py", "KeyList.py", "tokenizer/api.py",
                                  "credential_types.py", "secretariat.pyi", "secrets/helpers.py"])
def test_python_module_names_are_not_sensitive_by_substring(name):
    assert allowed(name)


@pytest.mark.parametrize("name", [".env.py", ".ENV.local/x.py", "x/env.pem/mod.py", "a\\tls.KEY\\test.py",
                                  "name.pem", "api.key", "c:/src/f.py", "secrets.py", "credential.pyi"])
def test_sensitive_files_are_not_sources(name):
    assert not allowed(name)


def check(body, document=None):
    tree = ast.parse("from fastapi import FastAPI, APIRouter\napp = FastAPI()\n" + body)
    hits, counts = api_snapshot({"api.py": tree}, document)
    return [h.detector for h in hits], counts


@pytest.mark.parametrize("other", ["req: Request", "payload: BodyModel", "db = Depends(get_session)",
                                    "other: Annotated[str, Depends(provider)]"])
def test_mixed_signature_can_prove_path_binding_only(other):
    hits, counts = check(f"@app.get('/a/{{id}}')\nasync def load(id: int, *, {other}): pass",
                         {"paths": {"/a/{id}": {"get": {}}}})
    assert hits == [] and counts["path_checks"] == 1
    assert not counts.get("contract_checks")


def test_missing_path_despite_body_and_request():
    hits, counts = check("@app.post('/a/{id}')\ndef update(req: Request, item: Item): pass")
    assert hits == ["api_path_binding"] and counts["path_checks"] == 1


@pytest.mark.parametrize("args", ["id: Request", "id: int = Depends(get_id)", "id: Model",
                                  "item: int = Path(alias='id')", "other = Depends(load_id)", "**kwargs"])
def test_injection_alias_or_unknown_binding_abstains(args):
    hits, counts = check(f"@app.get('/a/{{id}}')\ndef read({args}): pass")
    assert hits == [] and counts == {"unsupported": 1}


def test_types_for_path_only_with_opaque_body():
    op = {"parameters": [{"in": "path", "name": "id", "schema": {"type": "integer"}, "required": True}]}
    hits, counts = check("@app.post('/a/{id}')\ndef change(id: str, item: Item): pass",
                         {"paths": {"/a/{id}": {"post": op}}})
    assert hits == ["api_type"] and counts["path_checks"] == counts["path_type_checks"] == 1
    assert not counts.get("contract_checks")


def test_mount_order_prefix_and_multiple_mounts():
    hits, counts = check("""
router = APIRouter(prefix='/v1')
app.include_router(router, prefix='/early')
@router.get('/a/{id}')
def read(id: int, req: Request): pass
app.include_router(router, prefix='/users/{user_id}')
app.include_router(router, prefix='/public')
@router.get('/late/{missing}')
def late(): pass
""")
    assert hits == ["api_path_binding"]
    assert counts["path_checks"] == 2 and counts["unsupported"] == 1


@pytest.mark.parametrize("mount", ["app.include_router(router, prefix=PREFIX)",
                                   "app.include_router(router, dependencies=[Depends(user)])",
                                   "other.include_router(router)", "router = other\napp.include_router(router)",
                                   "app.include_router(router, prefix='bad')"])
def test_opaque_mounts_are_not_proof(mount):
    hits, counts = check("router = APIRouter()\n@router.get('/a/{id}')\ndef read(): pass\n" + mount)
    assert hits == [] and counts == {"unsupported": 1}


def test_duplicate_contract_keys_in_separate_apps_check_only_local_names():
    code = "@app.get('/a/{id}')\ndef f(id: int): pass\n"
    op = {"paths": {"/a/{id}": {"get": {}}}}
    hits, counts = check(code + "app = FastAPI()\n" + code, op)
    assert not hits and counts == {"path_checks": 2, "unsupported": 2, "unmatched_operations": 0}
    assert check(code + code) == ([], {"unsupported": 2})


def test_public_cache_preflight_and_offline_callback(tmp_path, monkeypatch, capsys):
    import sqlite3
    from mipdelta import shadow_sources as sources
    from mipdelta.precision_shadow import record_daily_run
    from mipdelta.shadow_daily import main

    repo = tmp_path / "upstream"
    repo.mkdir()

    def git(*args):
        return subprocess.check_output(["git", "-c", "user.name=Fixture", "-c",
                                        "user.email=fixture@example.invalid", "-c", "core.autocrlf=false",
                                        *args], cwd=repo).decode().strip()

    git("init", "-q")
    content = {}
    for n in range(2):
        body = f"value = {n}\n".encode()
        (repo / "model.py").write_bytes(body)
        git("add", "model.py")
        git("commit", "-qm", str(n))
        content[git("rev-parse", "HEAD")] = body
    base, head = content
    meta = dict(repository="fixture/repo", run_id="scan_" + "a"*32, status="completed",
                commit=head, mipcode_commit="f"*40)
    record = tmp_path / "record.json"
    record.write_text(json.dumps({"python_runs": [meta]}))
    cache = tmp_path / "cache"
    calls = []

    def trees(dest, name, rev):
        assert (name, rev) == (meta["repository"], head)
        git("config", "uploadpack.allowFilter", "true")
        git("clone", "--bare", "--no-local", "--filter=blob:none", str(repo), str(dest))

    class Connection:
        status = 200

        def __init__(self, host, timeout):
            assert host == "raw.githubusercontent.com" and timeout > 0

        def request(self, method, url):
            assert url.startswith("/fixture/repo/") and url.endswith("/model.py")
            self.rev = url.split("/")[-2]
            calls.append(self.rev)

        def getresponse(self):
            return self

        def read(self, size):
            assert size <= sources.MAX_SOURCE + 1
            return content[self.rev]

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def close(self):
            pass

    monkeypatch.setattr(sources, "fetch_trees", trees)
    monkeypatch.setattr(sources, "HTTPSConnection", Connection)
    argv = [str(record), "--prepare-cache", str(cache)]
    assert main(argv) == 0
    assert json.loads(capsys.readouterr().out)["input"]["prepared"] == 1
    assert calls == [head, base]
    assert not list(cache.rglob("*.sqlite3"))
    monkeypatch.setattr(sources, "prepare_cache", lambda *a: pytest.fail("unexpected fetch"))
    assert main(argv) == 0
    assert json.loads(capsys.readouterr().out)["input"]["cached"] == 1
    output = tmp_path / "offline"
    assert main([str(record), "--cache-dir", str(cache), "--output", str(output)]) == 0
    assert json.loads(capsys.readouterr().out)["input"]["mode_pair"] == 1
    detail = {"run": {"id": meta["run_id"], "target": dict(meta, profile="python"),
                      "tool": {"mipcode_commit": meta["mipcode_commit"]}}}
    record_daily_run(tmp_path / "ledger", cache, detail)
    with sqlite3.connect(tmp_path / "shadow-observations.sqlite3") as db:
        receipt = json.loads(db.execute("SELECT payload FROM observations").fetchone()[0])
        assert receipt["source_mode"] == "pair" and receipt["base_commit"] == base
    assert calls == [head, base]


def test_failed_acquisition_never_publishes_and_batch_limit_is_hard(tmp_path, monkeypatch, capsys):
    from mipdelta import shadow_sources as sources
    from mipdelta.shadow_daily import main

    def fail(stage, repository, head):
        (stage / "incomplete").touch()
        raise OSError("offline")

    monkeypatch.setattr(sources, "fetch_trees", fail)
    cache = tmp_path / "cache"
    record = tmp_path / "record.json"
    rows = [dict(status="completed", repository="test/repo", run_id="scan_" + c*32,
                 commit=c*40, mipcode_commit="c"*40) for c in "ab"]
    record.write_text(json.dumps({"python_batches": [{"targets": rows}]}))
    assert main([str(record), "--prepare-cache", str(cache), "--max-fetches", "1"]) == 1
    counts = json.loads(capsys.readouterr().out)["input"]
    assert counts == {"completed": 2, "fetch_failed": 1, "fetch_deferred": 1}
    assert not list((cache / "objects").iterdir())
    with pytest.raises(ValueError):
        sources.prepare_cache(cache, "../invalid", "f"*40)


def test_empty_cache_is_not_a_successful_preflight(tmp_path, capsys):
    from mipdelta.shadow_sources import cache_path
    from mipdelta.shadow_daily import main
    row = dict(status="completed", repository="test/repo", run_id="scan_" + "7"*32,
               commit="5"*40, mipcode_commit="6"*40)
    record = tmp_path / "record.json"
    record.write_text(json.dumps({"python_runs": [row]}))
    cache_path(tmp_path, row["repository"], row["commit"]).mkdir(parents=True)
    assert main([str(record), "--prepare-cache", str(tmp_path)]) == 1
    assert json.loads(capsys.readouterr().out)["input"]["invalid_cache"] == 1
