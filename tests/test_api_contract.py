"""Regression cases for wire equivalence, exact binding, confidence tiering, and downstream observation."""
from enum import Enum
from pathlib import Path
from typing import Annotated, Literal, Optional

import pytest
from semantic_lod.compiler import build_mip_container, parse_python_file

from mipdelta.api_contract import (
    Unsupported,
    align_operations,
    build_index,
    compare,
    contract_operations,
    evaluate_forwarding,
    finding,
    wire_type,
)


def _report_for(app, spec):
    here = Path(__file__).resolve()
    mod = "mod://" + here.name
    idx = {"l1_blueprints": {mod: parse_python_file(here, here.name, use_tree_sitter=False, include_nested=True)}}
    return compare(app, spec, here.parent, idx)


def test_local_refs_and_path_parameter_override():
    inherited = {"in": "query", "name": "edition", "schema": {"type": "integer"}}
    op = {"parameters": [{"$ref": "#/components/parameters/ed~1ition"}]}
    doc = {
        "paths": {"/books": {"get": op, "parameters": [inherited]}},
        "components": {
            "parameters": {
                "ed/ition": dict(inherited, required=True, schema={"anyOf": [{"type": "integer"}, {"type": "null"}]})
            }
        },
    }
    fields = contract_operations(doc)[0]["GET /books"]["fields"]
    assert fields == {"query/edition": {"required": True, "type": "integer"}}
    assert wire_type({"type": ["string", "null"]}, {}) == "string"
    assert wire_type({"const": False}, {}) == "enum[false]"
    with pytest.raises(Unsupported):
        wire_type({"$ref": "other.json#/X"}, {})
    with pytest.raises(Unsupported):
        wire_type({"$ref": "#/s"}, {"s": {"type": "array", "items": {"$ref": "#/s"}}})


def test_probe_requires_a_distinguishable_observed_drop():
    reg = {"fields": {"query/n": {}}, "binding": {"l2": "sym://routes.py#items"}}
    report = {"registrations": {"GET /": [reg]}, "unscored": {}, "aligned_operations": {"GET /": "GET /"}}
    probe = {
        "operation": "GET /",
        "wire": "query/n",
        "sink": "adapter.arg",
        "expected_default": 1,
        "observations": [
            {"status": 200, "sink_values": [1]},
            {"status": 200, "supplied": 2, "sink_values": [1]},
            {"status": 200, "supplied": 3, "sink_values": [1]},
        ],
    }
    res = evaluate_forwarding(report, probe)
    assert res["finding"]["detector"] == "api_dropped_parameter"
    assert res["finding"]["confidence"] == "medium"
    probe["observations"][1]["sink_values"] = [2]
    assert evaluate_forwarding(report, probe)["outcome"] == "unknown"
    probe["observations"][2]["sink_values"] = [3]
    assert evaluate_forwarding(report, probe)["outcome"] == "forwarded"
    probe["observations"][2]["status"] = 422
    assert evaluate_forwarding(report, probe)["outcome"] == "unknown"


def test_confidence_tiering_separates_blocking_and_informational_rules():
    assert finding("route_missing", "GET /x", {}, "missing")["confidence"] == "high"
    assert finding("path_binding", "GET /x/{a}", {}, "mismatch")["confidence"] == "high"
    assert finding("required", "GET /x", {}, "req")["confidence"] == "high"
    assert finding("route_extra", "GET /x", {}, "extra")["confidence"] == "low"
    assert finding("path_template_name", "GET /x/{a}", {}, "name")["confidence"] == "low"


def test_nested_index_cache_isolated_and_duplicate_names_have_spans(tmp_path):
    (tmp_path / "app.py").write_text(
        "def factory(flag):\n    if flag:\n        def draw(): return 1\n    else:\n        def draw(): return 2\n    return draw\n",
        encoding="utf-8",
    )

    def build(nested):
        return build_mip_container(str(tmp_path), incremental=True, include_nested_python=nested)

    original = build(False)
    nested = build(True)
    module = "mod://app.py"
    assert nested["incremental_stats"]["reparsed_modules"] == [module]
    assert {s for s in nested["l1_blueprints"][module]["l2_mechanics"] if "<locals>" in s} == {
        "sym://app.py#factory.<locals>.draw@3",
        "sym://app.py#factory.<locals>.draw@5",
    }
    assert build(True)["incremental_stats"]["reused_modules_count"] == 1
    reverted = build(False)
    assert original["l1_blueprints"][module]["l2_mechanics"] == reverted["l1_blueprints"][module]["l2_mechanics"]


def test_in_process_build_index(tmp_path):
    (tmp_path / "svc.py").write_text("def outer():\n    def inner():\n        return 1\n    return inner\n", encoding="utf-8")
    idx = build_index(tmp_path)
    assert "sym://svc.py#outer.<locals>.inner" in idx["l1_blueprints"]["mod://svc.py"]["l2_mechanics"]


def test_mounted_router_dependencies_and_python_types():
    fastapi = pytest.importorskip("fastapi")
    pydantic = pytest.importorskip("pydantic")
    _ = pydantic
    APIRouter = fastapi.APIRouter
    Depends = fastapi.Depends
    FastAPI = fastapi.FastAPI

    class Paper(str, Enum):
        matte = "matte"
        gloss = "gloss"

    def controls(verbose: bool, stock: Paper = Paper.matte):
        return verbose, stock

    def dimensions(flags=Depends(controls)):
        return flags

    router = APIRouter(prefix="/prints")

    @router.get("/{number}")
    def render(number: int, scale: Optional[float] = None, setting=Depends(dimensions)):
        return number

    sub = FastAPI()
    sub.include_router(router)
    app = FastAPI()
    app.mount("/v1", sub)
    spec = sub.openapi()
    spec["paths"] = {"/v1" + k: v for k, v in spec["paths"].items()}
    result = _report_for(app, spec)
    key = "GET /v1/prints/{number}"
    (route,) = result["registrations"][key]
    assert route["binding"]["l2"].endswith("<locals>.render")
    assert route["fields"] == {
        "path/number": {"type": "integer", "required": True},
        "query/scale": {"type": "number", "required": False},
        "query/verbose": {"type": "boolean", "required": True},
        "query/stock": {"type": 'enum["gloss","matte"]', "required": False},
    }
    assert not result["findings"] and not result["unscored"]
    assert key in _report_for(app, app.openapi())["unscored"]


def test_model_query_aliases_and_literals():
    fastapi = pytest.importorskip("fastapi")
    pydantic = pytest.importorskip("pydantic")
    from mipdelta.api_contract import runtime_fields, walk_routes

    FastAPI = fastapi.FastAPI
    Query = fastapi.Query
    BaseModel = pydantic.BaseModel
    Field = pydantic.Field

    class Search(BaseModel):
        limit: int = 5
        order: Literal["up", "down"] = "up"
        ratio: Optional[float] = Field(default=None, alias="pixel-ratio")

    app = FastAPI()

    @app.get("/search")
    def lookup(filters: Annotated[Search, Query()]):
        return filters

    (route,) = [r for p, r, _ in walk_routes(app.routes) if p == "/search"]
    fields, gaps, _ = runtime_fields(route)
    assert not gaps
    assert fields == {
        "query/limit": {"required": False, "type": "integer"},
        "query/order": {"required": False, "type": 'enum["down","up"]'},
        "query/pixel-ratio": {"required": False, "type": "number"},
    }
    assert not _report_for(app, app.openapi())["findings"]


def test_ambiguous_or_unsupported_patterns_stay_visible():
    fastapi = pytest.importorskip("fastapi")
    FastAPI = fastapi.FastAPI

    first = {"GET /x/{a}": {}, "GET /x/{b}": {}}
    second = {"GET /x/{c}": []}
    assert align_operations(first, second) == ({}, set(first) | set(second))
    app = FastAPI()

    @app.get("/one")
    def one(page: int = 1):
        return page

    doc = app.openapi()
    doc["paths"]["/one"]["get"]["parameters"][0]["schema"] = {"type": "object"}
    result = _report_for(app, doc)
    assert len(result["registrations"]) == 1 and not result["findings"] and "GET /one" in result["unscored"]
    result = compare(app, doc, Path(__file__).parent, {"l1_blueprints": {}})
    assert result["registrations"]["GET /one"][0]["binding"]["error"] == "Missing L1 module"


def test_zero_boot_openapi_static_comparator_and_cli(tmp_path, capsys):
    import json
    from mipdelta import cli
    from mipdelta.api_contract import compare_openapi_to_python_sources

    spec = {
        "openapi": "3.1.0",
        "info": {"title": "Test", "version": "1.0"},
        "paths": {
            "/v1/items/{item_id}": {
                "get": {
                    "parameters": [
                        {"in": "path", "name": "item_id", "required": True, "schema": {"type": "string"}},
                        {"in": "query", "name": "limit", "required": True, "schema": {"type": "integer"}},
                        {"in": "query", "name": "cursor", "required": False, "schema": {"type": "string"}},
                    ]
                }
            },
            "/v1/health": {
                "get": {
                    "parameters": [
                        {"in": "query", "name": "verbose", "required": True, "schema": {"type": "boolean"}},
                    ]
                }
            },
            "/v1/opaque": {
                "get": {
                    "parameters": [
                        {"in": "query", "name": "token", "required": True, "schema": {"type": "string"}},
                    ]
                }
            },
        },
    }
    py_files = {
        "main.py": "from routes import router\napp.include_router(router, prefix='/v1')\n",
        "routes.py": (
            "router = APIRouter(prefix='/items')\n"
            "@router.get('/{item_id}')\n"
            "def get_item(wrong_id: str, limit: int = 10):\n"
            "    return wrong_id, limit\n"
        ),
        "health.py": (
            "@app.get('/v1/health')\n"
            "def health(verbose: bool = Query(True, alias='verbose')):\n"
            "    return verbose\n"
            "@app.get('/v1/opaque')\n"
            "def opaque(**kwargs):\n"
            "    return kwargs\n"
        ),
    }
    res = compare_openapi_to_python_sources(spec, py_files)
    assert res["static_routes"] == 3
    assert len(res["aligned_operations"]) == 3
    by_pair = {(f["detector"], f["symbol"]) for f in res["findings"]}
    assert ("api_path_binding", "get_item") in by_pair
    assert ("api_required", "get_item") in by_pair
    assert ("api_required", "health") in by_pair
    # Opaque **kwargs handler abstains cleanly
    assert not any(f["symbol"] == "opaque" for f in res["findings"])
    assert "GET /v1/opaque" in res["unscored"]

    # CLI --check-openapi roundtrip
    spec_file = tmp_path / "openapi.json"
    spec_file.write_text(json.dumps(spec), encoding="utf-8")
    for name, src in py_files.items():
        (tmp_path / name).write_text(src, encoding="utf-8")
    capsys.readouterr()
    rc = cli.main_cli(["--check-openapi", str(spec_file), "--root", str(tmp_path), "--fail-on-findings", "--json"])
    assert rc == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["mode"] == "check-openapi"
    assert payload["aligned_count"] == 3
    assert len(payload["findings"]) >= 3


def test_zero_boot_openapi_abstains_on_non_literal_prefix():
    from mipdelta.api_contract import extract_python_route_handlers

    extracted = extract_python_route_handlers(
        {"app.py": "r = APIRouter(prefix=SETTINGS_PREFIX)\n@r.get('/x')\ndef fx(): return 1\n"}
    )
    assert len(extracted["opaque_prefixes"]) == 1
    assert extracted["opaque_prefixes"][0]["router"] == "r"
