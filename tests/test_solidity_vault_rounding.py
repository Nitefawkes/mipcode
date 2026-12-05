"""Unit tests for EIP-4626 / vault cold explicit rounding polarity asymmetry."""
from __future__ import annotations

from mipdelta import audit_solidity_workspace


def test_clean_oz_style_erc4626_has_zero_findings():
    src = """
// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

enum Rounding { Floor, Ceil }

contract CleanVault {
    uint256 public totalAssetsValue;
    uint256 public totalSupplyValue;

    function _convertToShares(uint256 assets, Rounding rounding) internal view returns (uint256) {
        if (rounding == Rounding.Ceil) {
            return assets.mulDivUp(totalSupplyValue + 1, totalAssetsValue + 1);
        }
        return assets.mulDivDown(totalSupplyValue + 1, totalAssetsValue + 1);
    }

    function _convertToAssets(uint256 shares, Rounding rounding) internal view returns (uint256) {
        if (rounding == Rounding.Ceil) {
            return shares.mulDivUp(totalAssetsValue + 1, totalSupplyValue + 1);
        }
        return shares.mulDivDown(totalAssetsValue + 1, totalSupplyValue + 1);
    }

    function convertToShares(uint256 assets) public view returns (uint256) {
        return _convertToShares(assets, Rounding.Floor);
    }

    function convertToAssets(uint256 shares) public view returns (uint256) {
        return _convertToAssets(shares, Rounding.Floor);
    }

    function previewDeposit(uint256 assets) public view returns (uint256) {
        return _convertToShares(assets, Rounding.Floor);
    }

    function previewMint(uint256 shares) public view returns (uint256) {
        return _convertToAssets(shares, Rounding.Ceil);
    }

    function previewWithdraw(uint256 assets) public view returns (uint256) {
        return _convertToShares(assets, Rounding.Ceil);
    }

    function previewRedeem(uint256 shares) public view returns (uint256) {
        return _convertToAssets(shares, Rounding.Floor);
    }
}
"""
    assert audit_solidity_workspace({"contracts/CleanVault.sol": src}) == []


def test_buggy_preview_withdraw_floor_and_preview_deposit_ceil():
    withdraw_floor_src = """
// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

enum Rounding { Floor, Ceil }

contract BadWithdrawVault {
    uint256 public totalAssetsValue;
    uint256 public totalSupplyValue;

    function previewDeposit(uint256 assets) public view returns (uint256) {
        return assets.mulDivDown(totalSupplyValue, totalAssetsValue);
    }

    function previewMint(uint256 shares) public view returns (uint256) {
        return shares.mulDivUp(totalAssetsValue, totalSupplyValue);
    }

    function previewWithdraw(uint256 assets) public view returns (uint256) {
        return assets.mulDivDown(totalSupplyValue, totalAssetsValue);
    }

    function previewRedeem(uint256 shares) public view returns (uint256) {
        return shares.mulDivDown(totalAssetsValue, totalSupplyValue);
    }
}
"""
    f_withdraw = audit_solidity_workspace({"contracts/BadWithdrawVault.sol": withdraw_floor_src})
    assert [(f.detector, f.symbol) for f in f_withdraw] == [
        ("vault_rounding_asymmetry", "BadWithdrawVault.previewWithdraw")
    ]
    assert "DOWN instead of UP" in f_withdraw[0].evidence[0]
    assert "value" in f_withdraw[0].value_surfaces

    deposit_ceil_src = """
// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

contract BadDepositVault {
    uint256 public totalAssetsValue;
    uint256 public totalSupplyValue;

    function previewDeposit(uint256 assets) public view returns (uint256) {
        return assets.mulDiv(totalSupplyValue, totalAssetsValue, Math.Rounding.Ceil);
    }

    function previewWithdraw(uint256 assets) public view returns (uint256) {
        return assets.mulDiv(totalSupplyValue, totalAssetsValue, Math.Rounding.Ceil);
    }
}
"""
    f_deposit = audit_solidity_workspace({"contracts/BadDepositVault.sol": deposit_ceil_src})
    assert [(f.detector, f.symbol) for f in f_deposit] == [
        ("vault_rounding_asymmetry", "BadDepositVault.previewDeposit")
    ]
    assert "UP instead of DOWN" in f_deposit[0].evidence[0]


def test_plain_division_vault_without_explicit_rounding_is_ignored():
    src = """
// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

contract PlainDivVault {
    uint256 public totalAssetsValue;
    uint256 public totalSupplyValue;

    function previewDeposit(uint256 assets) public view returns (uint256) {
        return (assets * totalSupplyValue) / totalAssetsValue;
    }

    function previewWithdraw(uint256 assets) public view returns (uint256) {
        return (assets * totalSupplyValue) / totalAssetsValue;
    }
}
"""
    assert audit_solidity_workspace({"contracts/PlainDivVault.sol": src}) == []


def test_abstract_erc4626_base_clean_and_inverted_withdraw():
    clean_abstract = """
// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

enum Rounding { Floor, Ceil }

abstract contract BaseERC4626 {
    uint256 public totalAssetsValue;
    uint256 public totalSupplyValue;

    function _convertToShares(uint256 assets, Rounding rounding) internal view virtual returns (uint256) {
        return assets.mulDiv(totalSupplyValue + 1, totalAssetsValue + 1, rounding);
    }

    function previewDeposit(uint256 assets) public view virtual returns (uint256) {
        return _convertToShares(assets, Rounding.Floor);
    }

    function previewWithdraw(uint256 assets) public view virtual returns (uint256) {
        return _convertToShares(assets, Rounding.Ceil);
    }
}
"""
    assert audit_solidity_workspace({"contracts/BaseERC4626.sol": clean_abstract}) == []

    buggy_abstract = clean_abstract.replace(
        "return _convertToShares(assets, Rounding.Ceil);",
        "return assets.mulDivDown(totalSupplyValue + 1, totalAssetsValue + 1);",
    )
    findings = audit_solidity_workspace({"contracts/BaseERC4626.sol": buggy_abstract})
    assert [(f.detector, f.symbol) for f in findings] == [
        ("vault_rounding_asymmetry", "BaseERC4626.previewWithdraw")
    ]
    assert "DOWN instead of UP" in findings[0].evidence[0]
