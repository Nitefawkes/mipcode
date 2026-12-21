import hashlib
import re
import json
import pytest
from mipdelta.anchor_arguments import compare_anchor_arguments, compare_anchor_calls
from mipdelta.consumer_drift import ConsumerSource

pytest.importorskip("tree_sitter_typescript")
pytest.importorskip("tree_sitter_rust")
IDL = {
    "instructions": [
        {
            "name": "set_limits",
            "args": [
                {"name": "min_size", "type": "u64"},
                {"name": "max_size", "type": "u64"},
            ],
        }
    ]
}
PIN = hashlib.sha256(json.dumps(IDL, sort_keys=True).encode()).hexdigest()
TS = "program.methods.setLimits(minSize, maxSize).rpc()"
RS = "fn run(){client.request().args(program::instruction::SetLimits { max_size, min_size });}"


def check(text, lang="typescript", producer=PIN, idl=IDL):
    consumer = ConsumerSource(producer, hashlib.sha256(text.encode()).hexdigest(), text)
    return compare_anchor_arguments(
        idl, "set_limits", consumer, producer_rev=PIN, language=lang, receiver="program"
    )


@pytest.mark.parametrize(
    "lang,clean,swap",
    [
        ("typescript", TS, TS.replace("minSize, maxSize", "maxSize, minSize")),
        (
            "rust",
            RS,
            RS.replace("max_size, min_size", "max_size: min_size, min_size: max_size"),
        ),
    ],
)
def test_source_role_not_arity(lang, clean, swap):
    match = check(clean, lang)
    assert match.status == "matches"
    hit = check(swap, lang)
    assert len(hit.observed) == len(hit.expected) == 2
    assert hit.status == "drift" and hit.line == 1
    assert hit.request.observed == ("max_size", "min_size")
    assert (
        hit.request.execution_status == "not_run"
        and hit.request.impact_status == "unverified"
    )


@pytest.mark.parametrize(
    "text,lang",
    [
        (TS + ";" + TS, "typescript"),
        (TS.replace("minSize", "size"), "typescript"),
        (TS.replace("minSize", "maxSize"), "typescript"),
        (TS.replace("minSize", "compute()"), "typescript"),
        ("/* " + TS + " */", "typescript"),
        (TS.replace("program", "other"), "typescript"),
        (RS.replace("max_size, min_size", "max_size, ..rest"), "rust"),
        (RS.replace("max_size, min_size", "max_size, max_size"), "rust"),
        (RS.replace("max_size", "max_size: fetch()"), "rust"),
    ],
)
def test_ambiguous(text, lang):
    assert check(text, lang).status == "unknown"


def test_pins():
    assert check(TS, producer="0" * 40).status == "unknown"
    assert check(TS, idl={"instructions": IDL["instructions"] * 2}).status == "unknown"


def sites(src, idl=IDL, lang="typescript"):
    return compare_anchor_calls(
        idl,
        "set_limits",
        ConsumerSource(PIN, hashlib.sha256(src.encode()).hexdigest(), src),
        producer_rev=PIN,
        language=lang,
        receiver="program",
    )


def test_separate_calls_order_and_opaque_shift():
    idl = {
        "instructions": [
            {
                "name": "set_limits",
                "args": [
                    {"name": k, "type": "u64"}
                    for k in (
                        "min_size",
                        "trade_fee_rate",
                        "protocol_fee_rate",
                        "fund_fee_rate",
                    )
                ],
            }
        ]
    }
    prefix = "program.methods.setLimits"
    src = (
        "// π\n"
        + prefix
        + "(0, protocolFeeRate,fundFeeRate,foo()); "
        + prefix
        + "(minSize,tradeFeeRate,protocolFeeRate,fundFeeRate);\n"
        + prefix
        + "(0,protocolFeeRate,0,foo())"
    )
    rows = sites(src, idl)
    assert [r.status for r in rows] == ["drift", "matches", "unknown"]
    assert [r.line for r in rows] == [2, 2, 3]
    assert [r.start_byte for r in rows] == [
        m.start() for m in re.finditer(b"program", src.encode())
    ]
    assert rows[0].request.observed == ("?", "protocol_fee_rate", "fund_fee_rate", "?")
    assert (
        sites(src.replace("fundFeeRate", "protocolFeeRate"), idl)[0].status == "unknown"
    )
    assert len(sites(src, {})) == 3
    assert not sites("different.methods.setLimits(a,b);")


def test_rust_preserves_both_helpers():
    rows = sites(
        RS
        + "\n"
        + RS.replace("run", "other").replace(
            "max_size, min_size", "min_size:max_size,max_size:min_size"
        ),
        lang="rust",
    )
    assert [(r.line, r.status) for r in rows] == [(1, "matches"), (2, "drift")]


def test_optional_grammar_absent(monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "tree_sitter", None)
    assert check(TS).reason == "optional grammar unavailable"
    assert check(RS, "rust").status == "unknown"


@pytest.mark.parametrize("opaque", ["false", "42", "undefinedFn()", "{x: 1}"])
def test_partial(opaque):
    idl = {
        "instructions": [
            {
                "name": "setLimits",
                "args": IDL["instructions"][0]["args"]
                + [{"name": "flag", "type": "bool"}],
            }
        ]
    }
    text = (
        "// π\r\n\nprogram.methods.setLimits(new BN(cfg.maxSize), /* x */BigInt(minSize), "
        + opaque
        + ")"
    )
    r = check(text, idl=idl)
    assert (r.status, r.observed, r.line) == (
        "drift",
        ("max_size", "min_size", None),
        3,
    )
    assert r.request.observed[-1] == "?"
    assert check(text.replace("maxSize", "minSize"), idl=idl).status == "unknown"


def test_shape_evidence_and_abstentions():
    assert check(TS.replace(", maxSize", "")).request.comparison == "argument_arity"
    assert (
        check(RS.replace("max_size,", "other,"), "rust").request.comparison
        == "argument_fields"
    )
    assert (
        check(RS.replace("max_size,", "max_size: config.max_size,"), "rust").status
        == "matches"
    )
    assert check(TS.replace("minSize", "...rest")).status == "unknown"
    assert check(TS.replace("minSize", "new BN(minSize,10)")).status == "unknown"
    assert check(TS.replace("minSize", "new BN(cfg.minSize)")).status == "matches"
    assert (
        check("program.instruction.setLimits(minSize,maxSize,{accounts})").status
        == "matches"
    )
    assert (
        check("program.instruction.setLimits(minSize,maxSize,ctx)").status == "unknown"
    )
    assert (
        check(
            TS, idl={"instructions": [{"name": "setLimits", "args": []}]}
        ).request.comparison
        == "argument_arity"
    )


def test_generated_args_and_instruction_alias():
    alias = RS.replace("program::instruction", "ix")
    assert (
        check("use program::instruction as ix;\n" + alias, "rust").status == "matches"
    )
    assert check("use other::instruction as ix;\n" + alias, "rust").status == "unknown"
    assert (
        check(
            "fn f(){let x=program::client::args::SetLimits { min_size, other };}",
            "rust",
        ).request.comparison
        == "argument_fields"
    )


def test_audit_anchor_idl_workspace_and_cli(tmp_path, capsys):
    from mipdelta import cli
    from mipdelta.anchor_arguments import audit_anchor_idl_workspace

    client_files = {
        "sdk/client.ts": (
            "export function ok() { return program.methods.setLimits(minSize, maxSize).rpc(); }\n"
            "export function bad() { return program.methods.setLimits(maxSize, minSize).rpc(); }\n"
        ),
        "cli/src/main.rs": (
            "fn run() { let _ = client.request().args(program::instruction::SetLimits { max_size: min_size, min_size: max_size }); }\n"
        ),
    }
    res = audit_anchor_idl_workspace(IDL, client_files)
    assert res["instructions_checked"] == 1
    assert res["sites_checked"] == 3
    assert res["matches"] == 1
    assert res["drift"] == 2
    assert len(res["findings"]) == 2
    assert all(f.detector == "anchor_idl_argument_drift" and f.confidence == "high" for f in res["findings"])

    idl_path = tmp_path / "idl.json"
    idl_path.write_text(json.dumps(IDL), encoding="utf-8")
    for rel, src in client_files.items():
        fp = tmp_path / rel
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text(src, encoding="utf-8")
    capsys.readouterr()
    rc = cli.main_cli(["--check-anchor-idl", str(idl_path), "--root", str(tmp_path), "--fail-on-findings", "--json"])
    assert rc == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["mode"] == "check-anchor-idl"
    assert payload["drift"] == 2
    assert payload["matches"] == 1
