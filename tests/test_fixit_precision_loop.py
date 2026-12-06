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
