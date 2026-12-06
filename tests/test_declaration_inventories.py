"""Regression coverage for declarations and truthful language metadata."""
from semantic_lod.compiler import build_mip_container
from semantic_lod.declarations import braced_declarations


def test_braced_inventories_respect_source_scope_and_lexical_decoys():
    cairo = """// fn ignored() {}
trait T { fn nested(); }
#[note("fn ignored() {")]
pub fn real<T>() { } // fn ignored()
"""
    assert braced_declarations(cairo, "cairo") == ([{"name":"real","line":4}], None)
    move = """module 0x42::display {
/* outer /* fun ignored() */ still ignored */
public fun real() { let s = b"fun ghost()"; }
spec module { fun nested(): bool; }
}"""
    assert braced_declarations(move,"move") == ([{"name":"real","line":3}], None)
    assert braced_declarations("/* missing close","move")[1]
    names, diagnostic = braced_declarations("/* comment */ fn p() {}", "cairo")
    assert names == [] and "Block comments" in diagnostic


def test_file_scoped_move_inventory_skips_nested_scopes_and_decoys():
    source = """module print_math::press;
public struct Sheet has drop { w: u64 }
// fun comment() {}
public fun size(x: u64): Sheet { Sheet { w: x } }
spec module { fun nested(): bool; }
fun helper<T>() {}
"""
    assert braced_declarations(source, "move") == (
        [{"name": "size", "line": 4}, {"name": "helper", "line": 6}], None
    )
    assert braced_declarations("fun outside() {}", "move") == ([], None)


def test_build_reports_its_indexed_languages_and_invalidates_changed_file(tmp_path):
    sources = {"a.vy":"@external\ndef a():\n    pass\n", "b.cairo":"fn b() {}",
               "c.move":"module 0x42::demo { public fun c() {} }"}
    for name, text in sources.items():
        (tmp_path/name).write_text(text, encoding="utf-8")
    out = str(tmp_path/"result.json")
    first = build_mip_container(str(tmp_path), out)
    advertised = first["portability"]["supported_languages"]
    for data in first["l1_blueprints"].values():
        assert data["language"] in advertised and len(data["declarations"]) == 1
    assert len(first["l1_blueprints"]) == 3
    (tmp_path/"b.cairo").write_text("fn changed() {}",encoding="utf-8")
    next_build = build_mip_container(str(tmp_path), out, incremental=True)
    assert next_build["incremental_stats"]["reparsed_modules"] == ["mod://b.cairo"]
    assert next_build["l1_blueprints"]["mod://b.cairo"]["declarations"][0]["name"] == "changed"
