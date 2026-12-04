import json
import os
from pathlib import Path
import subprocess

import pytest

from mipdelta.anchor import audit_anchor_workspace
from mipdelta.cli import main_cli


def test_helper_constraint_requires_every_direct_construction_to_be_bound():
    structs = '''
#[derive(Accounts)]
struct DepositHelper<'info> {
    reserve: AccountLoader<'info, Reserve>,
    market: AccountLoader<'info, Market>,
}
#[derive(Accounts)]
struct WithdrawHelper<'info> {
    #[account(has_one = market)]
    reserve: AccountLoader<'info, Reserve>,
    market: AccountLoader<'info, Market>,
}
#[derive(Accounts)]
struct Entry<'info> {
    #[account(has_one = lending_market)]
    pool: AccountLoader<'info, Reserve>,
    lending_market: AccountLoader<'info, Market>,
}
'''
    handler = '''
fn process(cx: Context<Entry>) {
    check(&DepositHelper { reserve: cx.accounts.pool.clone(), market: cx.accounts.lending_market.clone() });
}
'''
    def alerts(source):
        rows = audit_anchor_workspace({'app/src/accounts.rs': structs, 'app/src/handler.rs': source})
        return [row for row in rows if row.symbol == 'DepositHelper' and 'has_one = market' in row.evidence[0]]

    assert alerts('')
    assert not alerts(handler)
    assert alerts(handler + 'fn other() { check(&DepositHelper { reserve, market }); }')
    assert alerts(handler.replace('cx.accounts.lending_market.clone()', 'other_market'))


def test_composite_parent_flag_propagation_soundness():
    common = '''
#[derive(Accounts)]
pub struct UpdateCommon<'info> {
    pub state: Account<'info, State>,
    pub pool: Account<'info, Pool>,
}
#[derive(Accounts)]
pub struct DirectAction<'info> {
    #[account(constraint = !state.paused)]
    pub state: Account<'info, State>,
    pub pool: Account<'info, Pool>,
}
#[derive(Accounts)]
pub struct DirectActionB<'info> {
    #[account(constraint = !state.paused)]
    pub state: Account<'info, State>,
    pub pool: Account<'info, Pool>,
}
'''
    guarded_parents = '''
#[derive(Accounts)]
pub struct ParentA<'info> { pub common: UpdateCommon<'info>, }
impl<'info> ParentA<'info> {
    pub fn process(&mut self) -> Result<()> { require!(!self.common.state.paused); Ok(()) }
}
#[derive(Accounts)]
pub struct ParentB<'info> { pub common: UpdateCommon<'info>, }
fn handle_b(ctx: Context<ParentB>) -> Result<()> { require!(!ctx.accounts.common.state.paused); Ok(()) }
'''
    unguarded_parent = guarded_parents.replace('require!(!ctx.accounts.common.state.paused); ', '')
    direct_ctx = guarded_parents + 'fn direct_call(ctx: Context<UpdateCommon>) -> Result<()> { Ok(()) }\n'

    def pause_alerts(extra):
        rows = audit_anchor_workspace({'app/src/lib.rs': common + extra})
        return [r for r in rows if r.symbol == 'UpdateCommon' and 'paused' in r.evidence[0]]

    assert not pause_alerts(guarded_parents)
    assert pause_alerts(unguarded_parent)
    assert pause_alerts(direct_ctx)


def test_propagated_helper_flags_do_not_inflate_sibling_quorum():
    src = '''
#[derive(Accounts)]
pub struct UpdateCommon<'info> {
    pub state: Account<'info, State>,
}
#[derive(Accounts)]
pub struct DirectActionA<'info> {
    #[account(constraint = !state.paused)]
    pub state: Account<'info, State>,
}
#[derive(Accounts)]
pub struct DirectActionB<'info> {
    #[account(constraint = !state.paused)]
    pub state: Account<'info, State>,
}
#[derive(Accounts)]
pub struct UnpausedSibling<'info> {
    pub state: Account<'info, State>,
}
#[derive(Accounts)]
pub struct Parent<'info> {
    pub common: UpdateCommon<'info>,
}
fn handle_parent(ctx: Context<Parent>) -> Result<()> {
    require!(!ctx.accounts.common.state.paused);
    Ok(())
}
'''
    rows = audit_anchor_workspace({'app/src/lib.rs': src})
    pause_rows = [r for r in rows if 'paused' in r.evidence[0]]
    assert pause_rows == []


def test_anchor_and_solidity_cli_report_and_exclude_parse_errors(tmp_path, capsys):
    rs_dir = tmp_path / 'rs'
    rs_dir.mkdir()
    (rs_dir / 'broken.rs').write_text('fn incomplete() {', encoding='utf-8')
    (rs_dir / 'valid.rs').write_text('fn valid() { let s = "}"; }', encoding='utf-8')
    assert main_cli(['--audit-anchor', '--root', str(rs_dir), '--json']) == 0
    rs_report = json.loads(capsys.readouterr().out)
    assert rs_report['files_scanned'] == 1
    assert rs_report['parse_error_count'] == 1
    assert rs_report['parse_errors'] == {'broken.rs': 'unclosed {'}
    assert rs_report['parse_check'] == 'masked_delimiter_balance'

    sol_dir = tmp_path / 'sol'
    sol_dir.mkdir()
    (sol_dir / 'Broken.sol').write_text('contract Broken { function f() {', encoding='utf-8')
    (sol_dir / 'Valid.sol').write_text('contract Valid { string constant S = "}"; }', encoding='utf-8')
    assert main_cli(['--audit-solidity', '--root', str(sol_dir), '--json']) == 0
    sol_report = json.loads(capsys.readouterr().out)
    assert sol_report['files_scanned'] == 1
    assert sol_report['parse_error_count'] == 1
    assert sol_report['parse_errors'] == {'Broken.sol': 'unclosed {'}
    assert sol_report['parse_check'] == 'masked_delimiter_balance'

    up_dir = tmp_path / 'up'
    fk_dir = tmp_path / 'fk'
    up_dir.mkdir()
    fk_dir.mkdir()
    (up_dir / 'Ok.sol').write_text('contract Ok {}', encoding='utf-8')
    (fk_dir / 'Ok.sol').write_text('contract Ok {}', encoding='utf-8')
    (fk_dir / 'Bad.sol').write_text('contract Bad { )', encoding='utf-8')
    assert main_cli(['--fork-diff', '--upstream', str(up_dir), '--root', str(fk_dir), '--json']) == 0
    fork_report = json.loads(capsys.readouterr().out)
    assert fork_report['parse_error_count'] == 1
    assert fork_report['parse_errors'] == {'fork/Bad.sol': 'unmatched ) at line 1'}
    assert fork_report['parse_check'] == 'masked_delimiter_balance'


def test_pinned_kamino_helper_regression(capsys):
    snapshot = os.environ.get('MIPCODE_KAMINO_SNAPSHOT')
    if not snapshot:
        pytest.skip('Set MIPCODE_KAMINO_SNAPSHOT to the retained Kamino checkout')
    root = Path(snapshot)
    assert subprocess.check_output(['git', '-C', str(root), 'rev-parse', 'HEAD'], text=True).strip() == (
        '686913ee421e0c5f3dc44c4c8344461ee0e4fb89'
    )
    assert not subprocess.check_output(['git', '-C', str(root), 'status', '--porcelain'])
    assert main_cli(['--audit-anchor', '--root', str(root), '--json']) == 0
    report = json.loads(capsys.readouterr().out)
    assert report['parse_error_count'] == 0
    helper = [row for row in report['findings'] if row['symbol'] == 'DepositReserveLiquidityAccounts']
    assert not any('has_one = lending_market' in row['evidence'][0] for row in helper)
    assert any('seeds' in row['evidence'][0] for row in helper)
