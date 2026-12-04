"""Unit tests for Anchor remaining_accounts and typed-Account downgrade asymmetries."""
from __future__ import annotations

from mipdelta import audit_anchor_workspace


def test_remaining_accounts_validation_asymmetry_and_controls():
    src = """
use anchor_lang::prelude::*;

#[account]
pub struct VaultState {
    pub authority: Pubkey,
    pub paused: bool,
}

#[derive(Accounts)]
pub struct SwapA<'info> {
    pub authority: Signer<'info>,
    pub state: Account<'info, VaultState>,
}

#[derive(Accounts)]
pub struct SwapB<'info> {
    pub authority: Signer<'info>,
    pub state: Account<'info, VaultState>,
}

#[derive(Accounts)]
pub struct SwapC<'info> {
    pub authority: Signer<'info>,
    pub state: Account<'info, VaultState>,
}

#[derive(Accounts)]
pub struct SwapRaw<'info> {
    pub authority: Signer<'info>,
    pub state: Account<'info, VaultState>,
}

#[derive(Accounts)]
pub struct SwapHelperGuarded<'info> {
    pub authority: Signer<'info>,
    pub state: Account<'info, VaultState>,
}

#[derive(Accounts)]
pub struct SwapNestedHelperGuarded<'info> {
    pub authority: Signer<'info>,
    pub state: Account<'info, VaultState>,
}

#[derive(Accounts)]
pub struct SwapTypedParserGuarded<'info> {
    pub authority: Signer<'info>,
    pub state: Account<'info, VaultState>,
}

#[derive(Accounts)]
pub struct AdminMigrate<'info> {
    pub authority: Signer<'info>,
    pub state: Account<'info, VaultState>,
}

fn validate_extra_pools(accounts: &[AccountInfo]) -> Result<()> {
    for acc in accounts {
        require_keys_eq!(acc.owner, crate::ID);
    }
    Ok(())
}

fn process_extra_pools_multi(_state_key: Option<Pubkey>, accounts: &[AccountInfo]) -> Result<()> {
    for acc in accounts {
        AccountLoad::<VaultState>::load_data_mut(acc)?;
    }
    Ok(())
}

pub fn swap_a(ctx: Context<SwapA>) -> Result<()> {
    for acc in ctx.remaining_accounts {
        require!(acc.owner == ctx.program_id, ErrorCode::BadOwner);
    }
    Ok(())
}

pub fn swap_b(ctx: Context<SwapB>) -> Result<()> {
    for acc in ctx.remaining_accounts {
        Account::<VaultState>::try_from(acc)?;
    }
    Ok(())
}

pub fn swap_c(ctx: Context<SwapC>) -> Result<()> {
    for acc in ctx.remaining_accounts {
        require_keys_eq!(acc.owner, crate::ID);
    }
    Ok(())
}

pub fn swap_raw(ctx: Context<SwapRaw>) -> Result<()> {
    let _extra = &ctx.remaining_accounts[0];
    Ok(())
}

pub fn swap_helper_guarded(ctx: Context<SwapHelperGuarded>) -> Result<()> {
    validate_extra_pools(ctx.remaining_accounts)?;
    Ok(())
}

pub fn swap_nested_helper_guarded(ctx: Context<SwapNestedHelperGuarded>) -> Result<()> {
    process_extra_pools_multi(Some(ctx.accounts.state.key()), &ctx.remaining_accounts)?;
    Ok(())
}

pub fn swap_typed_parser_guarded(ctx: Context<SwapTypedParserGuarded>) -> Result<()> {
    let _parsed = RemainingAccountsParser::parse(&ctx.accounts.state, ctx.remaining_accounts)?;
    Ok(())
}

pub fn admin_migrate(ctx: Context<AdminMigrate>) -> Result<()> {
    let _extra = &ctx.remaining_accounts[0];
    Ok(())
}
"""
    findings = audit_anchor_workspace({"programs/demo/src/lib.rs": src})
    assert [(f.detector, f.symbol) for f in findings] == [
        ("anchor_unchecked_account_asymmetry", "SwapRaw")
    ]
    assert "remaining_accounts" in findings[0].evidence[0]


def test_typed_account_downgrade_to_unchecked_account_and_controls():
    src = """
use anchor_lang::prelude::*;

#[account]
pub struct PoolVault {
    pub authority: Pubkey,
    pub total: u64,
}

#[derive(Accounts)]
pub struct Deposit<'info> {
    pub authority: Signer<'info>,
    #[account(mut)]
    pub pool_vault: Account<'info, PoolVault>,
    pub treasury: Account<'info, PoolVault>,
}

#[derive(Accounts)]
pub struct Withdraw<'info> {
    pub authority: Signer<'info>,
    #[account(mut)]
    pub pool_vault: Account<'info, PoolVault>,
    pub treasury: Account<'info, PoolVault>,
}

#[derive(Accounts)]
pub struct Harvest<'info> {
    pub authority: Signer<'info>,
    #[account(mut)]
    pub pool_vault: Account<'info, PoolVault>,
    pub treasury: Account<'info, PoolVault>,
}

#[derive(Accounts)]
pub struct Rebalance<'info> {
    pub authority: Signer<'info>,
    #[account(mut)]
    pub pool_vault: Account<'info, PoolVault>,
    pub treasury: Account<'info, PoolVault>,
}

#[derive(Accounts)]
pub struct ClaimGuarded<'info> {
    pub authority: Signer<'info>,
    #[account(mut)]
    /// CHECK: verified in handler via try_from
    pub pool_vault: UncheckedAccount<'info>,
    pub treasury: Account<'info, PoolVault>,
}

#[derive(Accounts)]
pub struct ClaimRaw<'info> {
    pub authority: Signer<'info>,
    #[account(mut)]
    /// CHECK: unguarded downgrade
    pub pool_vault: AccountInfo<'info>,
    pub treasury: Account<'info, PoolVault>,
}

#[derive(Accounts)]
pub struct ClaimUserGeneric<'info> {
    pub authority: Signer<'info>,
    #[account(mut)]
    pub pool_vault: Account<'info, PoolVault>,
    pub user: UncheckedAccount<'info>,
    pub treasury: Account<'info, PoolVault>,
}

pub fn deposit(_ctx: Context<Deposit>) -> Result<()> { Ok(()) }
pub fn withdraw(_ctx: Context<Withdraw>) -> Result<()> { Ok(()) }
pub fn harvest(_ctx: Context<Harvest>) -> Result<()> { Ok(()) }
pub fn rebalance(_ctx: Context<Rebalance>) -> Result<()> { Ok(()) }
pub fn claim_guarded(ctx: Context<ClaimGuarded>) -> Result<()> {
    let _parsed = Account::<PoolVault>::try_from(&ctx.accounts.pool_vault)?;
    Ok(())
}
pub fn claim_raw(_ctx: Context<ClaimRaw>) -> Result<()> { Ok(()) }
pub fn claim_user_generic(_ctx: Context<ClaimUserGeneric>) -> Result<()> { Ok(()) }
"""
    findings = audit_anchor_workspace({"programs/demo/src/lib.rs": src})
    assert [(f.detector, f.symbol) for f in findings] == [
        ("anchor_unchecked_account_asymmetry", "ClaimRaw")
    ]
    assert "pool_vault" in findings[0].evidence[0]


def test_remaining_accounts_multifile_entrypoint_stub_collision():
    lib_rs = """
use anchor_lang::prelude::*;

#[program]
pub mod demo {
    use super::*;

    pub fn adjust_liquidity(ctx: Context<AdjustV1>) -> Result<()> {
        instructions::adjust_liquidity(ctx)
    }
}
"""
    adjust_rs = """
use anchor_lang::prelude::*;

#[account]
pub struct PoolState {
    pub authority: Pubkey,
}

#[derive(Accounts)]
pub struct AdjustV1<'info> {
    pub authority: Signer<'info>,
    pub pool: Account<'info, PoolState>,
}

#[derive(Accounts)]
pub struct AdjustV2<'info> {
    pub authority: Signer<'info>,
    pub pool: Account<'info, PoolState>,
}

#[derive(Accounts)]
pub struct AdjustInline<'info> {
    pub authority: Signer<'info>,
    pub pool: Account<'info, PoolState>,
}

#[derive(Accounts)]
pub struct AdjustRaw<'info> {
    pub authority: Signer<'info>,
    pub pool: Account<'info, PoolState>,
}

pub fn adjust_liquidity<'info>(
    pool: &Account<'info, PoolState>,
    remaining_accounts: &'info [AccountInfo<'info>],
) -> Result<()> {
    for acc in remaining_accounts {
        require_keys_eq!(acc.key(), pool.key());
    }
    Ok(())
}

pub fn adjust_v2<'info>(ctx: Context<'info, AdjustV2<'info>>) -> Result<()> {
    adjust_liquidity(&ctx.accounts.pool, &ctx.remaining_accounts)
}

pub fn adjust_inline<'info>(ctx: Context<'info, AdjustInline<'info>>) -> Result<()> {
    for acc in ctx.remaining_accounts {
        require!(acc.owner == ctx.program_id, ErrorCode::BadOwner);
    }
    Ok(())
}

pub fn adjust_raw<'info>(ctx: Context<'info, AdjustRaw<'info>>) -> Result<()> {
    let _extra = &ctx.remaining_accounts[0];
    Ok(())
}
"""
    # Wait: in AdjustV1, entrypoint stub calls instructions::adjust_liquidity(ctx)
    # without mentioning remaining_accounts, while adjust_v1/v2/inline/raw test the
    # cross-file colliding free_fn name `adjust_liquidity`.
    files = {
        "programs/demo/src/lib.rs": lib_rs
        + "\npub fn adjust_v1<'info>(ctx: Context<'info, AdjustV1<'info>>) -> Result<()> {\n"
        + "    for acc in ctx.remaining_accounts { require!(acc.owner == ctx.program_id, ErrorCode::BadOwner); }\n"
        + "    Ok(())\n}\n",
        "programs/demo/src/instructions/adjust.rs": adjust_rs,
    }
    findings = audit_anchor_workspace(files)
    assert [(f.detector, f.symbol) for f in findings] == [
        ("anchor_unchecked_account_asymmetry", "AdjustRaw")
    ]
