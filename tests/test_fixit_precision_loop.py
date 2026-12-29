"""Two-sided golden regression corpus & tests for the Fix-It Precision Loop."""
from __future__ import annotations

from dataclasses import dataclass
import inspect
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
    config_files: dict[str, str] | None = None
    template_files: dict[str, str] | None = None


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
        config_files={
            "rave/configs/v2_nopqmf.gin": """
rave.RAVE:
    output_mode = "raw"
    audio_monitor_epochs = 10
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
    GoldenCase(
        case_id="tp_pyoidc_provider_capabilities",
        kind="must_fire",
        language="python",
        detector="delegating_wrapper_review",
        expected_symbol="Provider.__init__",
        reason_substring="capabilities",
        cluster="verified_tp",
        files={
            "oic/provider.py": """
class AProvider:
    def __init__(self, name: str, capabilities=None, jwks_uri: str = ""):
        self.name = name
        self.capabilities = capabilities
        self.jwks_uri = jwks_uri

class Provider(AProvider):
    def __init__(self, name: str, capabilities=None, jwks_uri: str = ""):
        AProvider.__init__(self, name=name)
"""
        },
    ),
    GoldenCase(
        case_id="tp_pyoidc_provider_jwks_uri",
        kind="must_fire",
        language="python",
        detector="delegating_wrapper_review",
        expected_symbol="Provider.__init__",
        reason_substring="jwks_uri",
        cluster="verified_tp",
        files={
            "oic/provider.py": """
class AProvider:
    def __init__(self, name: str, capabilities=None, jwks_uri: str = ""):
        self.name = name
        self.capabilities = capabilities
        self.jwks_uri = jwks_uri

class Provider(AProvider):
    def __init__(self, name: str, capabilities=None, jwks_uri: str = ""):
        AProvider.__init__(self, name=name)
"""
        },
    ),
    GoldenCase(
        case_id="tp_yolov3_benchmarks_test",
        kind="must_fire",
        language="python",
        detector="delegating_wrapper_review",
        expected_symbol="test",
        reason_substring="batch_size",
        cluster="verified_tp",
        files={
            "export.py": """
def run(weights="yolov3.pt", imgsz=640, batch_size=1):
    return (weights, imgsz, batch_size)
""",
            "benchmarks.py": """
import export

def test(weights="yolov3.pt", imgsz=640, batch_size=1):
    return export.run(weights=weights, imgsz=imgsz)
""",
        },
    ),
    GoldenCase(
        case_id="tp_offlinerlkit_sequence_dataset",
        kind="must_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="SequenceDataset.__init__",
        reason_substring="max_ep_len",
        cluster="verified_tp",
        files={
            "offlinerlkit/load_dataset.py": """
class SequenceDataset:
    def __init__(self, max_ep_len: int = 1000, max_seq_len: int = 20):
        self.max_ep_len = max_ep_len
        self.max_seq_len = max_seq_len

    def sample(self, step: int):
        return step % self.max_seq_len
"""
        },
    ),
    GoldenCase(
        case_id="tp_tinytuya_wizard_discover",
        kind="must_fire",
        language="python",
        detector="delegating_wrapper_review",
        expected_symbol="wizard",
        reason_substring="discover",
        cluster="verified_tp",
        files={
            "tinytuya/scanner.py": """
def deviceScan(verbose=False, maxretry=None, discover=True):
    return (verbose, maxretry, discover)
""",
            "tinytuya/wizard.py": """
from tinytuya.scanner import deviceScan

def wizard(verbose=False, maxretry=None, discover=True):
    return deviceScan(verbose=verbose, maxretry=maxretry)
""",
        },
    ),
    GoldenCase(
        case_id="tp_ai_rag_diff_app",
        kind="must_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="DiffApp.__init__",
        reason_substring="changed",
        cluster="verified_tp",
        files={
            "evaltools/diff_app.py": """
def diff_directories(dirs, changed=None):
    return [dirs]

class DiffApp:
    def __init__(self, dirs, changed=None):
        self.dirs = dirs
        self.changed = changed

    def mount(self):
        return diff_directories(self.dirs)
"""
        },
    ),
    GoldenCase(
        case_id="tp_wrapper_multi_callsite_dedupes_to_one",
        kind="must_fire",
        language="python",
        detector="delegating_wrapper_review",
        expected_symbol="Client.fetch",
        reason_substring="timeout",
        cluster="positive_control",
        files={
            "client.py": """
class Client:
    def _send(self, url: str, retries: int = 1, timeout: float = 5.0):
        return (url, retries, timeout)

    def fetch(self, url: str, retries: int = 1, timeout: float = 5.0, fallback: bool = False):
        if fallback:
            return self._send(url, retries=retries)
        return self._send(url, retries=retries)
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
    GoldenCase(
        case_id="fp_humming_polymorphic_base_get_config",
        kind="must_not_fire",
        language="python",
        detector="delegating_wrapper_review",
        expected_symbol="DeviceHeuristics.get_config",
        reason_substring="use_m_major_input_scale",
        cluster="delegating_wrapper_review:interface_parity_param",
        files={
            "humming/smem.py": """
def estimate_smem_size_layer(block_n: int, use_m_major_input_scale: bool = False) -> int:
    return block_n + (1 if use_m_major_input_scale else 0)
""",
            "humming/tune/base.py": """
from humming.smem import estimate_smem_size_layer

class DeviceHeuristics:
    def get_config(self, block_n: int, use_m_major_input_scale: bool = False) -> int:
        if block_n > 64:
            return estimate_smem_size_layer(block_n=block_n)
        return estimate_smem_size_layer(block_n=block_n)

class Sm90Heuristics(DeviceHeuristics):
    def get_config(self, block_n: int, use_m_major_input_scale: bool = False) -> int:
        return estimate_smem_size_layer(
            block_n=block_n,
            use_m_major_input_scale=use_m_major_input_scale,
        )
""",
        },
    ),
    GoldenCase(
        case_id="fp_humming_polymorphic_sub_get_config",
        kind="must_not_fire",
        language="python",
        detector="delegating_wrapper_review",
        expected_symbol="PPUSm80Heuristics.get_config",
        reason_substring="use_m_major_input_scale",
        cluster="delegating_wrapper_review:interface_parity_param",
        files={
            "humming/smem.py": """
def estimate_smem_size_layer(block_n: int, use_m_major_input_scale: bool = False) -> int:
    return block_n + (1 if use_m_major_input_scale else 0)
""",
            "humming/tune/base.py": """
from humming.smem import estimate_smem_size_layer

class DeviceHeuristics:
    def get_config(self, block_n: int, use_m_major_input_scale: bool = False) -> int:
        return estimate_smem_size_layer(block_n=block_n)

class Sm90Heuristics(DeviceHeuristics):
    def get_config(self, block_n: int, use_m_major_input_scale: bool = False) -> int:
        return estimate_smem_size_layer(
            block_n=block_n,
            use_m_major_input_scale=use_m_major_input_scale,
        )
""",
            "humming/tune/ppu_sm80.py": """
from humming.smem import estimate_smem_size_layer
from humming.tune.base import DeviceHeuristics

class PPUSm80Heuristics(DeviceHeuristics):
    def get_config(self, block_n: int, use_m_major_input_scale: bool = False) -> int:
        return estimate_smem_size_layer(block_n=block_n)
""",
        },
    ),
    GoldenCase(
        case_id="fp_mattergen_lattice_vpsde",
        kind="must_not_fire",
        language="python",
        detector="delegating_wrapper_review",
        expected_symbol="LatticeVPSDE.sample_marginal",
        reason_substring="batch_idx",
        cluster="delegating_wrapper_review:interface_parity_param",
        files={
            "mattergen/sde_lib.py": """
class SDE:
    def marginal_prob(self, x, t, batch_idx=None, batch=None):
        return (x, t)

    def sample_marginal(self, x, t, batch_idx=None, batch=None):
        return self.marginal_prob(x=x, t=t, batch_idx=batch_idx, batch=batch)
""",
            "mattergen/corruption.py": """
from mattergen.sde_lib import SDE

class LatticeVPSDE(SDE):
    def marginal_prob(self, x, t, batch_idx=None, batch=None):
        return (x, batch_idx, batch)

    def sample_marginal(self, x, t, batch_idx=None, batch=None):
        return self.marginal_prob(x=x, t=t, batch=batch)
""",
        },
    ),
    GoldenCase(
        case_id="fp_exactly_market_delegatecall",
        kind="must_not_fire",
        language="solidity",
        detector="parameter_sink_review",
        expected_symbol="Market.initialize",
        cluster="parameter_sink_review:inline_assembly_or_delegatecall",
        files={
            "contracts/Market.sol": """
pragma solidity ^0.8.20;
contract Market {
    address public extension;
    function delegateToExtension() internal {
        address impl = extension;
        assembly {
            calldatacopy(0, 0, calldatasize())
            let ok := delegatecall(gas(), impl, 0, calldatasize(), 0, 0)
            returndatacopy(0, 0, returndatasize())
            if iszero(ok) { revert(0, returndatasize()) }
            return(0, returndatasize())
        }
    }
    function initialize(uint256 maxFuturePools, uint256 earningsAccumulatorSmoothFactor) external {
        delegateToExtension();
    }
}
"""
        },
    ),
    # ------------------------------------------------------------------
    # Sprint #4 Two-Sided Controls (override_modifier_review & sibling_guard_asymmetry)
    # ------------------------------------------------------------------
    GoldenCase(
        case_id="tp_solidity_override_drops_reentrancy_keeps_auth",
        kind="must_fire",
        language="solidity",
        detector="override_modifier_review",
        expected_symbol="HybridVault.withdraw",
        reason_substring="nonReentrant",
        cluster="positive_control",
        files={
            "src/HybridVault.sol": """
pragma solidity ^0.8.20;
contract BaseVault {
    address public owner;
    uint256 public total;
    modifier onlyOwner() {
        require(msg.sender == owner, "Unauthorized");
        _;
    }
    modifier nonReentrant() { _; }
    function withdraw(uint256 amount) public virtual onlyOwner nonReentrant {
        total -= amount;
    }
}
contract HybridVault is BaseVault {
    function withdraw(uint256 amount) public override {
        require(msg.sender == owner, "Unauthorized");
        total -= amount;
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="tp_solidity_override_noop_if_branch_without_revert",
        kind="must_fire",
        language="solidity",
        detector="override_modifier_review",
        expected_symbol="WeakOverride.setConfig",
        reason_substring="onlyOwner",
        cluster="positive_control",
        files={
            "src/WeakOverride.sol": """
pragma solidity ^0.8.20;
contract BaseConfig {
    address public owner;
    uint256 public config;
    modifier onlyOwner() {
        require(msg.sender == owner, "Unauthorized");
        _;
    }
    function setConfig(uint256 value) public virtual onlyOwner {
        config = value;
    }
}
contract WeakOverride is BaseConfig {
    uint256 public fee;
    function setConfig(uint256 value) public override {
        if (msg.sender != owner) {
            fee = 1;
        }
        config = value;
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="tp_solidity_batch_direct_mutation_unguarded",
        kind="must_fire",
        language="solidity",
        detector="sibling_guard_asymmetry",
        expected_symbol="MixedBatchVault.withdrawBatch",
        reason_substring="nonReentrant",
        cluster="positive_control",
        files={
            "src/MixedBatchVault.sol": """
pragma solidity ^0.8.20;
interface IERC20 {
    function transfer(address to, uint256 amt) external returns (bool);
}
contract MixedBatchVault {
    IERC20 public token;
    uint256 private _status;
    function _nonReentrantBefore() internal {
        require(_status == 0, "Reentrant");
        _status = 1;
    }
    function _nonReentrantAfter() internal {
        _status = 0;
    }
    function _withdrawOne(address to, uint256 amt) internal {
        _nonReentrantBefore();
        token.transfer(to, amt);
        _nonReentrantAfter();
    }
    function withdraw(address to, uint256 amt) external {
        _withdrawOne(to, amt);
    }
    function withdrawBatch(address to, uint256[] calldata amts) external {
        token.transfer(to, 1);
        for (uint256 i = 0; i < amts.length; i++) {
            _withdrawOne(to, amts[i]);
        }
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="fp_lsp0_override_lsp20_verify_call",
        kind="must_not_fire",
        language="solidity",
        detector="override_modifier_review",
        expected_symbol="LSP0ERC725AccountCore.setData",
        cluster="override_modifier_review:alt_auth_barrier",
        files={
            "packages/lsp20-contracts/contracts/LSP20CallVerification.sol": """
pragma solidity ^0.8.4;
interface ILSP20 {
    function lsp20VerifyCall(address caller, uint256 value, bytes calldata data) external returns (bytes4);
}
library LSP20CallVerification {
    function _verifyCall(address logicVerifier) internal returns (bytes4 magicValue) {
        magicValue = ILSP20(logicVerifier).lsp20VerifyCall(msg.sender, msg.value, msg.data);
        if (bytes3(magicValue) != bytes3(ILSP20.lsp20VerifyCall.selector)) {
            revert("LSP20InvalidMagicValue");
        }
    }
}
""",
            "packages/lsp0-contracts/contracts/LSP0ERC725AccountCore.sol": """
pragma solidity ^0.8.4;
import {LSP20CallVerification} from "../../lsp20-contracts/contracts/LSP20CallVerification.sol";
contract ERC725Core {
    address private _owner;
    mapping(bytes32 => bytes) internal _store;
    modifier onlyOwner() {
        require(msg.sender == _owner, "NotOwner");
        _;
    }
    function owner() public view virtual returns (address) {
        return _owner;
    }
    function setData(bytes32 dataKey, bytes memory dataValue) public payable virtual onlyOwner {
        _store[dataKey] = dataValue;
    }
}
contract LSP0ERC725AccountCore is ERC725Core {
    function setData(bytes32 dataKey, bytes memory dataValue) public payable virtual override {
        address accountOwner = owner();
        if (msg.sender != accountOwner) {
            LSP20CallVerification._verifyCall(accountOwner);
        }
        _store[dataKey] = dataValue;
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="fp_lsp9_override_validate_and_identify_caller",
        kind="must_not_fire",
        language="solidity",
        detector="override_modifier_review",
        expected_symbol="LSP9VaultCore.setData",
        cluster="override_modifier_review:alt_auth_barrier",
        files={
            "packages/lsp9-contracts/contracts/LSP9VaultCore.sol": """
pragma solidity ^0.8.4;
contract ERC725YCore {
    address private _owner;
    mapping(bytes32 => bytes) internal _store;
    modifier onlyOwner() {
        require(msg.sender == _owner, "NotOwner");
        _;
    }
    function owner() public view virtual returns (address) {
        return _owner;
    }
    function setData(bytes32 dataKey, bytes memory dataValue) public payable virtual onlyOwner {
        _store[dataKey] = dataValue;
    }
}
contract LSP9VaultCore is ERC725YCore {
    address public universalReceiverDelegate;
    function _validateAndIdentifyCaller() internal view virtual {
        if (msg.sender != owner()) {
            if (msg.sender != universalReceiverDelegate) {
                revert("LSP9VaultNotOwnerOrDelegate");
            }
        }
    }
    function setData(bytes32 dataKey, bytes memory dataValue) public payable virtual override {
        _validateAndIdentifyCaller();
        _store[dataKey] = dataValue;
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="fp_lsp6_execute_batch_loop_reentrancy",
        kind="must_not_fire",
        language="solidity",
        detector="sibling_guard_asymmetry",
        expected_symbol="LSP6KeyManagerCore.executeBatch",
        cluster="sibling_guard_asymmetry:intentional_policy_wrapper",
        files={
            "packages/lsp6-contracts/contracts/LSP6KeyManagerCore.sol": """
pragma solidity ^0.8.4;
contract LSP6KeyManagerCore {
    uint256 private _status;
    function _nonReentrantBefore() internal {
        require(_status == 0, "Reentrant");
        _status = 1;
    }
    function _nonReentrantAfter() internal {
        _status = 0;
    }
    function _execute(address target, uint256 value, bytes calldata payload) internal returns (bytes memory) {
        _nonReentrantBefore();
        (bool ok, bytes memory res) = target.call{value: value}(payload);
        require(ok, "CallFailed");
        _nonReentrantAfter();
        return res;
    }
    function execute(address target, uint256 value, bytes calldata payload) external payable returns (bytes memory) {
        return _execute(target, value, payload);
    }
    function executeBatch(address[] calldata targets, uint256[] calldata values, bytes[] calldata payloads)
        external
        payable
        returns (bytes[] memory results)
    {
        results = new bytes[](payloads.length);
        for (uint256 i = 0; i < payloads.length; i++) {
            results[i] = _execute(targets[i], values[i], payloads[i]);
        }
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="fp_lsp26_follow_batch_loop_guard",
        kind="must_not_fire",
        language="solidity",
        detector="sibling_guard_asymmetry",
        expected_symbol="LSP26FollowerSystem.followBatch",
        cluster="sibling_guard_asymmetry:intentional_policy_wrapper",
        files={
            "packages/lsp26-contracts/contracts/LSP26FollowerSystem.sol": """
pragma solidity ^0.8.20;
contract LSP26FollowerSystem {
    mapping(address => mapping(address => bool)) internal _following;
    bool public paused;
    function _requireNotPaused() internal view {
        require(!paused, "Paused");
    }
    function _follow(address addr) internal {
        _requireNotPaused();
        require(msg.sender != addr, "CannotFollowSelf");
        _following[msg.sender][addr] = true;
    }
    function follow(address addr) external {
        _follow(addr);
    }
    function followBatch(address[] memory addresses) external {
        for (uint256 i = 0; i < addresses.length; i++) {
            _follow(addresses[i]);
        }
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="fp_oz_erc20_burnable_msg_sender_fn",
        kind="must_not_fire",
        language="solidity",
        detector="sibling_guard_asymmetry",
        expected_symbol="ERC20Burnable.burn",
        cluster="sibling_guard_asymmetry:intentional_policy_wrapper",
        files={
            "contracts/ERC20Burnable.sol": """
pragma solidity ^0.8.20;
contract ERC20Burnable {
    mapping(address => uint256) public balances;
    function _msgSender() internal view virtual returns (address) {
        return msg.sender;
    }
    function _burn(address account, uint256 value) internal {
        balances[account] -= value;
    }
    function _spendAllowance(address owner, address spender, uint256 value) internal {}
    function burn(uint256 value) public virtual {
        _burn(_msgSender(), value);
    }
    function burnFrom(address account, uint256 value) public virtual {
        _spendAllowance(account, _msgSender(), value);
        _burn(account, value);
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="fp_standard_bridge_only_eoa_to_variant",
        kind="must_not_fire",
        language="solidity",
        detector="sibling_guard_asymmetry",
        expected_symbol="L1StandardBridge.depositERC20To",
        cluster="sibling_guard_asymmetry:intentional_policy_wrapper",
        files={
            "src/L1/L1StandardBridge.sol": """
pragma solidity ^0.8.20;
contract L1StandardBridge {
    mapping(address => uint256) public deposits;
    modifier onlyEOA() {
        require(msg.sender == tx.origin, "NotEOA");
        _;
    }
    function _initiateERC20Deposit(address _from, address _to, uint256 _amount) internal {
        deposits[_to] += _amount;
        _from;
    }
    function depositERC20(uint256 _amount) external virtual onlyEOA {
        _initiateERC20Deposit(msg.sender, msg.sender, _amount);
    }
    function depositERC20To(address _to, uint256 _amount) external virtual {
        _initiateERC20Deposit(msg.sender, _to, _amount);
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="fp_aggregate_verifier_param_bounds_and_nullify",
        kind="must_not_fire",
        language="solidity",
        detector="sibling_guard_asymmetry",
        expected_symbol="AggregateVerifier.resolve",
        cluster="sibling_guard_asymmetry:intentional_policy_wrapper",
        files={
            "src/L1/proofs/AggregateVerifier.sol": """
pragma solidity ^0.8.20;
contract AggregateVerifier {
    uint256 public rootsCount;
    mapping(uint256 => uint8) public claims;

    function _getParentGameStatus() internal view returns (uint8) {
        return 0;
    }
    function intermediateOutputRootsCount() public view returns (uint256) {
        return rootsCount;
    }
    function challenge(uint256 _intermediateRootIndex) external {
        if (_getParentGameStatus() != 0) revert("BadParent");
        if (_intermediateRootIndex >= intermediateOutputRootsCount()) revert("BadIndex");
        claims[_intermediateRootIndex] = 1;
    }
    function step(uint256 _intermediateRootIndex) external {
        if (_getParentGameStatus() != 0) revert("BadParent");
        if (_intermediateRootIndex >= intermediateOutputRootsCount()) revert("BadIndex");
        claims[_intermediateRootIndex] = 2;
    }
    function prove(uint256 _intermediateRootIndex) external {
        if (_getParentGameStatus() != 0) revert("BadParent");
        if (_intermediateRootIndex >= intermediateOutputRootsCount()) revert("BadIndex");
        claims[_intermediateRootIndex] = 6;
    }
    function verifyProposalProof(bytes32 _outputRoot, uint256 _l2BlockNumber) external {
        if (_getParentGameStatus() != 0) revert("BadParent");
        claims[_l2BlockNumber] = 3;
        _outputRoot;
    }
    function nullify(uint256 _intermediateRootIndex) external {
        if (_intermediateRootIndex >= intermediateOutputRootsCount()) revert("BadIndex");
        claims[_intermediateRootIndex] = 4;
    }
    function resolve() external {
        if (_getParentGameStatus() != 0) revert("BadParent");
        claims[0] = 5;
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="fp_aggregate_verifier_verify_proposal_proof",
        kind="must_not_fire",
        language="solidity",
        detector="sibling_guard_asymmetry",
        expected_symbol="AggregateVerifier.verifyProposalProof",
        cluster="sibling_guard_asymmetry:intentional_policy_wrapper",
        files={
            "src/L1/proofs/AggregateVerifier.sol": """
pragma solidity ^0.8.20;
contract AggregateVerifier {
    uint256 public rootsCount;
    mapping(uint256 => uint8) public claims;

    function _getParentGameStatus() internal view returns (uint8) {
        return 0;
    }
    function intermediateOutputRootsCount() public view returns (uint256) {
        return rootsCount;
    }
    function challenge(uint256 _intermediateRootIndex) external {
        if (_getParentGameStatus() != 0) revert("BadParent");
        if (_intermediateRootIndex >= intermediateOutputRootsCount()) revert("BadIndex");
        claims[_intermediateRootIndex] = 1;
    }
    function step(uint256 _intermediateRootIndex) external {
        if (_getParentGameStatus() != 0) revert("BadParent");
        if (_intermediateRootIndex >= intermediateOutputRootsCount()) revert("BadIndex");
        claims[_intermediateRootIndex] = 2;
    }
    function prove(uint256 _intermediateRootIndex) external {
        if (_getParentGameStatus() != 0) revert("BadParent");
        if (_intermediateRootIndex >= intermediateOutputRootsCount()) revert("BadIndex");
        claims[_intermediateRootIndex] = 6;
    }
    function verifyProposalProof(bytes32 _outputRoot, uint256 _l2BlockNumber) external {
        if (_getParentGameStatus() != 0) revert("BadParent");
        claims[_l2BlockNumber] = 3;
        _outputRoot;
    }
    function nullify(uint256 _intermediateRootIndex) external {
        if (_intermediateRootIndex >= intermediateOutputRootsCount()) revert("BadIndex");
        claims[_intermediateRootIndex] = 4;
    }
    function resolve() external {
        if (_getParentGameStatus() != 0) revert("BadParent");
        claims[0] = 5;
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="fp_aggregate_verifier_nullify_unconditional_refutation",
        kind="must_not_fire",
        language="solidity",
        detector="sibling_guard_asymmetry",
        expected_symbol="AggregateVerifier.nullify",
        cluster="sibling_guard_asymmetry:intentional_policy_wrapper",
        files={
            "src/L1/proofs/AggregateVerifier.sol": """
pragma solidity ^0.8.20;
contract AggregateVerifier {
    uint256 public rootsCount;
    uint256 public counteredIndexPlusOne;
    bool public resolved;

    function _getParentGameStatus() internal view returns (uint8) {
        return 0;
    }
    function intermediateOutputRootsCount() public view returns (uint256) {
        return rootsCount;
    }
    function challenge(uint256 _intermediateRootIndex) external {
        if (_getParentGameStatus() != 0) revert("BadParent");
        if (_intermediateRootIndex >= intermediateOutputRootsCount()) revert("BadIndex");
        counteredIndexPlusOne = _intermediateRootIndex + 1;
    }
    function step(uint256 _intermediateRootIndex) external {
        if (_getParentGameStatus() != 0) revert("BadParent");
        if (_intermediateRootIndex >= intermediateOutputRootsCount()) revert("BadIndex");
        counteredIndexPlusOne = _intermediateRootIndex + 1;
    }
    function nullify(uint256 _intermediateRootIndex) external {
        if (_intermediateRootIndex >= intermediateOutputRootsCount()) revert("BadIndex");
        counteredIndexPlusOne = 0;
    }
    function resolve() external {
        if (_getParentGameStatus() != 0) revert("BadParent");
        resolved = counteredIndexPlusOne == 0;
    }
}
"""
        },
    ),
    # ------------------------------------------------------------------
    # Sprint #5 Two-Sided Controls (2026-12-08 R&D Learnings)
    # ------------------------------------------------------------------
    GoldenCase(
        case_id="tp_pymavlink_distance_two_wrapper",
        kind="must_fire",
        language="python",
        detector="delegating_wrapper_review",
        expected_symbol="distance_two",
        reason_substring="horizontal",
        cluster="verified_tp",
        files={
            "mavextra.py": """
from math import atan2, cos, radians, sin, sqrt

def get_lat_lon_alt(MSG):
    return (radians(MSG.Lat), radians(MSG.Lng), MSG.Alt)

def _distance_two(MSG1, MSG2, horizontal=True):
    (lat1, lon1, alt1) = get_lat_lon_alt(MSG1)
    (lat2, lon2, alt2) = get_lat_lon_alt(MSG2)
    dLat = lat2 - lat1
    dLon = lon2 - lon1
    a = sin(0.5 * dLat) ** 2 + sin(0.5 * dLon) ** 2 * cos(lat1) * cos(lat2)
    c = 2.0 * atan2(sqrt(a), sqrt(1.0 - a))
    ground_dist = 6371 * 1000 * c
    if horizontal:
        return ground_dist
    return sqrt(ground_dist ** 2 + (alt2 - alt1) ** 2)

def distance_two(MSG1, MSG2, horizontal=True):
    try:
        return _distance_two(MSG1, MSG2)
    except Exception:
        return None
""",
            "mavexpression.py": """
from mavextra import *

def evaluate_expression(expression, vars):
    return eval(expression, globals(), vars)
""",
        },
    ),
    GoldenCase(
        case_id="tp_lutris_exercised_intraclass_wrapper",
        kind="must_fire",
        language="python",
        detector="delegating_wrapper_review",
        expected_symbol="ScaledImage.new_scaled_from_path",
        reason_substring="preserve_aspect_ratio",
        cluster="positive_control",
        files={
            "lutris/gui/widgets/utils.py": """
def get_required_pixbuf_by_path(path, size=None, preserve_aspect_ratio=True):
    return (path, size, preserve_aspect_ratio)
""",
            "lutris/gui/widgets/scaled_image.py": """
from lutris.gui.widgets.utils import get_required_pixbuf_by_path

class ScaledImage:
    @staticmethod
    def new_scaled_from_path(path, size=None, preserve_aspect_ratio=True, scale_factor=1):
        pixbuf_size = (size[0] * scale_factor, size[1] * scale_factor) if size else None
        return get_required_pixbuf_by_path(path, pixbuf_size)

    @staticmethod
    def get_runtime_icon_image(path, scale_factor=1):
        return ScaledImage.new_scaled_from_path(path, size=(32, 32), preserve_aspect_ratio=False, scale_factor=scale_factor)
""",
            "lutris/gui/config/services_box.py": """
from lutris.gui.widgets.scaled_image import ScaledImage

def build_icon(path):
    return ScaledImage.get_runtime_icon_image(path)
""",
        },
    ),
    GoldenCase(
        case_id="tp_solidity_withdraw_collateral_missing_accrue",
        kind="must_fire",
        language="solidity",
        detector="sibling_guard_asymmetry",
        expected_symbol="MorphoLike.withdrawCollateral",
        reason_substring="_accrueInterest()",
        cluster="positive_control",
        files={
            "src/MorphoLike.sol": """
pragma solidity ^0.8.20;
contract MorphoLike {
    struct Market {
        uint128 totalSupplyAssets;
        uint128 totalSupplyShares;
        uint128 totalBorrowAssets;
        uint128 totalBorrowShares;
        uint128 lastUpdate;
    }
    struct Position {
        uint256 supplyShares;
        uint128 borrowShares;
        uint128 collateral;
    }
    mapping(bytes32 => Market) public market;
    mapping(bytes32 => mapping(address => Position)) public position;

    function _accrueInterest(bytes32 id) internal {
        market[id].totalBorrowAssets += 1;
        market[id].totalSupplyAssets += 1;
        market[id].lastUpdate = uint128(block.timestamp);
    }

    function _isHealthy(bytes32 id, address borrower) internal view returns (bool) {
        return _isHealthyWithPrice(id, borrower, 1e18);
    }

    function _isHealthyWithPrice(bytes32 id, address borrower, uint256 price) internal view returns (bool) {
        uint256 borrowed = uint256(position[id][borrower].borrowShares) * market[id].totalBorrowAssets;
        return uint256(position[id][borrower].collateral) * price >= borrowed;
    }

    function supply(bytes32 id, uint128 assets) external {
        _accrueInterest(id);
        position[id][msg.sender].supplyShares += assets;
        market[id].totalSupplyAssets += assets;
    }

    function borrow(bytes32 id, uint128 assets) external {
        _accrueInterest(id);
        position[id][msg.sender].borrowShares += assets;
        market[id].totalBorrowAssets += assets;
    }

    function withdrawCollateral(bytes32 id, uint128 assets) external {
        require(market[id].lastUpdate != 0, "NotCreated");
        position[id][msg.sender].collateral -= assets;
        require(_isHealthy(id, msg.sender), "Unhealthy");
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="tp_solidity_create_loan_existing_market_missing_accrue",
        kind="must_fire",
        language="solidity",
        detector="sibling_guard_asymmetry",
        expected_symbol="MorphoLike.createLoan",
        reason_substring="_accrueInterest()",
        cluster="positive_control",
        files={
            "src/MorphoLike.sol": """
pragma solidity ^0.8.20;
contract MorphoLike {
    struct Market {
        uint128 totalSupplyAssets;
        uint128 totalBorrowAssets;
        uint128 lastUpdate;
    }
    mapping(bytes32 => Market) public market;

    function _accrueInterest(bytes32 id) internal {
        market[id].totalBorrowAssets += 1;
        market[id].totalSupplyAssets += 1;
        market[id].lastUpdate = uint128(block.timestamp);
    }

    function supply(bytes32 id, uint128 assets) external {
        _accrueInterest(id);
        market[id].totalSupplyAssets += assets;
    }

    function repay(bytes32 id, uint128 assets) external {
        _accrueInterest(id);
        market[id].totalBorrowAssets -= assets;
    }

    function createLoan(bytes32 id, uint128 assets) external {
        require(market[id].lastUpdate != 0, "NotCreated");
        market[id].totalBorrowAssets += assets;
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="fp_base_spacer_storage_layout_vars",
        kind="must_not_fire",
        language="solidity",
        detector="state_sink_review",
        expected_symbol="OptimismPortal2.spacer_63_0_20",
        cluster="state_sink_review:other",
        files={
            "src/L1/OptimismPortal2.sol": """
pragma solidity ^0.8.20;
contract OptimismPortal2 {
    /// @custom:spacer l2Sender
    address private spacer_63_0_20;
    uint256 public activeCounter;
    function bump() external {
        activeCounter += 1;
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="fp_metamask_stateless_delegator_signature_length",
        kind="must_not_fire",
        language="solidity",
        detector="state_sink_review",
        expected_symbol="EIP7702StatelessDeleGator.SIGNATURE_LENGTH",
        cluster="state_sink_review:solidity_constant_or_immutable",
        files={
            "src/EIP7702/EIP7702StatelessDeleGator.sol": """
pragma solidity ^0.8.23;
contract EIP7702StatelessDeleGator {
    string public constant NAME = "EIP7702StatelessDeleGator";
    string public constant DOMAIN_VERSION = "1";
    uint256 private constant SIGNATURE_LENGTH = 65;
    string public label;
    constructor() {
        label = string.concat(NAME, DOMAIN_VERSION);
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="fp_metamask_vault_migration_batch_compliance",
        kind="must_not_fire",
        language="solidity",
        detector="sibling_guard_asymmetry",
        expected_symbol="VaultMigrationHelper.premiumTransferBatch",
        cluster="sibling_guard_asymmetry:alt_auth_barrier",
        files={
            "src/helpers/VaultMigrationHelper.sol": """
pragma solidity ^0.8.23;
contract VaultMigrationHelper {
    mapping(bytes32 => bool) public usedComplianceSignatures;
    struct TransferParams {
        address from;
        address to;
        uint256 amount;
        bytes signature;
    }
    function _verifyTransferCompliance(TransferParams calldata p) private {
        bytes32 h = keccak256(abi.encode(address(this), p.from, p.to, p.amount));
        require(!usedComplianceSignatures[h], "Used");
        address signer = address(uint160(uint256(keccak256(p.signature))));
        require(signer != address(0), "InvalidSigner");
        usedComplianceSignatures[h] = true;
    }
    function _premiumTransfer(TransferParams calldata p) internal {
        _verifyTransferCompliance(p);
    }
    function premiumTransfer(TransferParams calldata p) external {
        _premiumTransfer(p);
    }
    function premiumTransferBatch(TransferParams[] calldata p) external {
        for (uint256 i = 0; i < p.length; ++i) {
            _premiumTransfer(p[i]);
        }
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="fp_solarity_indexed_merkle_tree_set_hashers",
        kind="must_not_fire",
        language="solidity",
        detector="sibling_guard_asymmetry",
        expected_symbol="IndexedMerkleTree.setHashers",
        cluster="sibling_guard_asymmetry:intentional_policy_wrapper",
        files={
            "contracts/libs/data-structures/IndexedMerkleTree.sol": """
pragma solidity ^0.8.21;
library IndexedMerkleTree {
    struct IndexedMT {
        uint256 levelsCount;
        bool isCustomHasherSet;
        uint256[] leaves;
    }
    struct UintIndexedMT {
        IndexedMT _indexedMT;
    }
    modifier onlyInitialized(IndexedMT storage tree) {
        require(tree.levelsCount > 0, "NotInitialized");
        _;
    }
    function setHashers(UintIndexedMT storage tree) internal {
        _setHashers(tree._indexedMT);
    }
    function add(UintIndexedMT storage tree, uint256 value) internal returns (uint256) {
        return _add(tree._indexedMT, value);
    }
    function update(UintIndexedMT storage tree, uint256 idx, uint256 value) internal {
        _update(tree._indexedMT, idx, value);
    }
    function _setHashers(IndexedMT storage tree) private {
        require(tree.levelsCount == 0, "AlreadyInitialized");
        tree.isCustomHasherSet = true;
    }
    function _add(IndexedMT storage tree, uint256 value) private onlyInitialized(tree) returns (uint256) {
        tree.leaves.push(value);
        return tree.leaves.length - 1;
    }
    function _update(IndexedMT storage tree, uint256 idx, uint256 value) private onlyInitialized(tree) {
        tree.leaves[idx] = value;
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="fp_morpho_create_market_uninitialized_guard",
        kind="must_not_fire",
        language="solidity",
        detector="sibling_guard_asymmetry",
        expected_symbol="Morpho.createMarket",
        cluster="sibling_guard_asymmetry:intentional_state_sync_deferral",
        files={
            "src/Morpho.sol": """
pragma solidity ^0.8.20;
contract Morpho {
    struct Market {
        uint128 totalSupplyAssets;
        uint128 totalBorrowAssets;
        uint128 lastUpdate;
    }
    mapping(bytes32 => Market) public market;

    function _accrueInterest(bytes32 id) internal {
        market[id].totalBorrowAssets += 1;
        market[id].totalSupplyAssets += 1;
        market[id].lastUpdate = uint128(block.timestamp);
    }

    function createMarket(bytes32 id) external {
        require(market[id].lastUpdate == 0, "AlreadyCreated");
        market[id].lastUpdate = uint128(block.timestamp);
    }

    function accrueInterest(bytes32 id) external {
        require(market[id].lastUpdate != 0, "NotCreated");
        _accrueInterest(id);
    }

    function supply(bytes32 id, uint128 assets) external {
        require(market[id].lastUpdate != 0, "NotCreated");
        _accrueInterest(id);
        market[id].totalSupplyAssets += assets;
    }

    function borrow(bytes32 id, uint128 assets) external {
        require(market[id].lastUpdate != 0, "NotCreated");
        _accrueInterest(id);
        market[id].totalBorrowAssets += assets;
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="fp_morpho_supply_collateral_disjoint_sync_fields",
        kind="must_not_fire",
        language="solidity",
        detector="sibling_guard_asymmetry",
        expected_symbol="Morpho.supplyCollateral",
        cluster="sibling_guard_asymmetry:intentional_state_sync_deferral",
        files={
            "src/Morpho.sol": """
pragma solidity ^0.8.20;
contract Morpho {
    struct Market {
        uint128 totalSupplyAssets;
        uint128 totalSupplyShares;
        uint128 totalBorrowAssets;
        uint128 totalBorrowShares;
        uint128 lastUpdate;
    }
    struct Position {
        uint256 supplyShares;
        uint128 borrowShares;
        uint128 collateral;
    }
    mapping(bytes32 => Market) public market;
    mapping(bytes32 => mapping(address => Position)) public position;
    address public feeRecipient;

    function _accrueInterest(bytes32 id) internal {
        market[id].totalBorrowAssets += 1;
        market[id].totalSupplyAssets += 1;
        position[id][feeRecipient].supplyShares += 1;
        market[id].totalSupplyShares += 1;
        market[id].lastUpdate = uint128(block.timestamp);
    }

    function supply(bytes32 id, uint128 assets) external {
        require(market[id].lastUpdate != 0, "NotCreated");
        _accrueInterest(id);
        position[id][msg.sender].supplyShares += assets;
        market[id].totalSupplyAssets += assets;
    }

    function borrow(bytes32 id, uint128 assets) external {
        require(market[id].lastUpdate != 0, "NotCreated");
        _accrueInterest(id);
        position[id][msg.sender].borrowShares += assets;
        market[id].totalBorrowAssets += assets;
    }

    function supplyCollateral(bytes32 id, uint128 assets, address onBehalf) external {
        require(market[id].lastUpdate != 0, "NotCreated");
        position[id][onBehalf].collateral += assets;
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="fp_morpho_set_authorization_msg_sender_vs_sig",
        kind="must_not_fire",
        language="solidity",
        detector="sibling_guard_asymmetry",
        expected_symbol="Morpho.setAuthorization",
        cluster="sibling_guard_asymmetry:alt_auth_barrier",
        files={
            "src/Morpho.sol": """
pragma solidity ^0.8.20;
contract Morpho {
    mapping(address => mapping(address => bool)) public isAuthorized;
    mapping(address => uint256) public nonce;

    function setAuthorization(address authorized, bool newIsAuthorized) external {
        require(newIsAuthorized != isAuthorized[msg.sender][authorized], "AlreadySet");
        isAuthorized[msg.sender][authorized] = newIsAuthorized;
    }

    function setAuthorizationWithSig(
        address authorizer,
        address authorized,
        bool newIsAuthorized,
        uint256 deadline,
        uint8 v,
        bytes32 r,
        bytes32 s
    ) external {
        require(block.timestamp <= deadline, "Expired");
        bytes32 digest = keccak256(abi.encode(authorizer, authorized, newIsAuthorized, nonce[authorizer]++));
        address signatory = ecrecover(digest, v, r, s);
        require(signatory != address(0) && authorizer == signatory, "InvalidSig");
        isAuthorized[authorizer][authorized] = newIsAuthorized;
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="fp_datasette_template_row_label",
        kind="must_not_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="Row.__init__",
        reason_substring="row_label",
        cluster="parameter_sink_review:dynamic_read_or_reflection",
        files={
            "datasette/views/table.py": """
class Row:
    def __init__(self, cells, pk_path=None, row_path=None, row_label=None):
        self.cells = cells
        self.pk_path = pk_path
        self.row_path = row_path
        self.row_label = row_label

    def render(self):
        return (self.cells, self.pk_path, self.row_path)
""",
        },
        template_files={
            "datasette/templates/_table.html": '<tr{% if row.row_label %} data-row-label="{{ row.row_label }}"{% endif %}></tr>',
        },
    ),
    GoldenCase(
        case_id="fp_lutris_closed_intraclass_unexercised_wrapper",
        kind="must_not_fire",
        language="python",
        detector="delegating_wrapper_review",
        expected_symbol="ScaledImage.new_scaled_from_path",
        reason_substring="preserve_aspect_ratio",
        cluster="delegating_wrapper_review:unexercised_dead_param",
        files={
            "lutris/gui/widgets/utils.py": """
def get_required_pixbuf_by_path(path, size=None, preserve_aspect_ratio=True):
    return (path, size, preserve_aspect_ratio)
""",
            "lutris/gui/widgets/scaled_image.py": """
from lutris.gui.widgets.utils import get_required_pixbuf_by_path

class ScaledImage:
    @staticmethod
    def new_scaled_from_path(path, size=None, preserve_aspect_ratio=True, scale_factor=1):
        pixbuf_size = (size[0] * scale_factor, size[1] * scale_factor) if size else None
        return get_required_pixbuf_by_path(path, pixbuf_size)

    @staticmethod
    def get_runtime_icon_image(path, scale_factor=1):
        return ScaledImage.new_scaled_from_path(path, size=(32, 32), scale_factor=scale_factor)
""",
            "lutris/gui/config/services_box.py": """
from lutris.gui.widgets.scaled_image import ScaledImage

def build_icon(path):
    return ScaledImage.get_runtime_icon_image(path)
""",
        },
    ),
    # ------------------------------------------------------------------
    # Sprint #6 (2026-12-09): Must-Fire positive controls + Must-Not-Fire FP regressions
    # ------------------------------------------------------------------
    GoldenCase(
        case_id="tp_pyserde_to_pickle_skip_none",
        kind="must_fire",
        language="python",
        detector="delegating_wrapper_review",
        expected_symbol="to_pickle",
        reason_substring="skip_none",
        cluster="delegating_wrapper_review:verified_bug",
        files={
            "serde/se.py": """
def to_dict(obj, c=None, reuse_instances=True, convert_sets=False, skip_none=False):
    return {"obj": obj, "c": c, "reuse": reuse_instances, "sets": convert_sets, "skip_none": skip_none}
""",
            "serde/pickle.py": """
from serde.se import to_dict

def to_pickle(obj, cls=None, reuse_instances=True, convert_sets=False, skip_none=False):
    return to_dict(obj, c=cls, reuse_instances=reuse_instances, convert_sets=convert_sets)
""",
        },
    ),
    GoldenCase(
        case_id="tp_solidity_both_only_admin_missing_nonreentrant",
        kind="must_fire",
        language="solidity",
        detector="sibling_guard_asymmetry",
        expected_symbol="Treasury.emergencyWithdraw",
        reason_substring="nonReentrant",
        cluster="solidity:sibling_guard_asymmetry",
        files={
            "src/Treasury.sol": """
// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

contract Treasury {
    address public admin;
    mapping(address => uint256) public balances;
    uint256 private _status;

    modifier onlyAdmin() {
        require(msg.sender == admin, "not admin");
        _;
    }

    modifier nonReentrant() {
        require(_status == 0, "reentrant");
        _status = 1;
        _;
        _status = 0;
    }

    function withdraw(address to, uint256 amount) external onlyAdmin nonReentrant {
        balances[to] -= amount;
        (bool ok, ) = to.call{value: amount}("");
        require(ok);
    }

    function rebalance(address to, uint256 amount) external onlyAdmin nonReentrant {
        balances[to] += amount;
        (bool ok, ) = to.call{value: amount}("");
        require(ok);
    }

    function emergencyWithdraw(address to, uint256 amount) external onlyAdmin {
        balances[to] -= amount;
        (bool ok, ) = to.call{value: amount}("");
        require(ok);
    }
}
""",
        },
    ),
    GoldenCase(
        case_id="tp_longlink_orm_soft_delete_omission",
        kind="must_fire",
        language="python",
        detector="sibling_guard_asymmetry",
        expected_symbol="update_member_role",
        reason_substring="soft-delete",
        cluster="python:sibling_guard_asymmetry",
        files={
            "api/services/organizations.py": """
async def update_member_role(session, organization_id, member_id, role):
    membership = await session.scalar(
        select(UserOrganization)
        .join(User, col(User.id) == col(UserOrganization.user_id))
        .where(
            col(UserOrganization.organization_id) == organization_id,
            col(UserOrganization.user_id) == member_id,
            col(User.deleted_at).is_(None),
        )
    )
    other_owner_id = await session.scalar(
        select(col(UserOrganization.user_id)).where(
            col(UserOrganization.organization_id) == organization_id,
            col(UserOrganization.role) == "owner",
            col(UserOrganization.user_id) != member_id,
        )
    )
    return membership, other_owner_id

async def remove_member(session, organization_id, member_id):
    return await session.scalar(
        select(col(UserOrganization.user_id))
        .join(User, col(User.id) == col(UserOrganization.user_id))
        .where(
            col(UserOrganization.organization_id) == organization_id,
            col(UserOrganization.role) == "owner",
            col(UserOrganization.user_id) != member_id,
            col(User.deleted_at).is_(None),
        )
    )
""",
        },
    ),
    GoldenCase(
        case_id="tp_longlink_post_await_uncaught_recheck",
        kind="must_fire",
        language="python",
        detector="sibling_guard_asymmetry",
        expected_symbol="complete_oauth_login",
        reason_substring="oauth_state_claims",
        cluster="python:sibling_guard_asymmetry",
        files={
            "api/routes/auth.py": """
async def complete_oauth_login(oauth_state, provider, code):
    try:
        expected_state, verifier, _ = token.oauth_state_claims(oauth_state, provider)
    except PyJWTError:
        return None
    identity = await oauth.identity(provider, code, verifier)
    _, _, return_to = token.oauth_state_claims(oauth_state, provider)
    return return_to
""",
        },
    ),
    GoldenCase(
        case_id="tp_longlink_asgi_middleware_request_url_path",
        kind="must_fire",
        language="python",
        detector="sibling_guard_asymmetry",
        expected_symbol="IdentityMiddleware.__call__",
        reason_substring="request.url.path",
        cluster="python:sibling_guard_asymmetry",
        files={
            "sdk/middleware/identity.py": """
class IdentityMiddleware:
    def __init__(self, app, mode):
        self.app = app
        self.mode = mode

    async def __call__(self, scope, receive, send):
        request = Request(scope, receive=receive)
        if self.mode == "production" and request.url.path in {"/health", "/ready"}:
            return None
        await self.app(scope, receive, send)
""",
        },
    ),
    GoldenCase(
        case_id="fp_doppler_graduate_permissionless_lifecycle",
        kind="must_not_fire",
        language="solidity",
        detector="sibling_guard_asymmetry",
        expected_symbol="DopplerHookInitializer.graduate",
        cluster="sibling_guard_asymmetry:intentional_policy_wrapper",
        files={
            "src/initializers/DopplerHookInitializer.sol": """
// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

contract DopplerHookInitializer {
    enum PoolStatus { Uninitialized, Initialized, Locked, Graduated }
    struct PoolState { PoolStatus status; address dopplerHook; uint256 liquidity; }
    mapping(address => PoolState) public getState;
    address public airlock;

    modifier onlyAirlock() {
        require(msg.sender == airlock, "only airlock");
        _;
    }

    function setDopplerHook(address asset, address hook) external onlyAirlock {
        getState[asset].dopplerHook = hook;
    }

    function initializeLiquidity(address asset, uint256 amt) external onlyAirlock {
        getState[asset].liquidity = amt;
        getState[asset].status = PoolStatus.Locked;
    }

    function exitLiquidity(address asset) external onlyAirlock {
        getState[asset].liquidity = 0;
    }

    function graduate(address asset) external {
        PoolState memory state = getState[asset];
        require(state.status == PoolStatus.Locked, "wrong status");
        getState[asset].status = PoolStatus.Graduated;
    }
}
""",
        },
    ),
    GoldenCase(
        case_id="fp_doppler_locker_only_approved_migrator_vs_user_unlock",
        kind="must_not_fire",
        language="solidity",
        detector="sibling_guard_asymmetry",
        expected_symbol="StreamableFeesLockerV2.lock",
        cluster="sibling_guard_asymmetry:alt_auth_barrier",
        files={
            "src/lockers/StreamableFeesLockerV2.sol": """
// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

contract StreamableFeesLockerV2 {
    struct Stream { address recipient; uint64 startDate; uint256 balance; }
    mapping(bytes32 => Stream) public streams;
    mapping(address => bool) public approvedMigrators;
    uint256 private _locked;

    modifier onlyApprovedMigrator() {
        require(approvedMigrators[msg.sender], "not migrator");
        _;
    }

    modifier nonReentrant() {
        require(_locked == 0, "reentrant");
        _locked = 1;
        _;
        _locked = 0;
    }

    function lock(bytes32 poolId, address recipient, uint256 amount, address target) external onlyApprovedMigrator {
        require(streams[poolId].startDate == 0, "already locked");
        streams[poolId] = Stream(recipient, uint64(block.timestamp), amount);
        (bool ok, ) = target.call("");
        require(ok);
    }

    function unlock(bytes32 poolId, address target) external nonReentrant {
        Stream memory stream = streams[poolId];
        require(msg.sender == stream.recipient, "not recipient");
        streams[poolId].balance = 0;
        (bool ok, ) = target.call("");
        require(ok);
    }
}
""",
        },
    ),
    GoldenCase(
        case_id="fp_yieldnest_withdraw_asset_only_role_vs_allowance_siblings",
        kind="must_not_fire",
        language="solidity",
        detector="sibling_guard_asymmetry",
        expected_symbol="BaseVault.withdrawAsset",
        cluster="sibling_guard_asymmetry:alt_auth_barrier",
        files={
            "src/BaseVault.sol": """
// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

contract BaseVault {
    bytes32 public constant ASSET_WITHDRAWER_ROLE = keccak256("ASSET_WITHDRAWER_ROLE");
    mapping(address => uint256) public shares;
    uint256 private _reentrancy;

    modifier onlyRole(bytes32 role) {
        require(_hasRole(role, msg.sender), "missing role");
        _;
    }

    modifier nonReentrant() {
        require(_reentrancy == 0, "reentrant");
        _reentrancy = 1;
        _;
        _reentrancy = 0;
    }

    function _hasRole(bytes32, address) internal pure returns (bool) {
        return true;
    }

    function _spendAllowance(address, address, uint256) internal pure {}

    function _withdrawInternal(address owner, address receiver, uint256 amount) internal {
        shares[owner] -= amount;
        (bool ok, ) = receiver.call{value: amount}("");
        require(ok);
    }

    function withdraw(uint256 amount, address receiver, address owner) external nonReentrant {
        if (msg.sender != owner) {
            _spendAllowance(owner, msg.sender, amount);
        }
        _withdrawInternal(owner, receiver, amount);
    }

    function withdrawAsset(uint256 amount, address receiver, address owner) external onlyRole(ASSET_WITHDRAWER_ROLE) {
        _withdrawInternal(owner, receiver, amount);
    }
}
""",
        },
    ),
    GoldenCase(
        case_id="fp_yieldnest_mint_shares_hooks_only_no_asset_param",
        kind="must_not_fire",
        language="solidity",
        detector="sibling_guard_asymmetry",
        expected_symbol="BaseVault.mintShares",
        cluster="sibling_guard_asymmetry:intentional_policy_wrapper",
        files={
            "src/BaseVaultHooks.sol": """
// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

contract BaseVault {
    struct AssetInfo { bool active; }
    struct AssetStorage { mapping(address => AssetInfo) assets; }
    mapping(address => uint256) public balances;
    address public hookAddr;
    address public primaryAsset;

    function hooks() public view returns (address) {
        return hookAddr;
    }

    function _getAssetStorage() internal pure returns (AssetStorage storage s) {
        assembly { s.slot := 1 }
    }

    function _mint(address to, uint256 amount) internal {
        balances[to] += amount;
    }

    function _deposit(address asset_, address receiver, uint256 shares) internal {
        if (!_getAssetStorage().assets[asset_].active) {
            revert();
        }
        _mint(receiver, shares);
    }

    function deposit(uint256 shares, address receiver) external {
        _deposit(primaryAsset, receiver, shares);
    }

    function mint(uint256 shares, address receiver) external {
        _deposit(primaryAsset, receiver, shares);
    }

    function depositAsset(address asset_, uint256 shares, address receiver) external {
        _deposit(asset_, receiver, shares);
    }

    function mintShares(address recipient, uint256 shares) external {
        if (msg.sender != address(hooks())) {
            revert();
        }
        _mint(recipient, shares);
    }
}
""",
        },
    ),
    GoldenCase(
        case_id="fp_cosmos_dbt_dunder_getattribute_dynamic_flags",
        kind="must_not_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="AbstractDbtBase.__init__",
        cluster="parameter_sink_review:dynamic_read_or_reflection",
        files={
            "cosmos/operators/base.py": """
class AbstractDbtBase:
    global_boolean_flags = ("cache_selected_only",)

    def __init__(self, cache_selected_only=False, env=None):
        self.cache_selected_only = cache_selected_only
        self.env = env

    def _apply_cli_flag(self, cache_selected_only=False):
        return cache_selected_only

    def add_global_flags(self):
        flags = []
        for name in self.global_boolean_flags:
            if self.__getattribute__(name) is True:
                flags.append(name)
        return flags, self.env, self._apply_cli_flag()
""",
        },
    ),
    GoldenCase(
        case_id="fp_nutshell_openid_client_unexercised_optional_init_param",
        kind="must_not_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="OpenIDClient.__init__",
        cluster="parameter_sink_review:unexercised_dead_param",
        files={
            "cashu/wallet/auth/openid.py": """
class OpenIDClient:
    def __init__(self, discovery_url, token_url=None, token_expiration_time=None):
        self.discovery_url = discovery_url
        self.token_url = token_url
        self.token_expiration_time = token_expiration_time

    def endpoints(self):
        return (self.discovery_url, self.token_url)
""",
            "cashu/wallet/auth/auth.py": """
from cashu.wallet.auth.openid import OpenIDClient

def build_client(url):
    return OpenIDClient(url, token_url=f"{url}/token")
""",
        },
    ),
    GoldenCase(
        case_id="fp_longlink_rustfs_retry_inside_except_handler",
        kind="must_not_fire",
        language="python",
        detector="sibling_guard_asymmetry",
        expected_symbol="Client.service_account",
        cluster="python:sibling_guard_asymmetry",
        files={
            "api/utils/rustfs.py": """
class Error(Exception):
    pass

class Client:
    async def _request(self, method, path, payload):
        return (method, path, payload)

    async def service_account(self, payload):
        try:
            await self._request("PUT", "/admin/add", payload)
        except Error:
            await self._request("DELETE", "/admin/del", payload)
            await self._request("PUT", "/admin/add", payload)
        return True
""",
        },
    ),
    # ------------------------------------------------------------------
    # Sprint #7 Target #15 Independent Policy Controls (2026-12-12)
    # ------------------------------------------------------------------
    GoldenCase(
        case_id="fp_target15_declared_modifier_retained",
        kind="must_not_fire",
        language="solidity",
        detector="override_modifier_review",
        expected_symbol="NotePreview.record",
        reason_substring="onlyOwner",
        cluster="target15_policy_controls",
        files={
            "src/Policy.sol": """
pragma solidity ^0.8.20;
contract NotePolicy {
    address public owner;
    mapping(address => bool) public editors;
    event Note(uint256 label);
    modifier onlyOwner() { require(msg.sender == owner); _; }
    modifier onlyOperator() { require(editors[msg.sender]); _; }
    function record(uint256 label) public virtual onlyOwner { emit Note(label); }
}
contract NotePreview is NotePolicy {
    function record(uint256 label) public override onlyOwner {
        emit Note(label);
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="tp_target15_modifier_removed",
        kind="must_fire",
        language="solidity",
        detector="override_modifier_review",
        expected_symbol="NotePreview.record",
        reason_substring="onlyOwner",
        cluster="target15_policy_controls",
        files={
            "src/Policy.sol": """
pragma solidity ^0.8.20;
contract NotePolicy {
    address public owner;
    mapping(address => bool) public editors;
    event Note(uint256 label);
    modifier onlyOwner() { require(msg.sender == owner); _; }
    modifier onlyOperator() { require(editors[msg.sender]); _; }
    function record(uint256 label) public virtual onlyOwner { emit Note(label); }
}
contract NotePreview is NotePolicy {
    function record(uint256 label) public override {
        emit Note(label);
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="fp_target15_equivalent_inline",
        kind="must_not_fire",
        language="solidity",
        detector="override_modifier_review",
        expected_symbol="NotePreview.record",
        reason_substring="onlyOwner",
        cluster="target15_policy_controls",
        files={
            "src/Policy.sol": """
pragma solidity ^0.8.20;
contract NotePolicy {
    address public owner;
    mapping(address => bool) public editors;
    event Note(uint256 label);
    modifier onlyOwner() { require(msg.sender == owner); _; }
    modifier onlyOperator() { require(editors[msg.sender]); _; }
    function record(uint256 label) public virtual onlyOwner { emit Note(label); }
}
contract NotePreview is NotePolicy {
    function record(uint256 label) public override {
        require(msg.sender == owner);
        emit Note(label);
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="tp_target15_distinct_obligation_dropped",
        kind="must_fire",
        language="solidity",
        detector="override_modifier_review",
        expected_symbol="NotePreview.record",
        reason_substring="onlyOwner",
        cluster="target15_policy_controls",
        files={
            "src/Policy.sol": """
pragma solidity ^0.8.20;
contract NotePolicy {
    address public owner;
    mapping(address => bool) public editors;
    event Note(uint256 label);
    modifier onlyOwner() { require(msg.sender == owner); _; }
    modifier onlyOperator() { require(editors[msg.sender]); _; }
    function record(uint256 label) public virtual onlyOwner onlyOperator { emit Note(label); }
}
contract NotePreview is NotePolicy {
    function record(uint256 label) public override onlyOperator {
        emit Note(label);
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="tp_target15_conditional_label_check",
        kind="must_fire",
        language="solidity",
        detector="override_modifier_review",
        expected_symbol="NotePreview.record",
        reason_substring="onlyOwner",
        cluster="target15_policy_controls",
        files={
            "src/Policy.sol": """
pragma solidity ^0.8.20;
contract NotePolicy {
    address public owner;
    mapping(address => bool) public editors;
    event Note(uint256 label);
    modifier onlyOwner() { require(msg.sender == owner); _; }
    modifier onlyOperator() { require(editors[msg.sender]); _; }
    function record(uint256 label) public virtual onlyOwner { emit Note(label); }
}
contract NotePreview is NotePolicy {
    function record(uint256 label) public override {
        if (msg.sender != owner) { require(label < 12); }
        emit Note(label);
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="tp_target15_conditional_helper_label_check",
        kind="must_fire",
        language="solidity",
        detector="override_modifier_review",
        expected_symbol="NotePreview.record",
        reason_substring="onlyOwner",
        cluster="target15_policy_controls",
        files={
            "src/Policy.sol": """
pragma solidity ^0.8.20;
contract NotePolicy {
    address public owner;
    mapping(address => bool) public editors;
    event Note(uint256 label);
    modifier onlyOwner() { require(msg.sender == owner); _; }
    modifier onlyOperator() { require(editors[msg.sender]); _; }
    function record(uint256 label) public virtual onlyOwner { emit Note(label); }
}
contract NotePreview is NotePolicy {
    function validateLabel(uint256 label) internal pure { require(label < 12); }
    function record(uint256 label) public override {
        if (msg.sender != owner) { validateLabel(label); }
        emit Note(label);
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="tp_target15_sibling_name_control",
        kind="must_fire",
        language="solidity",
        detector="sibling_guard_asymmetry",
        expected_symbol="Palette.markRed",
        reason_substring="paletteSize",
        cluster="target15_policy_controls",
        files={
            "src/Palette.sol": """
pragma solidity ^0.8.20;
contract Palette {
    mapping(uint256 => uint256) public marks;
    function paletteSize() internal pure returns (uint256) { return 12; }
    function markBlue(uint256 label) external {
        require(label < paletteSize());
        marks[label] = 1;
    }
    function markGreen(uint256 label) external {
        require(label < paletteSize());
        marks[label] = 2;
    }
    function markRed(uint256 label) external { marks[label] = 3; }
}
"""
        },
    ),
    GoldenCase(
        case_id="tp_target15_sibling_method_rename",
        kind="must_fire",
        language="solidity",
        detector="sibling_guard_asymmetry",
        expected_symbol="Palette.invalidateMark",
        reason_substring="paletteSize",
        cluster="target15_policy_controls",
        files={
            "src/Palette.sol": """
pragma solidity ^0.8.20;
contract Palette {
    mapping(uint256 => uint256) public marks;
    function paletteSize() internal pure returns (uint256) { return 12; }
    function markBlue(uint256 label) external {
        require(label < paletteSize());
        marks[label] = 1;
    }
    function markGreen(uint256 label) external {
        require(label < paletteSize());
        marks[label] = 2;
    }
    function invalidateMark(uint256 label) external { marks[label] = 3; }
}
"""
        },
    ),
    GoldenCase(
        case_id="tp_target15_sibling_parameter_rename",
        kind="must_fire",
        language="solidity",
        detector="sibling_guard_asymmetry",
        expected_symbol="Palette.markRed",
        reason_substring="paletteSize",
        cluster="target15_policy_controls",
        files={
            "src/Palette.sol": """
pragma solidity ^0.8.20;
contract Palette {
    mapping(uint256 => uint256) public marks;
    function paletteSize() internal pure returns (uint256) { return 12; }
    function markBlue(uint256 label) external {
        require(label < paletteSize());
        marks[label] = 1;
    }
    function markGreen(uint256 label) external {
        require(label < paletteSize());
        marks[label] = 2;
    }
    function markRed(uint256 slot) external { marks[slot] = 3; }
}
"""
        },
    ),
    # ------------------------------------------------------------------
    # Sprint #7 Target #14 Deprecation Comments & Upgradeable Slots (2026-12-12)
    # ------------------------------------------------------------------
    GoldenCase(
        case_id="fp_target14_multiline_deprecation_comment",
        kind="must_not_fire",
        language="solidity",
        detector="state_sink_review",
        expected_symbol="EIP712Compat._nameFallback",
        cluster="state_sink_review:other",
        files={
            "src/EIP712Compat.sol": """
pragma solidity ^0.8.20;
contract EIP712Compat {
    /*
       IMPORTANT: Deprecated
       Retained only for historical ABI/storage signature compatibility.
    */
    bytes32 private _nameFallback;
    uint256 private _liveCounter;
    function tick() external {
        _liveCounter = 1;
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="tp_target14_adjacent_active_dead_private_var",
        kind="must_fire",
        language="solidity",
        detector="state_sink_review",
        expected_symbol="EIP712Compat._liveCounter",
        cluster="positive_control",
        files={
            "src/EIP712Compat.sol": """
pragma solidity ^0.8.20;
contract EIP712Compat {
    /*
       IMPORTANT: Deprecated
       Retained only for historical ABI/storage signature compatibility.
    */
    bytes32 private _nameFallback;
    uint256 private _liveCounter;
    function tick() external {
        _liveCounter = 1;
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="fp_target14_upgradeable_untouched_legacy_slot",
        kind="must_not_fire",
        language="solidity",
        detector="state_sink_review",
        expected_symbol="AgentFactoryV7._minter",
        cluster="state_sink_review:other",
        files={
            "src/AgentFactoryV7.sol": """
pragma solidity ^0.8.20;
abstract contract Initializable {
    function _disableInitializers() internal {}
}
contract AgentFactoryV7 is Initializable {
    // Unused
    address private _minter;
    uint256 private _tokenMultiplier;
    uint256 private _writtenUnread;
    constructor() {
        _disableInitializers();
    }
    function setFee(uint256 v) external {
        _writtenUnread = v;
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="fp_target14_upgradeable_uncommented_untouched_slot",
        kind="must_not_fire",
        language="solidity",
        detector="state_sink_review",
        expected_symbol="AgentFactoryV7._tokenMultiplier",
        cluster="state_sink_review:other",
        files={
            "src/AgentFactoryV7.sol": """
pragma solidity ^0.8.20;
abstract contract Initializable {
    function _disableInitializers() internal {}
}
contract AgentFactoryV7 is Initializable {
    // Unused
    address private _minter;
    uint256 private _tokenMultiplier;
    uint256 private _writtenUnread;
    constructor() {
        _disableInitializers();
    }
    function setFee(uint256 v) external {
        _writtenUnread = v;
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="tp_target14_upgradeable_written_but_unread_slot",
        kind="must_fire",
        language="solidity",
        detector="state_sink_review",
        expected_symbol="AgentFactoryV7._writtenUnread",
        cluster="positive_control",
        files={
            "src/AgentFactoryV7.sol": """
pragma solidity ^0.8.20;
abstract contract Initializable {
    function _disableInitializers() internal {}
}
contract AgentFactoryV7 is Initializable {
    // Unused
    address private _minter;
    uint256 private _tokenMultiplier;
    uint256 private _writtenUnread;
    constructor() {
        _disableInitializers();
    }
    function setFee(uint256 v) external {
        _writtenUnread = v;
    }
}
"""
        },
    ),
    # ------------------------------------------------------------------
    # Sprint #8 (2026-12-21, v0.7.3) Must-Fire Positive Controls
    # ------------------------------------------------------------------
    GoldenCase(
        case_id="tp_sprint8_dynamiq_pgvector_keyword_retrieval",
        kind="must_fire",
        language="python",
        detector="delegating_wrapper_review",
        expected_symbol="PGVectorStore._keyword_retrieval",
        cluster="verified_tp",
        files={
            "dynamiq/pgvector.py": """
class PGVectorStore:
    def _convert_query_result_to_documents(self, records, content_key=None, embedding_key=None, include_embeddings=False):
        return (records, content_key, embedding_key, include_embeddings)

    def get_documents_by_id(self, ids, content_key=None, embedding_key=None, include_embeddings=False):
        return self._convert_query_result_to_documents(
            ids, content_key=content_key, embedding_key=embedding_key, include_embeddings=include_embeddings
        )

    def _keyword_retrieval(self, query, content_key=None, embedding_key=None, include_embeddings=False):
        return self._convert_query_result_to_documents(query, include_embeddings=include_embeddings)

    def _hybrid_retrieval(self, query, content_key="c", embedding_key="e"):
        return self._keyword_retrieval(query, content_key=content_key, embedding_key=embedding_key)
"""
        },
    ),
    GoldenCase(
        case_id="tp_sprint8_powertools_schema_validation_outbound",
        kind="must_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="SchemaValidationMiddleware.__init__",
        cluster="verified_tp",
        files={
            "aws_lambda_powertools/schema_validation.py": """
def validate(event, schema=None, formats=None):
    return (event, schema, formats)

class SchemaValidationMiddleware:
    def __init__(self, inbound_schema=None, outbound_schema=None, inbound_formats=None, outbound_formats=None):
        self.inbound_schema = inbound_schema
        self.outbound_schema = outbound_schema
        self.inbound_formats = inbound_formats
        self.outbound_formats = outbound_formats

    def handler(self, result):
        validate(event=result, schema=self.inbound_schema, formats=self.inbound_formats)
        if self.outbound_formats is not None:
            validate(event=result, schema=self.inbound_schema, formats=self.inbound_formats)
"""
        },
    ),
    GoldenCase(
        case_id="tp_sprint8_creatorhub_fetch_xhs_note_detail",
        kind="must_fire",
        language="python",
        detector="delegating_wrapper_review",
        expected_symbol="fetch_xhs_note_detail",
        cluster="verified_tp",
        files={
            "app/browser/xhs_fetcher.py": """
def _visible_page_scope(mgr, identity, keep_context, *, block_media: bool = False):
    return (mgr, identity, keep_context, block_media)

def fetch_xhs_note_detail(mgr, identity, keep_context=False, *, block_media: bool = True):
    return _visible_page_scope(mgr, identity, keep_context)
"""
        },
    ),
    GoldenCase(
        case_id="tp_sprint8_openfoodfacts_update_listener",
        kind="must_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="UpdateListener.__init__",
        cluster="verified_tp",
        files={
            "src/openfoodfacts/redis.py": """
def get_new_updates_multistream(client, product_updates_stream_name="product_updates", ocr_ready_stream_name="ocr_ready"):
    return (client, product_updates_stream_name, ocr_ready_stream_name)

class UpdateListener:
    def __init__(self, redis_client, product_updates_stream_name="product_updates", ocr_ready_stream_name="ocr_ready"):
        self.redis_client = redis_client
        self.product_updates_stream_name = product_updates_stream_name
        self.ocr_ready_stream_name = ocr_ready_stream_name

    def run(self):
        return get_new_updates_multistream(self.redis_client)
"""
        },
    ),
    GoldenCase(
        case_id="tp_sprint8_pyinfra_launchd_service_command",
        kind="must_fire",
        language="python",
        detector="delegating_wrapper_review",
        expected_symbol="service",
        cluster="verified_tp",
        files={
            "src/pyinfra/operations/launchd.py": """
def handle_service_control(host, name, statuses, formatter, running=True, command=None):
    return (host, name, statuses, formatter, running, command)

def service(host, name, running=True, command=None):
    return handle_service_control(host, name, None, "launchctl {1} {0}", running)
"""
        },
    ),
    GoldenCase(
        case_id="tp_sprint8_kcli_kazure_update_network",
        kind="must_fire",
        language="python",
        detector="delegating_wrapper_review",
        expected_symbol="Kazure.update_network",
        cluster="verified_tp",
        files={
            "kvirt/providers/azure/__init__.py": """
class Kazure:
    def create_network(self, name, cidr=None, nat=False, plan="kvirt"):
        return (name, cidr, nat, plan)

    def update_network(self, name, cidr=None, nat=False, plan="kvirt"):
        return self.create_network(name, cidr=cidr)
"""
        },
    ),
    # ------------------------------------------------------------------
    # Sprint #8 (2026-12-21, v0.7.3) Must-Not-Fire FP Controls
    # ------------------------------------------------------------------
    GoldenCase(
        case_id="fp_sprint8_kcli_sdk_leaf_ignoring_param",
        kind="must_not_fire",
        language="python",
        detector="delegating_wrapper_review",
        expected_symbol="Kazure.create_network_outer",
        cluster="unexercised_dead_param",
        files={
            "kvirt/providers/azure/__init__.py": """
class Kazure:
    def __init__(self, client):
        self.network_client = client

    def create_network(self, name, dhcp=True, domain=None):
        return self.network_client.virtual_networks.begin_create_or_update(name)

    def create_network_outer(self, name, dhcp=True, domain=None):
        return self.create_network(name)
"""
        },
    ),
    GoldenCase(
        case_id="fp_sprint8_beartype_unexercised_private_pkg_helper",
        kind="must_not_fire",
        language="python",
        detector="delegating_wrapper_review",
        expected_symbol="get_frame_name",
        cluster="unexercised_dead_param",
        files={
            "beartype/_util/func/frame.py": """
def _inner(frame, exception_cls=ValueError, exception_prefix=""):
    return (frame, exception_cls, exception_prefix)

def get_frame_name(frame, exception_cls=ValueError, exception_prefix=""):
    return _inner(frame)
""",
            "beartype/_util/a.py": "X = 1\n",
            "beartype/_util/b.py": "Y = 2\n",
            "beartype/_util/c.py": "Z = 3\n",
            "beartype/_util/d.py": "W = 4\n",
        },
    ),
    GoldenCase(
        case_id="fp_sprint8_gpt_register_del_param",
        kind="must_not_fire",
        language="python",
        detector="delegating_wrapper_review",
        expected_symbol="send_gmail_message",
        cluster="intentional_policy_wrapper",
        files={
            "sms_tool/providers/mailbox_gmail.py": """
def _post_gmail(token, payload, proxy=None):
    return (token, payload, proxy)

def send_gmail_message(token, payload, proxy=None):
    del proxy
    return _post_gmail(token, payload)
"""
        },
    ),
    GoldenCase(
        case_id="fp_sprint8_creatorhub_missing_param_fallback_guard",
        kind="must_not_fire",
        language="python",
        detector="delegating_wrapper_review",
        expected_symbol="collect_comments",
        cluster="intentional_policy_wrapper",
        files={
            "app/channels.py": """
def fetch_feed_detail(oid, object_nonce_id=""):
    return (oid, object_nonce_id)

def collect_comments(oid, object_nonce_id=""):
    if not oid or not object_nonce_id:
        return fetch_feed_detail(oid)
    return (oid, object_nonce_id)
"""
        },
    ),
    GoldenCase(
        case_id="fp_sprint8_powertools_cross_file_dunder_dict",
        kind="must_not_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="LambdaContextModel.__init__",
        cluster="dynamic_read_or_reflection",
        files={
            "pkg/context.py": """
def _emit(function_memory_size=128):
    return function_memory_size

class LambdaContextModel:
    def __init__(self, function_memory_size=128, function_arn=""):
        self.function_memory_size = function_memory_size
        self.function_arn = function_arn
    def info(self):
        return _emit(function_memory_size=self.function_memory_size)
""",
            "pkg/logger.py": """
from pkg.context import LambdaContextModel

def inject(ctx: LambdaContextModel):
    return dict(**ctx.__dict__)
""",
        },
    ),
    GoldenCase(
        case_id="fp_sprint8_ffmpeg_pure_data_export_container",
        kind="must_not_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="MetricsData.__init__",
        cluster="unexercised_dead_param",
        files={
            "pkg/metrics.py": """
def _helper(input_file_ref="", input_file_dist=""):
    return (input_file_ref, input_file_dist)

class MetricsData:
    def __init__(self, input_file_ref="", input_file_dist=""):
        self.input_file_ref = input_file_ref
        self.input_file_dist = input_file_dist
    def to_dict(self):
        return {"dist": self.input_file_dist}
""",
        },
    ),
    GoldenCase(
        case_id="fp_sprint8_overlock_dead_unreferenced_class",
        kind="must_not_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="AlignResize.__init__",
        cluster="unexercised_dead_param",
        files={
            "pkg/ade20k.py": """
class AlignResize:
    def __init__(self, size=512, interpolation="bilinear"):
        self.size = size
        self.interpolation = interpolation
    def apply(self):
        return self.size
""",
            "pkg/a.py": "A = 1\n",
            "pkg/b.py": "B = 2\n",
            "pkg/c.py": "C = 3\n",
            "pkg/d.py": "D = 4\n",
        },
    ),
    GoldenCase(
        case_id="fp_sprint8_repobrain_parts_append_in_memory",
        kind="must_not_fire",
        language="python",
        detector="sibling_guard_asymmetry",
        expected_symbol="build_ctx",
        cluster="other",
        files={
            "pkg/ctx.py": """
async def build_ctx(parts, path):
    try:
        parts.append(path.read_text())
    except OSError:
        pass
    await path.sync()
    parts.append("done")
    return parts
"""
        },
    ),
    GoldenCase(
        case_id="fp_sprint8_authlib_jwks_single_retry_tail",
        kind="must_not_fire",
        language="python",
        detector="sibling_guard_asymmetry",
        expected_symbol="parse_token",
        cluster="other",
        files={
            "pkg/openid.py": """
async def parse_token(jwt, client, token):
    try:
        return jwt.decode(token)
    except ValueError:
        await client.fetch_jwk_set(force=True)
    return jwt.decode(token)
"""
        },
    ),
    GoldenCase(
        case_id="fp_sprint8_graphprotocol_user_balances_self_scoped",
        kind="must_not_fire",
        language="solidity",
        detector="sibling_guard_asymmetry",
        expected_symbol="Billing.remove",
        cluster="alt_auth_barrier",
        files={
            "src/Billing.sol": """
pragma solidity ^0.8.28;
contract Billing {
    address public owner;
    mapping(address => uint256) public userBalances;

    function adminAdd(address user, uint256 amt) external {
        require(msg.sender == owner, "no");
        userBalances[user] += amt;
    }
    function adminSet(address user, uint256 amt) external {
        require(msg.sender == owner, "no");
        userBalances[user] = amt;
    }
    function remove(uint256 amt) external {
        userBalances[msg.sender] -= amt;
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="fp_sprint8_eigenlayer_sender_alias_and_mark_matured",
        kind="must_not_fire",
        language="solidity",
        detector="sibling_guard_asymmetry",
        expected_symbol="Rewards.setClaimerFor",
        cluster="alt_auth_barrier",
        files={
            "src/Rewards.sol": """
pragma solidity ^0.8.28;
contract Rewards {
    address public admin;
    mapping(address => address) public claimerOf;

    function _setClaimer(address earner, address claimer) internal {
        claimerOf[earner] = claimer;
    }
    function setClaimerForAdmin(address earner, address claimer) external {
        require(msg.sender == admin, "no");
        _setClaimer(earner, claimer);
    }
    function setClaimerForBatch(address earner, address claimer) external {
        require(msg.sender == admin, "no");
        _setClaimer(earner, claimer);
    }
    function setClaimerFor(address claimer) external {
        address earner = msg.sender;
        _setClaimer(earner, claimer);
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="fp_sprint8_eigenlayer_mark_matured_time_liveness",
        kind="must_not_fire",
        language="solidity",
        detector="sibling_guard_asymmetry",
        expected_symbol="Vault.markMatured",
        cluster="alt_auth_barrier",
        files={
            "src/Vault.sol": """
pragma solidity ^0.8.28;
contract Vault {
    address public admin;
    uint256 public unlockAt;
    bool public matured;

    function setUnlock(uint256 ts) external {
        require(msg.sender == admin, "no");
        unlockAt = ts;
        matured = false;
    }
    function forceMature() external {
        require(msg.sender == admin, "no");
        matured = true;
    }
    function markMatured() external {
        require(block.timestamp >= unlockAt, "early");
        matured = true;
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="fp_sprint8_across_permit2_witness_auth",
        kind="must_not_fire",
        language="solidity",
        detector="sibling_guard_asymmetry",
        expected_symbol="Periphery.depositWithPermit2",
        cluster="alt_auth_barrier",
        files={
            "src/Periphery.sol": """
pragma solidity ^0.8.28;
interface IPermit2 {
    function permitWitnessTransferFrom(address token, uint256 amt, address to) external;
}
contract Periphery {
    address public owner;
    IPermit2 public permit2;
    uint256 public total;

    function adminDeposit(uint256 amt) external {
        require(msg.sender == owner, "no");
        total += amt;
    }
    function adminAdjust(uint256 amt) external {
        require(msg.sender == owner, "no");
        total = amt;
    }
    function depositWithPermit2(address token, uint256 amt, address to) external {
        permit2.permitWitnessTransferFrom(token, amt, to);
        total += amt;
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="fp_sprint8_flap_staticcall_no_reentrancy",
        kind="must_not_fire",
        language="solidity",
        detector="sibling_guard_asymmetry",
        expected_symbol="Vault.readOnlySync",
        cluster="other",
        files={
            "src/Vault.sol": """
pragma solidity ^0.8.28;
contract Vault {
    uint256 private _status;
    uint256 public lastVal;
    modifier nonReentrant() {
        require(_status == 0, "reent");
        _status = 1;
        _;
        _status = 0;
    }
    function a(address t) external nonReentrant {
        (bool ok,) = t.call("");
        require(ok);
        lastVal = 1;
    }
    function b(address t) external nonReentrant {
        (bool ok,) = t.call("");
        require(ok);
        lastVal = 2;
    }
    function readOnlySync(address t) external {
        (bool ok, bytes memory d) = t.staticcall("");
        require(ok);
        lastVal = d.length;
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="fp_sprint8_solady_ext_wake_weird_excluded",
        kind="must_not_fire",
        language="solidity",
        detector="sibling_guard_asymmetry",
        expected_symbol="ProxiedToken.mint",
        cluster="other",
        files={
            "ext/wake/weird/Proxied.sol": """
pragma solidity ^0.8.28;
contract ProxiedToken {
    address public owner;
    uint256 public supply;
    function burn(uint256 amt) external {
        require(msg.sender == owner, "no");
        supply -= amt;
    }
    function burnAll() external {
        require(msg.sender == owner, "no");
        supply = 0;
    }
    function mint(uint256 amt) external {
        supply += amt;
    }
}
"""
        },
    ),
    GoldenCase(
        case_id="fp_sprint8_aave_execute_sync_rates_exempt",
        kind="must_not_fire",
        language="solidity",
        detector="sibling_guard_asymmetry",
        expected_symbol="PoolLogic.executeSyncRatesState",
        cluster="intentional_state_sync_deferral",
        files={
            "src/PoolLogic.sol": """
pragma solidity ^0.8.28;
contract PoolLogic {
    uint256 public totalSupply;
    uint256 public rate;
    function _updateState() internal { rate += 1; }
    function executeSupply(uint256 amt) external {
        _updateState();
        totalSupply += amt;
    }
    function executeWithdraw(uint256 amt) external {
        _updateState();
        totalSupply -= amt;
    }
    function executeSyncRatesState(uint256 amt) external {
        totalSupply = amt;
    }
}
"""
        },
    ),
    # ------------------------------------------------------------------
    # v0.7.4 Cold-Audit Recall Controls (private self._<p> + unread params)
    # ------------------------------------------------------------------
    GoldenCase(
        case_id="tp_v074_private_dead_store_exported_class",
        kind="must_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="InvocationAdapter.__init__",
        reason_substring="self._probe_timeout",
        cluster="private_dead_store",
        files={
            "pkg/adapter.py": """
class InvocationAdapter:
    def __init__(self, endpoint, *, probe_timeout=2.0):
        self._endpoint = endpoint
        self._probe_timeout = probe_timeout

    def probe(self):
        return self._endpoint

__all__ = ["InvocationAdapter"]
""",
            "pkg/a.py": "A = 1\n",
            "pkg/b.py": "B = 2\n",
            "pkg/c.py": "C = 3\n",
            "pkg/d.py": "D = 4\n",
        },
    ),
    GoldenCase(
        case_id="tp_v074_private_dead_store_logging_only_guard",
        kind="must_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="PluginLoader.__init__",
        reason_substring="self._validator",
        cluster="private_dead_store",
        files={
            "pkg/loader.py": """
import logging
logger = logging.getLogger(__name__)

class PluginLoader:
    def __init__(self, registry, validator=None):
        self._registry = registry
        self._validator = validator
        if validator is not None:
            logger.debug("Validator provided")

    def load(self):
        return self._registry
""",
            "pkg/main.py": """
from pkg.loader import PluginLoader

def run(reg):
    return PluginLoader(reg).load()
""",
        },
    ),
    GoldenCase(
        case_id="tp_v074_private_dead_store_factory_corroborated",
        kind="must_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="ResultApplier.__init__",
        reason_substring="self._event_hook",
        cluster="private_dead_store",
        files={
            "pkg/applier.py": """
class ResultApplier:
    def __init__(self, router, event_hook=None):
        self._router = router
        self._event_hook = event_hook

    def apply(self, event):
        return self._router(event)

def build_applier(router, event_hook=None):
    return ResultApplier(router=router, event_hook=event_hook)
""",
        },
    ),
    GoldenCase(
        case_id="tp_v074_required_kwonly_forwarding_drop",
        kind="must_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="LocalDispatcher._dispatch_local",
        reason_substring="timeout_seconds",
        cluster="required_kwonly_forwarding_drop",
        files={
            "pkg/dispatcher.py": """
class LocalDispatcher:
    def dispatch(self, topic, payload, cid, name, requester, timeout_seconds):
        return self._dispatch_local(
            topic=topic,
            payload=payload,
            cid=cid,
            name=name,
            requester=requester,
            timeout_seconds=timeout_seconds,
        )

    def _dispatch_local(self, *, topic, payload, cid, name, requester, timeout_seconds):
        return self._round_trip(topic=topic, payload=payload, cid=cid, name=name)

    def _round_trip(self, *, topic, payload, cid, name):
        return (topic, payload, cid, name, 0.5)
""",
        },
    ),
    GoldenCase(
        case_id="tp_v074_concrete_unread_optional_subprocess_env",
        kind="must_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="_exec_script",
        reason_substring="env_override",
        cluster="unread_optional_param",
        files={
            "pkg/runner.py": """
import subprocess, sys

def _exec_script(script_path, extra_args, env_override=None):
    cmd = [sys.executable, str(script_path), *extra_args]
    proc = subprocess.run(cmd, capture_output=True)
    return proc.returncode == 0
""",
        },
    ),
    GoldenCase(
        case_id="tp_v074_private_method_unread_optional_caller_passed",
        kind="must_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="VaultReader._read_secret",
        reason_substring="logical_name",
        cluster="unread_optional_param",
        files={
            "pkg/reader.py": """
class VaultReader:
    def __init__(self, backend):
        self._backend = backend

    def _read_secret(self, path, logical_name=""):
        return self._backend.fetch(path)

def resolve(reader, key):
    return reader._read_secret(key, logical_name="db_pass")
""",
        },
    ),
    GoldenCase(
        case_id="tp_v074_standalone_validator_unread_field_name",
        kind="must_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="check_semver",
        reason_substring="field_name",
        cluster="unread_optional_param",
        files={
            "pkg/semver.py": """
import re
_PAT = re.compile(r"^\\d+\\.\\d+\\.\\d+$")

def check_semver(value, field_name="version"):
    if not _PAT.match(value):
        raise ValueError(f"Invalid semantic version {value!r}")
    return value
""",
        },
    ),
    GoldenCase(
        case_id="fp_v074_private_store_real_secondary_sink",
        kind="must_not_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="GatewayDelivery.__init__",
        cluster="private_store_secondary_sink",
        files={
            "pkg/gateway.py": """
class GatewayDelivery:
    def __init__(self, local_consumer, cloud_consumer):
        self._local_consumer = local_consumer
        self._cloud_consumer = cloud_consumer
        self._sources = {"outbound": local_consumer, "inbound": cloud_consumer}

    def sources(self):
        return self._sources
""",
        },
    ),
    GoldenCase(
        case_id="fp_v074_private_store_helper_sink",
        kind="must_not_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="Wiring.__init__",
        cluster="private_store_secondary_sink",
        files={
            "pkg/wiring.py": """
class Wiring:
    def __init__(self, app_name):
        self._app_name = app_name
        self._init_breaker(service_name=f"svc.{app_name}")

    def _init_breaker(self, service_name):
        self._service_name = service_name

    def name(self):
        return self._service_name
""",
        },
    ),
    GoldenCase(
        case_id="fp_v074_private_store_literal_getattr",
        kind="must_not_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="HostProcess.__init__",
        cluster="dynamic_read_or_reflection",
        files={
            "pkg/host.py": """
class HostProcess:
    def __init__(self, wiring_inputs):
        self._wiring_inputs = wiring_inputs

    def debug_inputs(self):
        return getattr(self, "_wiring_inputs", None)
""",
        },
    ),
    GoldenCase(
        case_id="fp_v074_click_command_options_unread",
        kind="must_not_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="cli_run",
        cluster="framework_callback",
        files={
            "pkg/cli.py": """
import click

def execute(prompt, lane, timeout):
    return (prompt, lane, timeout)

@click.command("run")
@click.option("--detach", is_flag=True, default=False)
@click.option("--read-run", default=None)
def cli_run(prompt, lane, timeout, detach=False, read_run=None):
    return execute(prompt=prompt, lane=lane, timeout=timeout)
""",
        },
    ),
    GoldenCase(
        case_id="fp_v074_structural_protocol_close_parity",
        kind="must_not_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="EnvStore.close",
        cluster="interface_parity_param",
        files={
            "pkg/proto.py": """
from typing import Protocol

class Closable(Protocol):
    def close(self, timeout_seconds=30.0): ...
""",
            "pkg/store.py": """
class EnvStore:
    def close(self, timeout_seconds=30.0):
        self.closed = True
        return self.closed
""",
        },
    ),
    GoldenCase(
        case_id="fp_v074_constant_return_logging_gate",
        kind="must_not_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="RefusingGate.allow",
        cluster="noop_constant_body",
        files={
            "pkg/gate.py": """
import logging
logger = logging.getLogger(__name__)

class RefusingGate:
    def __init__(self, reason):
        self._reason = reason

    def allow(self, actor, observed_last=None):
        logger.error("refused %s: %s", actor, self._reason)
        return False
""",
        },
    ),
    GoldenCase(
        case_id="fp_v074_docstring_reserved_for_future_use",
        kind="must_not_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="validate_cfg",
        cluster="documented_reserved",
        files={
            "pkg/cfg.py": """
def validate_cfg(cfg, contract_path=None):
    \"\"\"Validate runtime config.

    Args:
        cfg: Config dict.
        contract_path: Optional path. Reserved for future use.
    \"\"\"
    if not cfg:
        raise ValueError("empty")
    return True
""",
        },
    ),
    GoldenCase(
        case_id="fp_v074_subclass_mixin_handler_parity",
        kind="must_not_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="McpHandler._handle_list",
        cluster="interface_parity_param",
        files={
            "pkg/handler.py": """
class BaseMixin:
    pass

class McpHandler(BaseMixin):
    def _handle_list(self, cid, req_id, *, payload=None):
        return (cid, req_id, self._build(cid=cid, req_id=req_id))

    def _build(self, cid, req_id):
        return (cid, req_id)
""",
        },
    ),
    # ------------------------------------------------------------------
    # v0.7.5 Unseen-Repo Calibration, Docstring & Stand-In Controls
    # ------------------------------------------------------------------
    GoldenCase(
        case_id="tp_v075_omnibase_core_unread_verify_param",
        kind="must_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="EnvelopeVerifier.verify_signatures",
        reason_substring="trusted_nodes",
        cluster="unread_optional_param",
        files={
            "pkg/envelope.py": """
class EnvelopeVerifier:
    def verify_signatures(self, envelope, trusted_nodes=None):
        if not envelope:
            raise ValueError("missing envelope")
        return True
""",
        },
    ),
    GoldenCase(
        case_id="tp_v075_omnibase_core_private_init_effect_recorder",
        kind="must_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="ReplayEnforcer.__init__",
        reason_substring="self._effect_recorder",
        cluster="private_dead_store",
        files={
            "pkg/enforcer.py": """
class ReplayEnforcer:
    def __init__(self, policy, effect_recorder=None):
        self._policy = policy
        self._effect_recorder = effect_recorder

    def check(self):
        return self._policy

__all__ = ["ReplayEnforcer"]
""",
            "pkg/a.py": "A = 1\n",
            "pkg/b.py": "B = 2\n",
            "pkg/c.py": "C = 3\n",
            "pkg/d.py": "D = 4\n",
        },
    ),
    GoldenCase(
        case_id="fp_v075_docstring_caller_applies_param",
        kind="must_not_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="EffectRunner._execute_operation",
        cluster="documented_caller_handled",
        files={
            "pkg/effect.py": """
class EffectRunner:
    def _execute_operation(self, op, operation_config=None):
        \"\"\"Run an effect operation.

        Args:
            op: The operation to execute.
            operation_config: Retry policy; applied by the caller.
        \"\"\"
        return op()
""",
        },
    ),
    GoldenCase(
        case_id="fp_v075_recorded_replay_client_standin",
        kind="must_not_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="RecordedReplayTransport.post",
        cluster="test_standin_parity",
        files={
            "pkg/transport.py": """
class RecordedReplayTransport:
    def post(self, url, headers=None, timeout=30.0):
        return {"url": url, "status": 200}
""",
            "pkg/other_client.py": """
def send_http(client, url):
    return client.post(url, headers={"X-Test": "1"}, timeout=5.0)
""",
        },
    ),
    GoldenCase(
        case_id="fp_v075_docstring_test_standin_class",
        kind="must_not_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="FakeHttpBridge.fetch",
        cluster="test_standin_parity",
        files={
            "pkg/bridge.py": """
class FakeHttpBridge:
    \"\"\"Test stand-in for HTTP client calls.\"\"\"

    def fetch(self, url, timeout=10.0):
        return {"url": url, "ok": True}
""",
        },
    ),
    # ------------------------------------------------------------------
    # v0.7.6 Diff Recall, Precision Cleanups & Stand-In Functions
    # ------------------------------------------------------------------
    GoldenCase(
        case_id="tp_v076_main_argv_drops_parse_args",
        kind="must_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="main",
        reason_substring="argv",
        cluster="unread_optional_param",
        files={
            "pkg/cli_entry.py": """
import argparse

def main(argv=None):
    parser = argparse.ArgumentParser()
    args = parser.parse_args()
    return args
""",
        },
    ),
    GoldenCase(
        case_id="fp_v076_zero_arg_main_argv",
        kind="must_not_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="main",
        cluster="cli_entry_point",
        files={
            "pkg/job_entry.py": """
def run_job():
    return 0

def main(argv=None):
    return run_job()
""",
        },
    ),
    GoldenCase(
        case_id="fp_v076_execute_operation_caller_owned_docstring",
        kind="must_not_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="MixinEffectRunner._execute_operation",
        cluster="documented_caller_handled",
        files={
            "pkg/effect_exec.py": """
class MixinEffectRunner:
    async def _execute_operation(self, ctx, input_data, operation_config=None):
        \"\"\"Execute single operation.

        Response Handling (Caller-Owned Utility - Not Auto-Applied):
            The operation_config may contain response_handling rules.

        Args:
            ctx: Resolved context.
            input_data: Effect input.
            operation_config: Optional typed operation configuration containing
                response_handling, retry_policy, circuit_breaker, and other
                per-operation settings. NOTE: This config is NOT passed to handlers
                and response_handling is NOT automatically applied.
        \"\"\"
        return (ctx, input_data)
""",
        },
    ),
    GoldenCase(
        case_id="fp_v076_read_ledger_kept_for_callers_docstring",
        kind="must_not_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="read_ledger",
        cluster="documented_reserved",
        files={
            "pkg/ledger_reader.py": """
def read_ledger(window_days, plugin_root=None):
    \"\"\"Load rows for the requested window.

    ``plugin_root`` is kept for the callers that still pass it; no ledger reader runs from it.
    \"\"\"
    return (window_days, [])
""",
        },
    ),
    GoldenCase(
        case_id="fp_v076_resolve_grant_body_comment_retained",
        kind="must_not_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="resolve_grant",
        cluster="documented_reserved",
        files={
            "pkg/grant.py": """
def resolve_grant(entries, *, requested_by, evaluated_at=None):
    for entry in entries:
        # Dual-control removed: solo approval is NOT rejected here.
        # ``requested_by`` is retained on the signature for audit compatibility.
        if entry.get("active"):
            return (entry, evaluated_at)
    return None
""",
        },
    ),
    GoldenCase(
        case_id="fp_v076_singledispatch_in_memory_source",
        kind="must_not_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="_in_memory_source",
        cluster="test_standin_parity",
        files={
            "pkg/sources.py": """
from functools import singledispatch

@singledispatch
def build_report_source(settings, environ=None):
    raise TypeError(type(settings))

@build_report_source.register
def _in_memory_source(settings, environ=None):
    return {"settings": settings, "entries": ()}
""",
        },
    ),
    GoldenCase(
        case_id="fp_v076_build_inmemory_factory",
        kind="must_not_fire",
        language="python",
        detector="parameter_sink_review",
        expected_symbol="_build_inmemory",
        cluster="test_standin_parity",
        files={
            "pkg/factory.py": """
def _build_inmemory(overlay, *, root, environ, clock, store=None):
    return {"overlay": overlay, "root": root, "environ": environ, "clock": clock}
""",
        },
    ),
)


def evaluate_case(case: GoldenCase) -> dict[str, Any]:
    if case.language == "solidity":
        all_findings = audit_solidity_workspace(case.files)
    else:
        kwargs: dict[str, Any] = {"incomplete_coverage": case.incomplete_coverage}
        if (
            case.config_files is not None
            and "config_files" in inspect.signature(audit_workspace).parameters
        ):
            kwargs["config_files"] = case.config_files
        if (
            case.template_files is not None
            and "template_files" in inspect.signature(audit_workspace).parameters
        ):
            kwargs["template_files"] = case.template_files
        all_findings = audit_workspace(case.files, **kwargs)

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
            if case.case_id == "tp_wrapper_multi_callsite_dedupes_to_one":
                assert res["match_count"] == 1, f"Expected 1 deduplicated finding, got: {res}"


def test_must_not_fire_fp_regressions_are_suppressed():
    for case in GOLDEN_CASES:
        if case.kind == "must_not_fire":
            res = evaluate_case(case)
            assert res["passed"], f"False-positive regression still fired: {res}"


def test_layer2_confidence_tiering_and_caller_config_proof():
    from mipdelta.delta import rank_findings

    rave_case = next(c for c in GOLDEN_CASES if c.case_id == "tp_rave_audio_monitor_epochs")
    seq_case = next(c for c in GOLDEN_CASES if c.case_id == "tp_offlinerlkit_sequence_dataset")

    rave_hits = audit_workspace(rave_case.files, config_files=rave_case.config_files)
    seq_hits = audit_workspace(seq_case.files)

    assert len(rave_hits) == 1
    assert rave_hits[0].confidence == "high"
    ev_blob = " | ".join(rave_hits[0].evidence)
    assert "configured at rave/configs/v2_nopqmf.gin:4" in ev_blob
    assert "passed by caller at rave/train.py:5" in ev_blob

    assert len(seq_hits) == 1
    assert seq_hits[0].confidence == "candidate"

    # Rank high confidence ahead of uncorroborated candidate within the same detector/path tier
    ranked = rank_findings([seq_hits[0], rave_hits[0]])
    assert ranked[0].symbol == "RAVE.__init__"
    assert ranked[0].confidence == "high"


def test_layer4_cli_confidence_config_safety_and_coverage_badges(tmp_path, capsys):
    import json

    from mipdelta.cli import _load_config_files, main_cli

    (tmp_path / "rave").mkdir()
    (tmp_path / "rave" / "configs").mkdir()
    (tmp_path / "rave" / "model.py").write_text(
        "class RAVE:\n"
        "    def __init__(self, audio_monitor_epochs: int = 1, sr: int = 44100):\n"
        "        self.audio_val_buffer = []\n"
        "        self.audio_monitor_epochs = audio_monitor_epochs\n"
        "        self.sr = sr\n"
        "    def end(self):\n"
        "        return self.sr, self.audio_val_buffer\n",
        encoding="utf-8",
    )
    (tmp_path / "rave" / "train.py").write_text(
        "from rave.model import RAVE\n"
        "def run():\n"
        "    return RAVE(audio_monitor_epochs=10)\n",
        encoding="utf-8",
    )
    (tmp_path / "rave" / "configs" / "v2.gin").write_text(
        "rave.RAVE:\n    audio_monitor_epochs = 10\n",
        encoding="utf-8",
    )
    # Secret-like files must never be loaded by _load_config_files
    (tmp_path / ".env").write_text("API_TOKEN=should_never_load\n", encoding="utf-8")
    (tmp_path / "rave" / "configs" / "client_secret.json").write_text(
        '{"audio_monitor_epochs": 99}', encoding="utf-8"
    )

    loaded_cfg = _load_config_files(tmp_path)
    assert list(loaded_cfg.keys()) == ["rave/configs/v2.gin"]

    capsys.readouterr()
    rc = main_cli(["--root", str(tmp_path), "--audit-repo", "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["coverage"]["partial_snapshot"] is False
    assert payload["coverage"]["config_files_scanned"] == 1
    assert payload["coverage"]["badge"] == "Complete snapshot (2 files)"
    assert payload["findings"][0]["confidence"] == "high"
    assert any("rave/configs/v2.gin:2" in e for e in payload["findings"][0]["evidence"])

    # Introduce an unparsable Python file -> partial snapshot badge + dead-store abstention
    (tmp_path / "rave" / "broken.py").write_text("def broken(:\n", encoding="utf-8")
    capsys.readouterr()
    rc2 = main_cli(["--root", str(tmp_path), "--audit-repo", "--json"])
    assert rc2 == 0
    payload2 = json.loads(capsys.readouterr().out)
    assert payload2["coverage"]["partial_snapshot"] is True
    assert payload2["coverage"]["badge"] == "Partial snapshot (2/3 files)"
    assert payload2["findings"] == []


def test_sprint5_template_cli_loading_and_css_non_pollution(tmp_path, capsys):
    import json

    from mipdelta.cli import _load_template_files, main_cli

    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "templates").mkdir()
    (tmp_path / "app" / "views.py").write_text(
        "class Row:\n"
        "    def __init__(self, row_label=None, row_path=None, row_dead_param=None):\n"
        "        self.row_label = row_label\n"
        "        self.row_path = row_path\n"
        "        self.row_dead_param = row_dead_param\n"
        "    def render(self):\n"
        "        return self.row_path\n",
        encoding="utf-8",
    )
    (tmp_path / "app" / "templates" / "_table.html").write_text(
        "<style>.row_dead_param { color: red; }</style>\n"
        '<tr data-path="{{ row.row_path }}">{{ row.row_label }}</tr>\n',
        encoding="utf-8",
    )
    # Secret-named template files must never be loaded
    (tmp_path / "app" / "templates" / "secret_view.html").write_text(
        "{{ row.row_dead_param }}", encoding="utf-8"
    )

    loaded_tpls = _load_template_files(tmp_path)
    assert list(loaded_tpls.keys()) == ["app/templates/_table.html"]

    capsys.readouterr()
    rc = main_cli(["--root", str(tmp_path), "--audit-repo", "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["coverage"]["template_files_scanned"] == 1
    syms = [(f["detector"], f["symbol"], " | ".join(f["evidence"])) for f in payload["findings"]]
    assert not any("row_label" in ev for _, _, ev in syms)
    assert any(det == "parameter_sink_review" and sym == "Row.__init__" and "row_dead_param" in ev for det, sym, ev in syms)


def test_sprint5_positional_caller_corroboration_promotes_high_confidence():
    files = {
        "mavextra.py": (
            "def _distance_two(a, b, horizontal=True):\n"
            "    return (a, b, horizontal)\n"
            "def distance_two(a, b, horizontal=True):\n"
            "    return _distance_two(a, b)\n"
        ),
        "caller.py": (
            "from mavextra import distance_two\n"
            "def check(p1, p2):\n"
            "    return distance_two(p1, p2, False)\n"
        ),
    }
    hits = audit_workspace(files)
    assert len(hits) == 1
    assert hits[0].detector == "delegating_wrapper_review"
    assert hits[0].symbol == "distance_two"
    assert hits[0].confidence == "high"
    assert any("passed by caller at caller.py:3" in ev for ev in hits[0].evidence)


def test_sprint5_vendored_flattened_and_test_harness_exclusions():
    from mipdelta.delta import _is_test_path, is_vendored_path
    from mipdelta.solidity import _is_solidity_audit_excluded_path

    assert is_vendored_path("dependencies/@openzeppelin-contracts-5.7.0/ERC20Burnable.sol")
    assert is_vendored_path("py_modules/ruamel/yaml/dumper.py")
    assert _is_test_path("src/test-harness/SparkLiquidityLayerTests.sol")
    assert _is_test_path("lib/forge-std/Test.sol")
    assert not _is_test_path("src/Contest.sol")
    assert not _is_test_path("src/Attest.sol")
    assert _is_solidity_audit_excluded_path("deployments/solidity-flatten/UniversalProfile_flat.sol")
    assert _is_solidity_audit_excluded_path("src/test-harness/SparkLiquidityLayerTests.sol")
    assert not _is_solidity_audit_excluded_path("src/Contest.sol")


def test_sprint6_solidity_role_auth_and_lifecycle_precision():
    for cid in (
        "tp_solidity_both_only_admin_missing_nonreentrant",
        "fp_doppler_graduate_permissionless_lifecycle",
        "fp_doppler_locker_only_approved_migrator_vs_user_unlock",
        "fp_yieldnest_withdraw_asset_only_role_vs_allowance_siblings",
        "fp_yieldnest_mint_shares_hooks_only_no_asset_param",
    ):
        case = next(c for c in GOLDEN_CASES if c.case_id == cid)
        res = evaluate_case(case)
        assert res["passed"], f"Sprint 6 Solidity case failed: {res}"


def test_sprint6_python_unexercised_init_vs_dynamic_getattribute():
    for cid in (
        "tp_pyserde_to_pickle_skip_none",
        "fp_cosmos_dbt_dunder_getattribute_dynamic_flags",
        "fp_nutshell_openid_client_unexercised_optional_init_param",
    ):
        case = next(c for c in GOLDEN_CASES if c.case_id == cid)
        res = evaluate_case(case)
        assert res["passed"], f"Sprint 6 Python precision case failed: {res}"


def test_sprint6_python_sibling_guard_asymmetry_patterns():
    for cid in (
        "tp_longlink_orm_soft_delete_omission",
        "tp_longlink_post_await_uncaught_recheck",
        "tp_longlink_asgi_middleware_request_url_path",
        "fp_longlink_rustfs_retry_inside_except_handler",
    ):
        case = next(c for c in GOLDEN_CASES if c.case_id == cid)
        res = evaluate_case(case)
        assert res["passed"], f"Sprint 6 sibling guard case failed: {res}"


def test_sprint7_target15_policy_controls():
    for cid in (
        "fp_target15_declared_modifier_retained",
        "tp_target15_modifier_removed",
        "fp_target15_equivalent_inline",
        "tp_target15_distinct_obligation_dropped",
        "tp_target15_conditional_label_check",
        "tp_target15_conditional_helper_label_check",
        "tp_target15_sibling_name_control",
        "tp_target15_sibling_method_rename",
        "tp_target15_sibling_parameter_rename",
    ):
        case = next(c for c in GOLDEN_CASES if c.case_id == cid)
        res = evaluate_case(case)
        assert res["passed"], f"Sprint 7 Target 15 policy control failed: {res}"


def test_sprint7_target14_deprecation_and_upgradeable_slots():
    for cid in (
        "fp_target14_multiline_deprecation_comment",
        "tp_target14_adjacent_active_dead_private_var",
        "fp_target14_upgradeable_untouched_legacy_slot",
        "fp_target14_upgradeable_uncommented_untouched_slot",
        "tp_target14_upgradeable_written_but_unread_slot",
    ):
        case = next(c for c in GOLDEN_CASES if c.case_id == cid)
        res = evaluate_case(case)
        assert res["passed"], f"Sprint 7 Target 14 case failed: {res}"


def test_sprint8_python_and_solidity_precision_controls():
    sprint8_ids = [c.case_id for c in GOLDEN_CASES if "sprint8" in c.case_id]
    assert len(sprint8_ids) >= 20
    failures = []
    for cid in sprint8_ids:
        case = next(c for c in GOLDEN_CASES if c.case_id == cid)
        res = evaluate_case(case)
        if not res["passed"]:
            failures.append(res)
    assert not failures, f"Sprint 8 Golden Corpus failures: {failures}"


def test_track_r4_confidence_calibration_and_two_tier_audit_mode(tmp_path, capsys):
    from mipdelta.cli import main_cli
    from mipdelta.delta import confidence_tier_counts, filter_findings_by_confidence
    from mipdelta.solidity import audit_solidity_workspace
    from mipdelta.solidity_fork import analyze_solidity_fork_diff

    # Cold single-snapshot Solidity rules are calibrated to `candidate`, while vault_rounding stays `high`
    cold_sol = (
        "pragma solidity ^0.8.20;\n"
        "contract Vault {\n"
        "    uint256 private constant _DEAD = 1;\n"
        "    function convertToShares(uint256 a, uint256 s) external pure returns (uint256) {\n"
        "        return mulDiv(a, s, 1e18, Rounding.Ceil);\n"
        "    }\n"
        "    function previewDeposit(uint256 a, uint256 s) external pure returns (uint256) {\n"
        "        return mulDiv(a, s, 1e18, Rounding.Ceil);\n"
        "    }\n"
        "}\n"
    )
    sol_hits = audit_solidity_workspace({"Vault.sol": cold_sol})
    by_det = {f.detector: f for f in sol_hits}
    assert by_det["state_sink_review"].confidence == "candidate"
    assert by_det["vault_rounding_asymmetry"].confidence == "high"

    kept_high, filtered_out = filter_findings_by_confidence(sol_hits, "high")
    assert filtered_out == 1
    assert len(kept_high) == 2
    assert all(f.detector == "vault_rounding_asymmetry" and f.confidence == "high" for f in kept_high)
    assert confidence_tier_counts(sol_hits) == {"high": 2, "medium": 0, "candidate": 1, "low": 0}

    # Differential fork-diff findings remain `high`
    up = "pragma solidity ^0.8.20;\ncontract C { uint256 public total; modifier onlyOwner() { require(msg.sender == address(1)); _; } function sweep(uint256 a) external onlyOwner { total -= a; } }\n"
    fk = "pragma solidity ^0.8.20;\ncontract C { uint256 public total; modifier onlyOwner() { require(msg.sender == address(1)); _; } function sweep(uint256 a) external { total -= a; } }\n"
    fork_hits, _ = analyze_solidity_fork_diff({"C.sol": up}, {"C.sol": fk}, include_non_prod=True)
    assert fork_hits and all(f.confidence == "high" for f in fork_hits)

    # CLI --min-confidence high exits 1 when a high-confidence finding exists
    vpath = tmp_path / "Vault.sol"
    vpath.write_text(cold_sol, encoding="utf-8")
    capsys.readouterr()
    rc = main_cli(
        ["--audit-solidity", "--root", str(vpath), "--min-confidence", "high", "--fail-on-findings", "--json"]
    )
    assert rc == 1
    import json

    payload = json.loads(capsys.readouterr().out)
    assert payload["min_confidence"] == "high"
    assert payload["filtered_out_findings_count"] == 1
    assert len(payload["findings"]) == 2
    assert all(f["detector"] == "vault_rounding_asymmetry" for f in payload["findings"])


def test_sprint9_python_and_solidity_gap_controls():
    from mipdelta.delta import audit_workspace
    from mipdelta.solidity import audit_solidity_workspace

    # 1) Fixed-size private gap array suppressed while genuine dead private slot still fires
    sol_src = (
        "pragma solidity ^0.8.20;\n"
        "contract Upgradeable {\n"
        "    uint256[50] private __gap;\n"
        "    uint256[20] private reserved;\n"
        "    uint256 private _unusedPrivateSlot;\n"
        "    constructor(uint256 v) { _unusedPrivateSlot = v; }\n"
        "    function ping() external pure returns (uint256) { return 1; }\n"
        "}\n"
    )
    sol_hits = [f for f in audit_solidity_workspace({"Upgradeable.sol": sol_src}) if f.detector == "state_sink_review"]
    assert [f.symbol for f in sol_hits] == ["Upgradeable._unusedPrivateSlot"]

    # 2) @dsl_user_op keyword-only loc=None, ip=None suppressed while real dropped kwarg still fires
    py_mlir = {
        "ops.py": (
            "def _inner(coord, tensor, *, scale=1, loc=None, ip=None):\n"
            "    return (coord, tensor, scale, loc, ip)\n"
            "\n"
            "@dsl_user_op\n"
            "def domain_offset_aligned(coord, tensor, *, scale=1, loc=None, ip=None):\n"
            "    return _inner(coord, tensor)\n"
        )
    }
    mlir_hits = [
        f for f in audit_workspace(py_mlir) if f.detector == "delegating_wrapper_review"
    ]
    mlir_ev = "\n".join(" ".join(f.evidence) for f in mlir_hits)
    assert "parameter scale" in mlir_ev
    assert "parameter loc" not in mlir_ev
    assert "parameter ip" not in mlir_ev

    # 3) Generic 1-word domain stem (`bot_details` required param) suppressed on sibling_stem_read
    py_generic = {
        "bots.py": (
            "class ExternalBotHandler:\n"
            "    def __init__(self, bot_id, bot_details):\n"
            "        self.bot_id = bot_id\n"
            "        self.bot_details = bot_details\n"
            "    def ident(self):\n"
            "        return self.bot_id\n"
        )
    }
    gen_hits = [
        f for f in audit_workspace(py_generic) if f.detector == "parameter_sink_review"
    ]
    assert not any("bot_details" in " ".join(f.evidence) for f in gen_hits)


def test_sprint9_ten_file_helpers_do_not_require_filefacts_module_all():
    from mipdelta.delta import audit_workspace

    # >= 10 files exercises both _is_zero_caller_unexported_module_helper and
    # _is_orphaned_subpackage_file on FileFacts objects (which lack .module_all).
    files = {f"pkg/sub_{i}/mod_{i}.py": f"VALUE_{i} = {i}\n" for i in range(10)}
    files["pkg/orphan/worker.py"] = (
        "def _target(x, opt=1):\n"
        "    return (x, opt)\n"
        "\n"
        "def wrapper(x, opt=1):\n"
        "    return _target(x)\n"
        "\n"
        "class DeadHolder:\n"
        "    def __init__(self, x, widget_token=None):\n"
        "        self.x = x\n"
        "        self.widget_token = widget_token\n"
        "    def f(self):\n"
        "        return self.x\n"
    )
    files["pkg/orphan/caller.py"] = (
        "from pkg.orphan.worker import DeadHolder\n"
        "def use_holder(x):\n"
        "    return DeadHolder(x, widget_token='a').f()\n"
        "def helper(widget_token=None):\n"
        "    return widget_token\n"
    )
    hits = audit_workspace(files)
    assert isinstance(hits, list)


def test_sprint10_solidity_auth_blocks_exemptions_and_lens_rounding():
    from mipdelta.solidity import audit_solidity_workspace

    # (a) _onlyAdmin() / _requireAdmin() and delegated roleRegistry.onlyOracleOperations(msg.sender)
    # (b) unconditional bare `{ _beforeDeposit(asset); }` stack-too-deep scoping block
    # (c) privileged requiresAuth cancelUserWithdraws / refundDeposit under not_paused
    # (d) privileged stateless adapter wrap() and admin setTokenAdapter under reentrancy
    sol_files = {
        "src/AdminAndRoles.sol": (
            "pragma solidity ^0.8.20;\n"
            "interface IRoleRegistry { function onlyOracleOperations(address) external view; }\n"
            "interface IToken { function safeApprove(address, uint256) external; function safeTransfer(address, uint256) external; }\n"
            "contract AdminVault {\n"
            "    address public admin;\n"
            "    bool public isPaused;\n"
            "    uint256 public total;\n"
            "    uint256 private _locked;\n"
            "    IRoleRegistry public roleRegistry;\n"
            "    IToken public token;\n"
            "    modifier lock() { require(_locked == 0); _locked = 1; _; _locked = 0; }\n"
            "    modifier requiresAuth() { require(msg.sender == admin); _; }\n"
            "    modifier onlyOracleOperations() { roleRegistry.onlyOracleOperations(msg.sender); _; }\n"
            "    function _onlyAdmin() internal view { require(msg.sender == admin); }\n"
            "    function _requireAdmin() internal view { require(msg.sender == admin); }\n"
            "    function _beforeDeposit(uint256 a) internal view { if (isPaused) revert(); require(a > 0); }\n"
            "    function deposit(uint256 a) external lock { _beforeDeposit(a); total += a; token.safeTransfer(msg.sender, a); }\n"
            "    function depositWithPermit(uint256 a) external lock {\n"
            "        {\n"
            "            _beforeDeposit(a);\n"
            "        }\n"
            "        total += a;\n"
            "        token.safeTransfer(msg.sender, a);\n"
            "    }\n"
            "    function cancelUserWithdraws(uint256 a) external requiresAuth { total -= a; }\n"
            "    function refundDeposit(uint256 a) external requiresAuth { total -= a; }\n"
            "    function setTokenAdapter(address a, uint256 n) external { _onlyAdmin(); total = n; token.safeApprove(a, n); }\n"
            "    function setOracleCap(uint256 n) external { _requireAdmin(); total = n; token.safeApprove(admin, n); }\n"
            "    function pushOracle(uint256 n) external onlyOracleOperations { total = n; token.safeTransfer(admin, n); }\n"
            "}\n"
            "contract StatelessAdapter {\n"
            "    address public immutable alchemist;\n"
            "    IToken public immutable token;\n"
            "    uint256 private _lockState;\n"
            "    modifier lock() { require(_lockState == 0); _lockState = 1; _; _lockState = 0; }\n"
            "    modifier onlyAlchemist() { require(msg.sender == alchemist); _; }\n"
            "    function wrap(uint256 amt) external onlyAlchemist { token.safeTransfer(alchemist, amt); }\n"
            "    function unwrap(uint256 amt) external lock onlyAlchemist { token.safeTransfer(alchemist, amt); }\n"
            "    function unwrapBatch(uint256 amt) external lock onlyAlchemist { token.safeTransfer(alchemist, amt); }\n"
            "}\n"
        ),
        "src/helper/ArcticArchitectureLens.sol": (
            "pragma solidity ^0.8.20;\n"
            "contract ArcticArchitectureLens {\n"
            "    function previewWithdraw(address token, address user, uint256 shares) external view returns (uint256) {\n"
            "        return shares.mulDivDown(1, 2);\n"
            "    }\n"
            "    function previewRedeem(address token, address user, uint256 shares) external view returns (uint256) {\n"
            "        return shares.mulDivDown(1, 2);\n"
            "    }\n"
            "}\n"
        ),
        "src/BadVault.sol": (
            "pragma solidity ^0.8.20;\n"
            "contract BadVault {\n"
            "    function previewWithdraw(uint256 assets) external view returns (uint256) {\n"
            "        return assets.mulDivDown(1, 2);\n"
            "    }\n"
            "    function previewDeposit(uint256 assets) external view returns (uint256) {\n"
            "        return assets.mulDivDown(1, 2);\n"
            "    }\n"
            "}\n"
        ),
    }
    hits = audit_solidity_workspace(sol_files)
    sga = {(f.symbol, " ".join(f.evidence)) for f in hits if f.detector == "sibling_guard_asymmetry"}
    assert not any(sym == "AdminVault.depositWithPermit" and "not_paused" not in ev and "paused" in ev.lower() for sym, ev in sga), sga
    assert not any(sym == "AdminVault.cancelUserWithdraws" and "paused" in ev.lower() for sym, ev in sga), sga
    assert not any(sym == "AdminVault.refundDeposit" and "paused" in ev.lower() for sym, ev in sga), sga
    assert not any(sym == "AdminVault.setTokenAdapter" and "lock" in ev.lower() for sym, ev in sga), sga
    assert not any(sym == "AdminVault.setOracleCap" and "lock" in ev.lower() for sym, ev in sga), sga
    assert not any(sym == "AdminVault.pushOracle" and "lock" in ev.lower() for sym, ev in sga), sga
    assert not any(sym == "StatelessAdapter.wrap" and "lock" in ev.lower() for sym, ev in sga), sga

    vra = [f.symbol for f in hits if f.detector == "vault_rounding_asymmetry"]
    assert "ArcticArchitectureLens.previewWithdraw" not in vra, vra
    assert "BadVault.previewWithdraw" in vra, vra


def test_sprint10_python_init_deferred_forwarding_suppressed_real_drop_kept():
    from mipdelta.delta import audit_workspace

    files = {
        "click_compat.py": (
            "def open_stream(filename, mode='r', encoding=None, errors='strict', atomic=False):\n"
            "    if filename == '-':\n"
            "        return None\n"
            "    return (filename, mode, encoding, errors, atomic)\n"
        ),
        "click_utils.py": (
            "from click_compat import open_stream\n"
            "class LazyFile:\n"
            "    def __init__(self, filename, mode='r', encoding=None, errors='strict', atomic=False):\n"
            "        self.name = filename\n"
            "        self.mode = mode\n"
            "        self.encoding = encoding\n"
            "        self.errors = errors\n"
            "        self.atomic = atomic\n"
            "        if self.name == '-':\n"
            "            self._f = open_stream(filename, mode, encoding, errors)\n"
            "    def open(self):\n"
            "        return open_stream(self.name, self.mode, self.encoding, self.errors, atomic=self.atomic)\n"
            "class BrokenLazyFile:\n"
            "    def __init__(self, filename, mode='r', encoding=None, errors='strict', atomic=False):\n"
            "        self.name = filename\n"
            "        self.mode = mode\n"
            "        self.encoding = encoding\n"
            "        self.errors = errors\n"
            "        self.atomic = atomic\n"
            "        self._f = open_stream(filename, mode, encoding, errors)\n"
            "    def open(self):\n"
            "        return self._f\n"
        ),
    }
    hits = [f for f in audit_workspace(files) if f.detector == "delegating_wrapper_review"]
    assert not any(f.symbol == "LazyFile.__init__" and "atomic" in " ".join(f.evidence) for f in hits), hits
    assert any(f.symbol == "BrokenLazyFile.__init__" and "atomic" in " ".join(f.evidence) for f in hits), hits


def test_v074_private_dead_store_and_cold_unread_params():
    v074_cases = [c for c in GOLDEN_CASES if "v074" in c.case_id]
    assert len(v074_cases) == 15
    failures = []
    for case in v074_cases:
        res = evaluate_case(case)
        if not res["passed"]:
            failures.append(res)
    assert not failures, f"v0.7.4 golden cases failed: {failures}"

    # Verify high-confidence promotion on caller/factory-corroborated findings.
    for cid in (
        "tp_v074_private_dead_store_factory_corroborated",
        "tp_v074_required_kwonly_forwarding_drop",
        "tp_v074_private_method_unread_optional_caller_passed",
    ):
        case = next(c for c in GOLDEN_CASES if c.case_id == cid)
        hits = [
            f
            for f in audit_workspace(case.files)
            if f.detector == case.detector
            and f.symbol == case.expected_symbol
            and case.reason_substring in " ".join(f.evidence)
        ]
        assert hits and hits[0].confidence == "high", (cid, hits)

    # Verify incomplete_coverage=True suppresses private self._<p> dead stores
    # while keeping local unread-param detection active.
    exported = next(c for c in GOLDEN_CASES if c.case_id == "tp_v074_private_dead_store_exported_class")
    assert not any(
        f.symbol == "InvocationAdapter.__init__"
        for f in audit_workspace(exported.files, incomplete_coverage=True)
    )
    semver = next(c for c in GOLDEN_CASES if c.case_id == "tp_v074_standalone_validator_unread_field_name")
    assert any(
        f.symbol == "check_semver"
        for f in audit_workspace(semver.files, incomplete_coverage=True)
    )


def test_v075_pr_diff_catches_new_function_and_private_self_store_only_on_pr_changes(tmp_path, capsys):
    import json
    import subprocess

    from mipdelta import cli

    repo = tmp_path / "pr_repo"
    (repo / "pkg").mkdir(parents=True)

    def git(*args: str) -> str:
        proc = subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)
        return proc.stdout.strip()

    git("init", "-b", "main")
    git("config", "user.name", "Test")
    git("config", "user.email", "test@example.com")
    (repo / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    # Pre-existing untouched file with standing dead self._old_dead and unread optional param
    (repo / "pkg" / "legacy.py").write_text(
        "class LegacyService:\n"
        "    def __init__(self, name, old_dead=None):\n"
        "        self._name = name\n"
        "        self._old_dead = old_dead\n"
        "    def run(self):\n"
        "        return self._name\n\n"
        "def legacy_helper(val, unused_opt=None):\n"
        "    return val + 1\n\n"
        "__all__ = ['LegacyService', 'legacy_helper']\n",
        encoding="utf-8",
    )
    (repo / "pkg" / "existing.py").write_text(
        "class ExistingWorker:\n"
        "    def __init__(self, target):\n"
        "        self._target = target\n"
        "    def run(self):\n"
        "        return self._target\n",
        encoding="utf-8",
    )
    git("add", ".")
    git("commit", "-m", "base")
    base_sha = git("rev-parse", "HEAD")

    # PR commit adds:
    # (a) brand-new class with dead self._new_timeout
    # (b) brand-new function ignoring pr_author
    # (c) new self._extra param on ExistingWorker.__init__
    (repo / "pkg" / "new_feature.py").write_text(
        "class NewAdapter:\n"
        "    def __init__(self, endpoint, new_timeout=5.0):\n"
        "        self._endpoint = endpoint\n"
        "        self._new_timeout = new_timeout\n"
        "    def call(self):\n"
        "        return self._endpoint\n\n"
        "def validate_receipt(receipt, pr_author=None):\n"
        "    if not receipt:\n"
        "        raise ValueError('empty')\n"
        "    return True\n\n"
        "__all__ = ['NewAdapter', 'validate_receipt']\n",
        encoding="utf-8",
    )
    (repo / "pkg" / "existing.py").write_text(
        "class ExistingWorker:\n"
        "    def __init__(self, target, extra=None):\n"
        "        self._target = target\n"
        "        self._extra = extra\n"
        "    def run(self):\n"
        "        return self._target\n",
        encoding="utf-8",
    )
    git("add", ".")
    git("commit", "-m", "pr changes")

    capsys.readouterr()
    rc = cli.main_cli(["--root", str(repo), "--check-git", "--base-ref", base_sha, "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    hits = {(f["symbol"], f["evidence"][0]) for f in payload["findings"] if f["detector"] == "parameter_sink_review"}

    # Pre-existing untouched defects must stay silent
    assert not any(sym.startswith("LegacyService") or sym == "legacy_helper" for sym, _ in hits), hits
    # All 3 PR-introduced defects must fire
    assert any(sym == "NewAdapter.__init__" and "self._new_timeout" in ev for sym, ev in hits), hits
    assert any(sym == "validate_receipt" and "pr_author" in ev for sym, ev in hits), hits
    assert any(sym == "ExistingWorker.__init__" and "self._extra" in ev for sym, ev in hits), hits


def test_v075_confidence_calibration_scopes_caller_and_config_proofs():
    from mipdelta.delta import audit_workspace

    # 1) Unrelated client.post(...) and generic YAML key must NOT promote unrelated functions to high
    files = {
        "pkg/other_client.py": (
            "def call_api(client, url):\n"
            "    return client.post(url, headers={'A': '1'}, timeout=3.0)\n"
        ),
        "pkg/custom_poster.py": (
            "class CustomPoster:\n"
            "    def post(self, url, headers=None, timeout=30.0):\n"
            "        return {'url': url}\n"
        ),
        "pkg/pr_handler.py": (
            "class ReceiptWriter:\n"
            "    def emit(self, body, correlation_id=None):\n"
            "        if not body:\n"
            "            raise ValueError('empty')\n"
            "        return body\n"
        ),
    }
    config_files = {
        "config/unrelated_contract.yaml": "correlation_id: 'abc-123'\ntimeout: 30\n",
    }
    hits = audit_workspace(files, config_files=config_files)
    poster_hits = [f for f in hits if f.symbol == "CustomPoster.post"]
    receipt_hits = [f for f in hits if f.symbol == "ReceiptWriter.emit"]
    assert poster_hits and all(f.confidence == "candidate" for f in poster_hits), poster_hits
    assert receipt_hits and all(f.confidence == "candidate" for f in receipt_hits), receipt_hits

    # 2) Docstring locality: distant 'handled by the caller' must NOT suppress `timeout`
    loc_files = {
        "pkg/fetcher.py": (
            "class Fetcher:\n"
            "    def fetch(self, url, timeout=10.0):\n"
            "        \"\"\"Fetch a URL.\n\n"
            "        Retry errors are handled by the caller.\n\n"
            "        Args:\n"
            "            url: Target URL.\n"
            "            timeout: Request timeout in seconds.\n"
            "        \"\"\"\n"
            "        if not url:\n"
            "            raise ValueError('url')\n"
            "        return url\n"
        )
    }
    loc_hits = [f for f in audit_workspace(loc_files) if f.symbol == "Fetcher.fetch"]
    assert loc_hits and any("timeout" in " ".join(f.evidence) for f in loc_hits), loc_hits

    # 3) All v0.7.5 golden cases pass
    v075_cases = [c for c in GOLDEN_CASES if "v075" in c.case_id]
    assert len(v075_cases) == 5
    failures = [res for c in v075_cases if not (res := evaluate_case(c))["passed"]]
    assert not failures, f"v0.7.5 golden cases failed: {failures}"


def test_v076_last_use_removal_and_orphaned_private_store():
    from mipdelta.delta import analyze_delta

    # 1) Removing the last read of an existing parameter (`pr_author`) fires in PR diff
    before_receipts = {
        "pkg/receipts.py": (
            "def validate_pr_receipts(pr_body, pr_author=None):\n"
            "    if pr_author == 'bot':\n"
            "        return True\n"
            "    return bool(pr_body)\n"
        ),
        "pkg/caller.py": (
            "from pkg.receipts import validate_pr_receipts\n"
            "def check(body, author):\n"
            "    return validate_pr_receipts(body, pr_author=author)\n"
        ),
    }
    after_receipts = {
        **before_receipts,
        "pkg/receipts.py": (
            "def validate_pr_receipts(pr_body, pr_author=None):\n"
            "    return bool(pr_body)\n"
        ),
    }
    hits = analyze_delta(before_receipts, after_receipts)
    rr_hits = [f for f in hits if f.detector == "parameter_sink_review" and f.symbol == "validate_pr_receipts"]
    assert rr_hits and "existing parameter pr_author is no longer read" in rr_hits[0].evidence[0], hits
    assert rr_hits[0].confidence == "high", rr_hits

    # 2) Removing the last read of `self._timeout` in another method orphans `self._timeout`
    before_store = {
        "pkg/worker.py": (
            "class Worker:\n"
            "    def __init__(self, target, timeout=5.0):\n"
            "        self._target = target\n"
            "        self._timeout = timeout\n"
            "    def run(self):\n"
            "        return (self._target, self._timeout)\n"
        ),
    }
    after_store = {
        "pkg/worker.py": (
            "class Worker:\n"
            "    def __init__(self, target, timeout=5.0):\n"
            "        self._target = target\n"
            "        self._timeout = timeout\n"
            "    def run(self):\n"
            "        return (self._target, 1.0)\n"
        ),
    }
    store_hits = analyze_delta(before_store, after_store)
    assert any(
        f.detector == "parameter_sink_review"
        and f.symbol == "Worker.__init__"
        and "self._timeout" in f.evidence[0]
        for f in store_hits
    ), store_hits

    # 3) Last-use removal on ignored/docstring-retained/Protocol-parity/callback stays quiet
    before_suppressed = {
        "pkg/proto.py": (
            "from typing import Protocol\n"
            "class Reader(Protocol):\n"
            "    def fetch(self, key, timeout=5.0): ...\n"
        ),
        "pkg/impl.py": (
            "class ConcreteReader:\n"
            "    def fetch(self, key, timeout=5.0):\n"
            "        return (key, timeout)\n\n"
            "def read_legacy(path, plugin_root=None):\n"
            "    return (path, plugin_root)\n\n"
            "def flagged_ignore(x, opt=None):\n"
            "    return (x, opt)\n"
        ),
    }
    after_suppressed = {
        **before_suppressed,
        "pkg/impl.py": (
            "class ConcreteReader:\n"
            "    def fetch(self, key, timeout=5.0):\n"
            "        return (key, 1.0)\n\n"
            "def read_legacy(path, plugin_root=None):\n"
            "    \"\"\"``plugin_root`` is kept for the callers that still pass it.\"\"\"\n"
            "    return (path, 1.0)\n\n"
            "def flagged_ignore(x, opt=None):  # mip-delta: ignore(opt)\n"
            "    return (x, 1.0)\n"
        ),
    }
    sup_hits = analyze_delta(before_suppressed, after_suppressed)
    assert not [f for f in sup_hits if f.detector == "parameter_sink_review"], sup_hits

    # 4) All v0.7.6 golden cases pass
    v076_cases = [c for c in GOLDEN_CASES if "v076" in c.case_id]
    assert len(v076_cases) == 7
    failures = [res for c in v076_cases if not (res := evaluate_case(c))["passed"]]
    assert not failures, f"v0.7.6 golden cases failed: {failures}"


def test_v076_targeted_large_repo_check_git_parity(tmp_path):
    import subprocess
    from pathlib import Path

    from mipdelta import cli

    repo = tmp_path / "large_repo"
    (repo / "src" / "pkg").mkdir(parents=True)

    def git(*args: str) -> str:
        proc = subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)
        return proc.stdout.strip()

    git("init", "-b", "main")
    git("config", "user.name", "Test")
    git("config", "user.email", "test@example.com")
    (repo / "src" / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    for idx in range(12):
        (repo / "src" / "pkg" / f"filler_{idx}.py").write_text(f"VAL_{idx} = {idx}\n", encoding="utf-8")
    (repo / "src" / "pkg" / "target.py").write_text(
        "def compute(x, mode='a'):\n"
        "    return f'{x}:{mode}'\n\n"
        "class ExistingSvc:\n"
        "    def __init__(self, endpoint):\n"
        "        self._endpoint = endpoint\n"
        "    def run(self):\n"
        "        return self._endpoint\n",
        encoding="utf-8",
    )
    (repo / "src" / "pkg" / "reader.py").write_text(
        "def inspect_private(obj):\n"
        "    return getattr(obj, '_read_elsewhere', None)\n",
        encoding="utf-8",
    )
    (repo / "src" / "pkg" / "caller.py").write_text(
        "from pkg.target import compute\n"
        "def run_compute(x):\n"
        "    return compute(x, mode='fast')\n",
        encoding="utf-8",
    )
    git("add", ".")
    git("commit", "-m", "base")
    base_commit = git("rev-parse", "HEAD")

    # Apply PR changes:
    # (a) drop last use of `mode` in compute() (caller in caller.py should corroborate high confidence)
    # (b) add `dead_priv` (unread across repo -> must fire) and `read_elsewhere` (read in reader.py -> suppressed)
    (repo / "src" / "pkg" / "target.py").write_text(
        "def compute(x, mode='a'):\n"
        "    return f'{x}:fixed'\n\n"
        "class ExistingSvc:\n"
        "    def __init__(self, endpoint, dead_priv=None, read_elsewhere=None):\n"
        "        self._endpoint = endpoint\n"
        "        self._dead_priv = dead_priv\n"
        "        self._read_elsewhere = read_elsewhere\n"
        "    def run(self):\n"
        "        return self._endpoint\n",
        encoding="utf-8",
    )

    root = repo / "src"
    rt_dir = repo / ".mipdelta" / "runtime"
    targeted_check = cli._collect_git_findings(
        root, (repo, base_commit), rt_dir, _large_repo_threshold=5
    )
    full_check = cli._collect_git_findings(
        root, (repo, base_commit), rt_dir, _large_repo_threshold=100_000
    )

    def _norm(findings):
        return sorted(
            (f.detector, f.symbol, f.path, f.confidence, f.evidence)
            for f in findings
        )

    assert _norm(targeted_check.findings) == _norm(full_check.findings)
    syms = {(f.symbol, f.evidence[0], f.confidence) for f in targeted_check.findings}
    assert any(sym == "compute" and "mode" in ev and conf == "high" for sym, ev, conf in syms), syms
    assert any(sym == "ExistingSvc.__init__" and "self._dead_priv" in ev for sym, ev, _ in syms), syms
    assert not any("read_elsewhere" in ev for _, ev, _ in syms), syms
