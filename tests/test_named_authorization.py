"""Named obligations are independently scored from the standing sibling warnings."""
import hashlib
import json
from pathlib import Path

import pytest

from mipdelta.anchor import check_anchor_authorization
from mipdelta.auth_evidence import line_of
from mipdelta.cli import main_cli
from mipdelta.solc_authorization import check_compiled_authorization
from mipdelta.solidity import check_solidity_authorization

HERE = Path(__file__).resolve().parent / "fixtures" / "signer_roles"
CASES = []
for group in ("owned", "extension"):
    pins = json.loads((HERE / f"{group}-sha256.json").read_bytes())
    for case in json.loads((HERE / f"{group}.json").read_bytes()):
        CASES.append((case, pins[case["language"] + "/" + case["id"]]))


def _skip_if_missing_grammar(language: str) -> None:
    if language == "anchor":
        pytest.importorskip("tree_sitter_rust")
    else:
        pytest.importorskip("tree_sitter_solidity")


@pytest.mark.parametrize(("case", "digest"), CASES, ids=[c["language"] + "-" + c["id"] for c, _ in CASES])
def test_frozen_evidence(case, digest):
    _skip_if_missing_grammar(case["language"])
    assert hashlib.sha256(case["source"].encode()).hexdigest() == digest
    check = check_anchor_authorization if case["language"] == "anchor" else check_solidity_authorization
    row = check(source=case["source"], **case["request"]).as_dict()
    assert row["classification"] == case["expected"]
    assert row["can_suppress"] == (case["expected"] == "authorized")
    if row["can_suppress"]:
        assert row["signer_evidence"] and row["relation_evidence"]
    if case["hops"] is not None:
        assert len(row["call_sites"]) == case["hops"]
    if row["classification"] == "unresolved_helper_path":
        assert row["reason"]
    for site in row["call_sites"] + row["relation_evidence"] + row["signer_evidence"]:
        assert 1 <= site["line"] <= len(case["source"].splitlines())


@pytest.mark.parametrize("case", [c for c, _ in CASES], ids=[c["language"] + "-" + c["id"] for c, _ in CASES])
def test_audit_cli_retains_unproven_obligation(tmp_path, capsys, case):
    _skip_if_missing_grammar(case["language"])
    language = case["language"]
    req = case["request"]
    path = tmp_path / req["path"]
    path.parent.mkdir()
    path.write_text(case["source"], encoding="utf-8")
    manifest = tmp_path / "named.json"
    manifest.write_text(json.dumps([req]))
    args = ["--root", str(tmp_path), "--audit-" + language, "--json"]
    assert main_cli(args) == 0
    native = json.loads(capsys.readouterr().out)
    assert "authorization_checks" not in native
    incomplete = case["expected"] != "authorized"
    assert main_cli(args + ["--auth-obligations", str(manifest), "--fail-on-findings"]) == int(
        incomplete or bool(native["findings"])
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["authorization_checks"][0]["classification"] == case["expected"]
    assert len(payload["findings"]) == len(native["findings"]) + int(incomplete)
    assert any(f["detector"] == "authorization_evidence_incomplete" for f in payload["findings"]) == incomplete


def test_helper_report_separates_caller_and_comparison():
    pytest.importorskip("tree_sitter_solidity")
    case = next(c for c, _ in CASES if c["language"] == "solidity" and c["id"] == "two-hop")
    proof = check_solidity_authorization(source=case["source"], **case["request"])
    assert [s["symbol"] for s in proof.signer_evidence] == ["paint", "check"]
    assert [s["symbol"] for s in proof.relation_evidence] == ["check"]
    assert [s["symbol"] for s in proof.call_sites] == ["paint", "top"]


@pytest.mark.parametrize(
    ("language", "old", "new"),
    [
        ("anchor", "pub owner: Signer", '#[cfg(feature = "role")] pub owner: Signer'),
        ("solidity", "function paint(uint256 n)", "function paint(address owner, uint256 n)"),
        ("solidity", "require(msg.sender == owner);", "/* require(msg.sender == owner); */"),
    ],
)
def test_missing_or_ambiguous_proof_never_closes(language, old, new):
    _skip_if_missing_grammar(language)
    case = next(c for c, _ in CASES if c["language"] == language and c["id"] in ("direct", "has-one"))
    check = check_anchor_authorization if language == "anchor" else check_solidity_authorization
    assert not check(source=case["source"].replace(old, new), **case["request"]).as_dict()["can_suppress"]


def test_line_of_uses_byte_offset_safely():
    class FakeNode:
        def __init__(self, start_byte: int):
            self.start_byte = start_byte

    src = "line1\nline2\n  line3\n"
    assert line_of(src, FakeNode(0)) == 1
    assert line_of(src, FakeNode(6)) == 2
    assert line_of(src.encode("utf-8"), FakeNode(14)) == 3


def test_compiled_solc_authorization_abstains_on_digest_mismatch():
    build = {"sources": {"A.sol": {"id": 0, "ast": {"nodes": []}}}, "input_sha256_by_path": {"A.sol": "0" * 64}}
    proof = check_compiled_authorization(build, {"A.sol": "contract A {}"}, path="A.sol", contract="A", symbol="go", role="owner")
    assert proof.classification == "unresolved_helper_path"
    assert "mismatched compiler input digest" in proof.reason


def test_anchor_policy_impl_lifetime_receiver_and_direct_delegate_validator():
    pytest.importorskip("tree_sitter_rust")
    from mipdelta.anchor_policy import check_anchor_policy

    entry_src = """
use anchor_lang::prelude::*;
use anchor_spl::token::{Mint, Token, TokenAccount};
use crate::checks::check_token_source_account;

#[derive(Accounts)]
pub struct LiquidUnstake<'info> {
    #[account(mut)]
    pub get_msol_from: Box<Account<'info, TokenAccount>>,
    pub get_msol_from_authority: Signer<'info>,
    pub token_program: Program<'info, Token>,
}

impl<'info> LiquidUnstake<'info> {
    pub fn process(&mut self, msol_amount: u64) -> Result<()> {
        require!(msol_amount > 0, CustomError::ZeroAmount);
        let before_bal = self.get_msol_from.amount;
        check_token_source_account(
            &self.get_msol_from,
            self.get_msol_from_authority.key,
            msol_amount,
        )
        .map_err(|e| e.with_account_name("get_msol_from"))?;
        let _ = before_bal;
        Ok(())
    }
}
"""
    helper_src = """
use anchor_lang::prelude::*;
use anchor_spl::token::TokenAccount;

pub fn check_token_source_account<'info>(
    source_account: &Account<'info, TokenAccount>,
    authority: &Pubkey,
    token_amount: u64,
) -> Result<()> {
    if source_account.delegate.contains(authority) {
        require_lte!(token_amount, source_account.delegated_amount, CustomError::NotEnoughFunds);
    } else if *authority == source_account.owner {
        require_lte!(token_amount, source_account.amount, CustomError::NotEnoughFunds);
    } else {
        return err!(CustomError::WrongTokenOwnerOrDelegate);
    }
    Ok(())
}
"""
    req = dict(
        path="src/instructions/liquid_unstake.rs",
        entry="LiquidUnstake.process",
        context="LiquidUnstake",
        role="get_msol_from_authority",
        storage="get_msol_from",
        policy="token_owner_or_delegate",
        helper_path="src/checks.rs",
    )
    proof = check_anchor_policy({req["path"]: entry_src, req["helper_path"]: helper_src}, **req)
    assert proof.classification == "alternate_barrier"
    assert not proof.as_dict()["can_suppress"]

    # Withheld context must abstain cleanly.
    withheld = check_anchor_policy({}, **req)
    assert withheld.classification == "unresolved_helper_path"

    # Negative mutant 1: Signer<'info> downgraded to AccountInfo<'info> must abstain.
    no_signer = entry_src.replace("Signer<'info>", "AccountInfo<'info>")
    assert check_anchor_policy({req["path"]: no_signer, req["helper_path"]: helper_src}, **req).classification == "unresolved_helper_path"

    # Negative mutant 2: state mutation before authority check must abstain.
    write_before = entry_src.replace(
        "let before_bal = self.get_msol_from.amount;",
        "self.get_msol_from.amount = 0;\n        let before_bal = 0;",
    )
    assert check_anchor_policy({req["path"]: write_before, req["helper_path"]: helper_src}, **req).classification == "unresolved_helper_path"

    # Negative mutant 3: missing else-reject in helper must abstain.
    no_reject = helper_src.replace("return err!(CustomError::WrongTokenOwnerOrDelegate);", "let _ = 0;")
    assert check_anchor_policy({req["path"]: entry_src, req["helper_path"]: no_reject}, **req).classification == "unresolved_helper_path"

