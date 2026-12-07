"""Unit and CLI integration tests for optional tree-sitter Rust AST trait delegation checks."""
from __future__ import annotations

import builtins
import json
import sys

import pytest

from mipdelta import cli
from mipdelta.rust_audit import RustAstUnavailableError, audit_rust_workspace, audit_rust_workspace_with_diagnostics


def _require_tree_sitter_rust() -> None:
    pytest.importorskip("tree_sitter")
    pytest.importorskip("tree_sitter_rust")


def test_openhuman_7719_tool_delegation_omission_and_fixed_control():
    _require_tree_sitter_rust()
    trait_src = """
pub trait Tool {
    fn name(&self) -> &str;
    fn policy(&self) -> ToolPolicy { ToolPolicy::default() }
    fn family(&self) -> ToolFamily { ToolFamily::Generic }
    fn timeout_policy(&self) -> TimeoutPolicy { TimeoutPolicy::Default }
    fn prepare_authorization(&self, ctx: &Context) -> AuthDecision { AuthDecision::Allow }
    fn execute_with_context(&self, ctx: &Context) -> Result<Output, Error>;
}
"""
    buggy_adapter = """
pub struct CanonicalSharedToolAdapter<T> {
    inner: T,
}

impl<T: Tool> Tool for CanonicalSharedToolAdapter<T> {
    fn name(&self) -> &str {
        self.inner.name()
    }
    fn policy(&self) -> ToolPolicy {
        self.inner.policy()
    }
    fn family(&self) -> ToolFamily {
        self.inner.family()
    }
    fn prepare_authorization(&self, ctx: &Context) -> AuthDecision {
        self.inner.prepare_authorization(ctx)
    }
    fn execute_with_context(&self, ctx: &Context) -> Result<Output, Error> {
        self.inner.execute_with_context(ctx)
    }
}
"""
    findings = audit_rust_workspace({"src/tool.rs": trait_src, "src/adapter.rs": buggy_adapter})
    assert len(findings) == 1
    f = findings[0]
    assert f.detector == "rust_trait_delegation_omission"
    assert f.symbol == "CanonicalSharedToolAdapter (Tool)"
    assert f.path == "src/adapter.rs"
    assert f.resolution_source == "tree_sitter_ast"
    assert "timeout_policy" in f.evidence[0]

    fixed_adapter = buggy_adapter.replace(
        "    fn execute_with_context",
        "    fn timeout_policy(&self) -> TimeoutPolicy {\n"
        "        self.inner.timeout_policy()\n"
        "    }\n"
        "    fn execute_with_context",
    )
    assert audit_rust_workspace({"src/tool.rs": trait_src, "src/adapter.rs": fixed_adapter}) == []


def test_non_delegating_impl_does_not_alert():
    _require_tree_sitter_rust()
    src = """
pub trait Handler {
    fn handle(&self) -> i32;
    fn max_retries(&self) -> usize { 3 }
    fn timeout_ms(&self) -> u64 { 1000 }
}

pub struct DirectHandler {
    retries: usize,
}

impl Handler for DirectHandler {
    fn handle(&self) -> i32 {
        42
    }
    fn max_retries(&self) -> usize {
        self.retries
    }
}
"""
    assert audit_rust_workspace({"src/handler.rs": src}) == []


def test_missing_tree_sitter_rust_fails_gracefully_with_exit_2(monkeypatch, tmp_path, capsys):
    target = tmp_path / "lib.rs"
    target.write_text("pub trait X { fn a(&self); fn b(&self) {} }\n", encoding="utf-8")

    real_import = builtins.__import__

    def _blocked_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "tree_sitter_rust" or name.startswith("tree_sitter_rust."):
            raise ImportError("No module named 'tree_sitter_rust'")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.delitem(sys.modules, "tree_sitter_rust", raising=False)
    monkeypatch.setattr(builtins, "__import__", _blocked_import)

    try:
        audit_rust_workspace({"lib.rs": target.read_text(encoding="utf-8")})
        raise AssertionError("Expected RustAstUnavailableError")
    except RustAstUnavailableError as exc:
        assert "tree-sitter-rust" in str(exc)

    exit_code = cli.main_cli(["--audit-rust", "--root", str(tmp_path), "--format", "json"])
    assert exit_code == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["mode"] == "audit-rust"
    assert "tree-sitter-rust" in payload["error"]


def test_skips_self_derived_defaults_while_flagging_policy_defaults():
    _require_tree_sitter_rust()
    src = """
pub trait ClientTrait {
    fn status(&self) -> bool;
    fn set_chain_id(&mut self, chain_id: Option<u64>);
    fn policy(&self) -> Policy { Policy::Standard }
    fn timeout_policy(&self) -> TimeoutPolicy { TimeoutPolicy::Default }
    fn ready(&self) -> bool {
        self.status()
    }
    fn with_chain_id(mut self, chain_id: Option<u64>) -> Self where Self: Sized {
        self.set_chain_id(chain_id);
        self
    }
    fn join_with<T>(self, other: T) -> Joined<Self, T> where Self: Sized {
        Joined::new(self, other)
    }
    fn decode(bytes: &[u8]) -> Result<Self, Err> where Self: Sized;
    fn decode_exact(bytes: &[u8]) -> Result<Self, Err> where Self: Sized {
        Self::decode(bytes)
    }
    fn builder() -> Factory where Self: Sized {
        Factory::default()
    }
}

pub struct WrappedClient<C> {
    inner: C,
}

impl<C: ClientTrait> ClientTrait for WrappedClient<C> {
    fn status(&self) -> bool {
        self.inner.status()
    }
    fn set_chain_id(&mut self, chain_id: Option<u64>) {
        self.inner.set_chain_id(chain_id)
    }
    fn policy(&self) -> Policy {
        self.inner.policy()
    }
    fn decode(bytes: &[u8]) -> Result<Self, Err> {
        Ok(WrappedClient { inner: C::decode(bytes)? })
    }
}
"""
    findings = audit_rust_workspace({"src/client.rs": src})
    assert len(findings) == 1
    assert findings[0].symbol == "WrappedClient (ClientTrait)"
    assert "omits default method(s): timeout_policy" in findings[0].evidence[0]

    clean_policy_src = src.replace(
        "    fn decode(bytes: &[u8]) -> Result<Self, Err> {",
        "    fn timeout_policy(&self) -> TimeoutPolicy {\n"
        "        self.inner.timeout_policy()\n"
        "    }\n"
        "    fn decode(bytes: &[u8]) -> Result<Self, Err> {",
    )
    assert audit_rust_workspace({"src/client.rs": clean_policy_src}) == []


def test_impl_builder_and_used_input():
    _require_tree_sitter_rust()
    src = "impl Desk { async fn layout(&self, cfg: PageSettings){ Print::new().margin(3).build(); } }"
    assert [f.detector for f in audit_rust_workspace({"paper.rs": src})] == ["rust_unused_builder_option"]
    assert not audit_rust_workspace({"paper.rs": src.replace("margin(3)", "margin(cfg.margin)")})


def test_enum_sibling_needs_same_collection_and_forwarded_value():
    _require_tree_sitter_rust()
    src = """impl Printer {
    fn a(&self,o:Cfg){for (k,v) in o.tags.iter(){ b=match k{
    Tag::Hue=>b.hue(v),Tag::Mix=>b.mix(v),_=>b};}}
    fn b(&self,o:Cfg){for (k,v) in o.tags.iter(){match k{
    Tag::Hue=>p.hue(v),Tag::Mix=>p.mix(v),Tag::Width=>p.width(v),_=>{}};}}}"""
    hits = audit_rust_workspace({"printer.rs": src})
    assert len(hits) == 1 and hits[0].detector == "rust_option_match_omission" and "Tag::Width" in hits[0].evidence[0]
    assert not audit_rust_workspace({"printer.rs": src.replace("p.width(v)", "p.width(1)")})
    assert not audit_rust_workspace({"printer.rs": src.replace("p.mix(v)", "p.mix(1)")})


def test_branching_default_requires_trait_and_delegated_accessor():
    _require_tree_sitter_rust()
    trait = """trait Canvas {fn scale(&self)->u8;fn name(&self)->String;
    fn width(&self,_page:Page)->u8 {if self.scale()>1 {80} else {40}}}"""
    impl = """impl Canvas for Wrapped {fn scale(&self)->u8{self.inner.scale()}
    fn name(&self)->String{self.inner.name()} }"""
    assert not audit_rust_workspace({"adapter.rs": impl})
    hits = audit_rust_workspace({"adapter.rs": impl, "contract.rs": trait})
    assert len(hits) == 1 and hits[0].detector == "rust_default_input_delegation" and "Missing width" in hits[0].evidence[0]
    assert not audit_rust_workspace(
        {"adapter.rs": impl[:-1] + "fn width(&self,p:Page)->u8{self.inner.width(p)}}", "contract.rs": trait}
    )


def test_rust_syntax_error_reports_byte_offset_line():
    _require_tree_sitter_rust()
    src = "fn ok() {}\nfn broken( {\n"
    findings, errors = audit_rust_workspace_with_diagnostics({"bad.rs": src})
    assert findings == []
    assert "bad.rs" in errors and "line 2" in errors["bad.rs"]
