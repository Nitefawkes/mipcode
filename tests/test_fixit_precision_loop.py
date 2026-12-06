"""Two-sided golden regression corpus & tests for the Fix-It Precision Loop."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from mipdelta import audit_solidity_workspace, audit_workspace


@dataclass(frozen=True)
class GoldenCase:
    case_id: str
    kind: str  # "must_fire" | "must_not_fire"
    language: str  # "python" | "solidity"
    detector: str
    expected_symbol: str
    files: dict[str, str]
    incomplete_coverage: bool = False
    reason_substring: str = ""
    cluster: str = ""


GOLDEN_CASES: tuple[GoldenCase, ...] = (
    # ------------------------------------------------------------------
    # Must-Fire Positive Controls (100% recall required)
    # ------------------------------------------------------------------
    GoldenCase(
        case_id="tp_rave_audio_monitor_epochs",
        kind="must_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="RAVE.__init__",
        incomplete_coverage=False,
        cluster="verified_tp",
        files={
            "rave/model.py": """
import pytorch_lightning as pl

class RAVE(pl.LightningModule):
    def __init__(self, audio_monitor_epochs: int = 1, sr: int = 44100):
        super().__init__()
        self.audio_val_buffer = []
        self.audio_monitor_epochs = audio_monitor_epochs
        self.sr = sr

    def on_validation_epoch_end(self):
        return self.sr, self.audio_val_buffer
""",
            "rave/train.py": """
from rave.model import RAVE

def build():
    return RAVE(audio_monitor_epochs=10, sr=48000)
""",
        },
    ),
    GoldenCase(
        case_id="tp_bandersnatch_wrapper_drop",
        kind="must_fire",
        language="python",
        detector="delegating_wrapper_review",
        expected_symbol="RegexFilter.match_none",
        incomplete_coverage=False,
        cluster="verified_tp",
        files={
            "filter.py": """
class RegexFilter:
    def _apply(self, text: str, case_sensitive: bool = True) -> bool:
        return text.isupper() if case_sensitive else True

    def match_none(self, text: str, case_sensitive: bool = True) -> bool:
        return not self._apply(text)
"""
        },
    ),
    GoldenCase(
        case_id="tp_solidity_unguarded_sibling_burn",
        kind="must_fire",
        language="solidity",
        detector="sibling_guard_asymmetry",
        expected_symbol="AdapterVault.burnShares",
        cluster="positive_control",
        files={
            "src/AdapterVault.sol": """
pragma solidity ^0.8.28;
contract AdapterVault {
    address public parentVault;
    mapping(bytes32 => uint256) public supplyShares;

    function allocate(bytes32 id, uint256 amt) external {
        require(msg.sender == parentVault, "Unauthorized");
        supplyShares[id] += amt;
    }

    function deallocate(bytes32 id, uint256 amt) external {
        require(msg.sender == parentVault, "Unauthorized");
        supplyShares[id] -= amt;
    }

    function burnShares(bytes32 id) external {
        supplyShares[id] = 0;
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="tp_solidity_unguarded_whitelist",
        kind="must_fire",
        language="solidity",
        detector="sibling_guard_asymmetry",
        expected_symbol="WhitelistGate.setIsWhitelistedUnsafe",
        cluster="positive_control",
        files={
            "src/WhitelistGate.sol": """
pragma solidity ^0.8.28;
contract WhitelistGate {
    mapping(address => bool) public isWhitelister;
    mapping(address => bool) public isWhitelisted;

    function setIsWhitelisted(address account, bool allowed) external {
        require(isWhitelister[msg.sender], "NotWhitelister");
        isWhitelisted[account] = allowed;
    }

    function setIsWhitelistedBatch(address[] calldata accounts, bool allowed) external {
        require(isWhitelister[msg.sender], "NotWhitelister");
        for (uint256 i = 0; i < accounts.length; i++) {
            isWhitelisted[accounts[i]] = allowed;
        }
    }

    function setIsWhitelistedUnsafe(address account, bool allowed) external {
        isWhitelisted[account] = allowed;
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="tp_solidity_ecrecover_without_require",
        kind="must_fire",
        language="solidity",
        detector="sibling_guard_asymmetry",
        expected_symbol="BrokenSigGate.setIsWhitelistedWithSig",
        cluster="positive_control",
        files={
            "src/BrokenSigGate.sol": """
pragma solidity ^0.8.28;
contract BrokenSigGate {
    mapping(address => bool) public isWhitelister;
    mapping(address => bool) public isWhitelisted;

    function setIsWhitelisted(address account, bool allowed) external {
        require(isWhitelister[msg.sender], "NotWhitelister");
        isWhitelisted[account] = allowed;
    }

    function setIsWhitelistedBatch(address[] calldata accounts, bool allowed) external {
        require(isWhitelister[msg.sender], "NotWhitelister");
        for (uint256 i = 0; i < accounts.length; i++) {
            isWhitelisted[accounts[i]] = allowed;
        }
    }

    function setIsWhitelistedWithSig(
        bytes32 digest,
        uint8 v,
        bytes32 r,
        bytes32 s,
        address account,
        bool allowed
    ) external {
        address recovered = ecrecover(digest, v, r, s);
        isWhitelisted[account] = allowed;
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="tp_solidity_script_unused_param",
        kind="must_fire",
        language="solidity",
        detector="parameter_sink_review",
        expected_symbol="CreateSponsoredDeposit.runFull",
        cluster="verified_tp",
        files={
            "script/mintburn/cctp/createSponsoredDeposit.s.sol": """
pragma solidity ^0.8.20;
contract CreateSponsoredDeposit {
    function _relay(uint256 amount) internal pure returns (uint256) {
        return amount;
    }
    function runFull(uint256 amount, uint256 deadlineOffset) external pure returns (uint256) {
        return _relay(amount);
    }
}
"""
        },
    ),
    # ------------------------------------------------------------------
    # Must-Not-Fire FP Regression Controls
    # ------------------------------------------------------------------
    GoldenCase(
        case_id="fp_vault_v2_timelocked_burn_shares",
        kind="must_not_fire",
        language="solidity",
        detector="sibling_guard_asymmetry",
        expected_symbol="MorphoMarketV1AdapterV2.burnShares",
        reason_substring="msg.sender auth",
        cluster="sibling_guard_asymmetry:alt_auth_barrier",
        files={
            "src/adapters/MorphoMarketV1AdapterV2.sol": """
pragma solidity ^0.8.28;
interface IVaultV2 { function curator() external view returns (address); }
contract MorphoMarketV1AdapterV2 {
    address public parentVault;
    mapping(bytes data => uint256) public executableAt;
    mapping(bytes32 => uint256) public supplyShares;

    function submit(bytes calldata data) external {
        require(msg.sender == IVaultV2(parentVault).curator(), "Unauthorized");
        executableAt[data] = block.timestamp + 1 days;
    }

    function timelocked() internal {
        require(executableAt[msg.data] != 0, "NotTimelocked");
        require(block.timestamp >= executableAt[msg.data], "TimelockNotExpired");
        executableAt[msg.data] = 0;
    }

    function burnShares(bytes32 marketId) external {
        timelocked();
        supplyShares[marketId] = 0;
    }

    function allocate(bytes32 marketId, uint256 amt) external {
        require(msg.sender == parentVault, "Unauthorized");
        supplyShares[marketId] += amt;
    }

    function deallocate(bytes32 marketId, uint256 amt) external {
        require(msg.sender == parentVault, "Unauthorized");
        supplyShares[marketId] -= amt;
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="fp_vault_v2_timelocked_force_remove",
        kind="must_not_fire",
        language="solidity",
        detector="sibling_guard_asymmetry",
        expected_symbol="MidnightAdapter.forceRemove",
        reason_substring="msg.sender auth",
        cluster="sibling_guard_asymmetry:alt_auth_barrier",
        files={
            "src/adapters/midnight/MidnightAdapter.sol": """
pragma solidity ^0.8.28;
contract MidnightAdapter {
    address public curator;
    mapping(bytes data => uint256) public executableAt;
    mapping(bytes32 => uint256) public netCredit;

    function timelocked() internal {
        require(executableAt[msg.data] != 0, "NotTimelocked");
        require(block.timestamp >= executableAt[msg.data], "TimelockNotExpired");
        executableAt[msg.data] = 0;
    }

    function submit(bytes calldata data) external {
        require(msg.sender == curator, "Unauthorized");
        executableAt[data] = block.timestamp + 1 days;
    }

    function forceRemove(bytes32 marketId) external {
        timelocked();
        netCredit[marketId] = 0;
    }

    function deallocate(bytes32 marketId, uint256 amt) external {
        require(msg.sender == curator, "Unauthorized");
        netCredit[marketId] -= amt;
    }

    function onBuy(bytes32 marketId, uint256 amt) external {
        require(msg.sender == curator, "Unauthorized");
        netCredit[marketId] += amt;
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="fp_vault_v2_eip712_with_sig",
        kind="must_not_fire",
        language="solidity",
        detector="sibling_guard_asymmetry",
        expected_symbol="WhitelistReceiveSharesGate.setIsWhitelistedWithSig",
        reason_substring="msg.sender auth",
        cluster="sibling_guard_asymmetry:alt_auth_barrier",
        files={
            "src/periphery/gates/WhitelistReceiveSharesGate.sol": """
pragma solidity ^0.8.28;
contract WhitelistReceiveSharesGate {
    mapping(address => bool) public isWhitelister;
    mapping(address => bool) public isWhitelisted;
    mapping(address => mapping(address => uint256)) public nonces;

    function setIsWhitelisted(address account, bool newIsWhitelisted) external {
        require(isWhitelister[msg.sender], "NotWhitelister");
        isWhitelisted[account] = newIsWhitelisted;
    }

    function setIsWhitelistedBatch(address[] calldata accounts, bool newIsWhitelisted) external {
        require(isWhitelister[msg.sender], "NotWhitelister");
        for (uint256 i = 0; i < accounts.length; i++) {
            isWhitelisted[accounts[i]] = newIsWhitelisted;
        }
    }

    function setIsWhitelistedWithSig(
        address whitelister,
        address account,
        bool newIsWhitelisted,
        uint256 deadline,
        uint8 v,
        bytes32 r,
        bytes32 s
    ) external {
        require(deadline >= block.timestamp, "Expired");
        bytes32 digest = keccak256(abi.encode(whitelister, account, newIsWhitelisted, nonces[whitelister][account]++, deadline));
        address recovered = ecrecover(digest, v, r, s);
        require(recovered != address(0) && recovered == whitelister && isWhitelister[recovered], "InvalidSigner");
        isWhitelisted[account] = newIsWhitelisted;
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="fp_worldengine_truncated_dead_store",
        kind="must_not_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="NuScenesE2EDataset.__init__",
        incomplete_coverage=True,
        cluster="parameter_sink_review:snapshot_truncation",
        files={
            "datasets/nuscenes_e2e_dataset.py": """
class NuScenesE2EDataset:
    def __init__(self, use_num_split: int = 0, use_nonlinear_optimizer: bool = False):
        self.use_num_split = use_num_split
        self.use_nonlinear_optimizer = use_nonlinear_optimizer

    def plan(self):
        return self.use_nonlinear_optimizer
"""
        },
    ),
    GoldenCase(
        case_id="fp_auryn_truncated_dead_store",
        kind="must_not_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="_Resolver.__init__",
        incomplete_coverage=True,
        cluster="parameter_sink_review:snapshot_truncation",
        files={
            "auryn/ingestors/go/resolution.py": """
class _Resolver:
    def __init__(self, type_by_name=None, type_by_import_path=None):
        self.type_by_name = type_by_name
        self.type_by_import_path = type_by_import_path

    def resolve_type_ref(self, ref):
        return self.type_by_import_path.get(ref)
"""
        },
    ),
)


def evaluate_case(case: GoldenCase) -> dict[str, Any]:
    if case.language == "solidity":
        all_findings = audit_solidity_workspace(case.files)
    else:
        all_findings = audit_workspace(
            case.files, incomplete_coverage=case.incomplete_coverage
        )

    matched = [
        f
        for f in all_findings
        if f.detector == case.detector
        and f.symbol == case.expected_symbol
        and (
            not case.reason_substring
            or any(case.reason_substring in ev for ev in f.evidence)
        )
    ]
    fired = len(matched) > 0
    passed = fired if case.kind == "must_fire" else not fired
    return {
        "case_id": case.case_id,
        "kind": case.kind,
        "language": case.language,
        "detector": case.detector,
        "expected_symbol": case.expected_symbol,
        "cluster": case.cluster,
        "fired": fired,
        "passed": passed,
        "match_count": len(matched),
    }


def evaluate_golden_corpus() -> dict[str, Any]:
    results = [evaluate_case(case) for case in GOLDEN_CASES]
    must_fire = [r for r in results if r["kind"] == "must_fire"]
    must_not_fire = [r for r in results if r["kind"] == "must_not_fire"]
    tp_fired = sum(1 for r in must_fire if r["fired"])
    fp_fired = sum(1 for r in must_not_fire if r["fired"])
    return {
        "must_fire_total": len(must_fire),
        "must_fire_passed": tp_fired,
        "recall_pct": round((tp_fired / len(must_fire)) * 100.0, 2) if must_fire else 100.0,
        "must_not_fire_total": len(must_not_fire),
        "must_not_fire_suppressed": len(must_not_fire) - fp_fired,
        "must_not_fire_fp_fired": fp_fired,
        "all_passed": all(r["passed"] for r in results),
        "cases": results,
    }


def test_must_fire_positive_controls_preserve_100pct_recall():
    for case in GOLDEN_CASES:
        if case.kind == "must_fire":
            res = evaluate_case(case)
            assert res["passed"], f"Positive control failed to fire: {res}"


def test_must_not_fire_fp_regressions_are_suppressed():
    for case in GOLDEN_CASES:
        if case.kind == "must_not_fire":
            res = evaluate_case(case)
            assert res["passed"], f"False-positive regression still fired: {res}"
