"""Regression tests for v0.6.8 false-positive precision improvements and recall preservation."""
from __future__ import annotations

from mipdelta import audit_solidity_workspace, audit_workspace
from mipdelta.solidity import parse_solidity_file


# ---------------------------------------------------------------------------
# 1. Solidity state_sink_review FP suppressions & positive controls
# ---------------------------------------------------------------------------


def test_solidity_state_sink_review_suppresses_constants_initializers_legacy_and_scripts():
    files = {
        "src/ArbitraryEVMFlowExecutor.sol": """
pragma solidity ^0.8.20;
contract ArbitraryEVMFlowExecutor {
    uint256 private constant BPS_TOTAL_PRECISION = 10;
    uint256 private constant BPS_PRECISION_SCALAR = 10 ** BPS_TOTAL_PRECISION;
    function calc(uint256 x) external pure returns (uint256) {
        return x * BPS_PRECISION_SCALAR;
    }
}
""",
        "src/SequencerInbox.sol": """
pragma solidity ^0.8.2 upgradeable;
contract SequencerInbox {
    uint256 private __LEGACY_MAX_TIME_VARIATION;
    uint256 private activeDelay;
    function setDelay(uint256 d) external {
        activeDelay = d;
    }
    function getDelay() external view returns (uint256) {
        return activeDelay;
    }
}
""",
        "src/Comptroller.sol": """
pragma solidity ^0.8.20;
contract Comptroller {
    uint256 internal constant closeFactorMinMantissa = 0.05e18;
    uint256 internal constant closeFactorMaxMantissa = 0.9e18;
    uint256 public closeFactorMantissa;
    function _setCloseFactor(uint256 newCloseFactor) external {
        closeFactorMantissa = newCloseFactor;
    }
}
""",
        "script/templates/CreateMorphoMarket.s.sol": """
pragma solidity ^0.8.20;
contract MorphoSupplyBorrow {
    uint256 internal constant MARKET_PARAMS_BYTES_LENGTH = 160;
    uint256 private constant SCRIPT_ONLY_CONST = 42;
    uint256 private _scriptUnusedSlot;
    constructor(uint256 v) { _scriptUnusedSlot = v; }
}
""",
        "src/PositiveControls.sol": """
pragma solidity ^0.8.20;
contract VaultWithRealDeadState {
    uint256 private constant _VIRTUAL_SHARES = 1000;
    uint256 private _unusedPrivateSlot;
    uint16 internal immutable _unusedChainId;
    constructor(uint16 cid, uint256 slotVal) {
        _unusedChainId = cid;
        _unusedPrivateSlot = slotVal;
    }
    function ping() external pure returns (uint256) {
        return 1;
    }
}
""",
    }
    findings = [f for f in audit_solidity_workspace(files) if f.detector == "state_sink_review"]
    assert {(f.path, f.symbol) for f in findings} == {
        ("src/PositiveControls.sol", "VaultWithRealDeadState._VIRTUAL_SHARES"),
        ("src/PositiveControls.sol", "VaultWithRealDeadState._unusedPrivateSlot"),
        ("src/PositiveControls.sol", "VaultWithRealDeadState._unusedChainId"),
    }


# ---------------------------------------------------------------------------
# 2. Solidity test/mock/invariant exclusions + Foundry script parameter recall
# ---------------------------------------------------------------------------


def test_solidity_excludes_tests_mocks_invariants_while_preserving_script_parameter_recall():
    files = {
        "test/solidity/AquaAccounting.t.sol": """
pragma solidity ^0.8.20;
contract AquaAccounting {
    uint256 internal constant BPS = 10_000;
    uint256 private constant DEAD_TEST_CONST = 7;
}
""",
        "test/solidity/invariants/CoreInvariants.t.sol": """
pragma solidity ^0.8.20;
contract CoreInvariants {
    function _quote(uint256 amount) internal pure returns (uint256) {
        return amount;
    }
    function assertSymmetryInvariant(address tokenIn, address tokenOut, uint256 amt) public pure returns (uint256) {
        tokenIn;
        tokenOut;
        return _quote(amt);
    }
    function helper(address unusedParam, uint256 val) external pure returns (uint256) {
        return val + 1;
    }
}
""",
        "test/solidity/base/TestConstants.sol": """
pragma solidity ^0.8.20;
contract TestConstants {
    uint256 private constant TINY_AMOUNT = 1;
    uint256 internal constant MAX_AQUA_AMOUNT = type(uint128).max;
}
""",
        "contracts/test/MockERC20.sol": """
pragma solidity ^0.8.20;
contract MintableERC20 {
    mapping(address => uint256) public balanceOf;
    function _burn(address account, uint256 amount) internal {
        balanceOf[account] -= amount;
    }
    function _spendAllowance(address owner, address spender, uint256 value) internal {}
    function burn(uint256 amount) public {
        _burn(msg.sender, amount);
    }
    function burnFrom(address from, uint256 amount) public {
        _spendAllowance(from, msg.sender, amount);
        _burn(from, amount);
    }
}
""",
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
""",
    }
    findings = audit_solidity_workspace(files)
    assert [(f.detector, f.path, f.symbol) for f in findings] == [
        (
            "parameter_sink_review",
            "script/mintburn/cctp/createSponsoredDeposit.s.sol",
            "CreateSponsoredDeposit.runFull",
        )
    ]


# ---------------------------------------------------------------------------
# 3. Solidity sibling_guard_asymmetry FP suppressions & positive controls
# ---------------------------------------------------------------------------


def test_solidity_extract_calls_handles_nested_member_call_arguments():
    src = """
pragma solidity ^0.8.20;
contract MetaMorphoSnippet {
    function withdraw(uint256 newTotalAssets, uint256 assets) external pure returns (uint256) {
        return _updateLastTotalAssets(newTotalAssets.zeroFloorSub(assets));
    }
    function _updateLastTotalAssets(uint256 v) internal pure returns (uint256) { return v; }
}
"""
    pf = parse_solidity_file("src/MetaMorpho.sol", src)
    calls = [(c.callee_name, c.target_expr) for c in pf.contracts[0].functions[0].calls]
    assert ("_updateLastTotalAssets", None) in calls
    assert ("zeroFloorSub", "newTotalAssets") in calls


def test_solidity_sibling_guard_asymmetry_suppresses_real_world_fps():
    metamorpho = """
pragma solidity ^0.8.20;
contract MetaMorpho {
    uint256 public lastTotalAssets;
    function _updateLastTotalAssets(uint256 updated) internal { lastTotalAssets = updated; }
    function _accrueFee() internal returns (uint256) { _mint(address(this), 1); return lastTotalAssets; }
    function _mint(address to, uint256 amt) internal {}
    function _withdraw(address a) internal {}
    function deposit(uint256 assets) public {
        uint256 x = _accrueFee();
        _updateLastTotalAssets(x + assets);
        _mint(msg.sender, assets);
    }
    function mint(uint256 shares) public {
        uint256 x = _accrueFee();
        _updateLastTotalAssets(x + shares);
        _mint(msg.sender, shares);
    }
    function setFee(uint256 fee) external {
        _accrueFee();
        _updateLastTotalAssets(fee);
    }
    function withdraw(uint256 assets) public {
        uint256 x = _accrueFee();
        _updateLastTotalAssets(x.zeroFloorSub(assets));
        _withdraw(msg.sender);
    }
    function redeem(uint256 shares) public {
        uint256 x = _accrueFee();
        _updateLastTotalAssets(x.zeroFloorSub(shares));
        _withdraw(msg.sender);
    }
}
"""
    spokepool_and_helpers = """
pragma solidity ^0.8.20;
contract SpokePool {
    mapping(bytes32 => uint256) public fillStatuses;
    function getCurrentTime() public view returns (uint256) { return block.timestamp; }
    function _checkCustomInvariant() public view returns (uint256) { return 10; }
    function a(bytes32 k, uint256 v) external {
        require(getCurrentTime() < v, "expired");
        if (v < _checkCustomInvariant()) revert("inv");
        fillStatuses[k] = v;
    }
    function b(bytes32 k, uint256 v) external {
        require(getCurrentTime() < v, "expired");
        if (v < _checkCustomInvariant()) revert("inv");
        fillStatuses[k] = v;
    }
    function requestSlowFill(bytes32 k, uint32 fillDeadline) external {
        uint32 currentTime = uint32(getCurrentTime());
        uint256 inv = _checkCustomInvariant();
        if (fillDeadline < currentTime || inv == 0) revert("bad");
        fillStatuses[k] = fillDeadline;
    }
}
"""
    governor_and_admin = """
pragma solidity ^0.8.20;
contract TemporalGovernor {
    uint256 public lastPauseTime;
    uint256 public permissionlessUnpauseTime;
    bool public paused;
    mapping(bytes32 => bool) public queuedTransactions;
    address public guardian;

    modifier onlyOwner() { require(msg.sender == guardian); _; }
    modifier whenPaused() { require(paused); _; }
    modifier whenNotPaused() { require(!paused); _; }

    function changeGuardian(address g) external {
        require(msg.sender == guardian);
        lastPauseTime = 0;
        guardian = g;
    }
    function grantPause() external {
        require(msg.sender == guardian);
        lastPauseTime = block.timestamp;
    }
    function revokeGuardian() external {
        require(msg.sender == guardian);
        lastPauseTime = 0;
    }
    function permissionlessUnpause() external {
        require(lastPauseTime + permissionlessUnpauseTime <= block.timestamp, "too early");
        paused = false;
        lastPauseTime = 0;
    }
    function executeProposal(bytes32 id) external whenNotPaused {
        queuedTransactions[id] = false;
    }
    function queueProposal(bytes32 id) external whenNotPaused {
        queuedTransactions[id] = true;
    }
    function fastTrackProposalExecution(bytes32 id) external onlyOwner whenPaused {
        queuedTransactions[id] = false;
    }
}
"""
    multicall_outbox_auction_permit_burn_cache = """
pragma solidity ^0.8.20;
interface IERC20Permit {
    function permit(address owner, address spender, uint256 value, uint256 deadline, uint8 v, bytes32 r, bytes32 s) external;
    function transfer(address to, uint256 amount) external returns (bool);
}
contract MultichainGovernorV2 {
    modifier onlyBreakGlassGuardian() { _; }
    modifier whenNotPaused() { _; }
    function executeBreakGlass() external onlyBreakGlassGuardian {
        payable(msg.sender).transfer(1);
    }
    function recoverETH() external onlyBreakGlassGuardian {
        payable(msg.sender).transfer(1);
    }
    function execute() external whenNotPaused {
        payable(address(0x1)).transfer(1);
    }
}
contract MulticallHandler {
    modifier onlySelf() { require(msg.sender == address(this)); _; }
    function attemptCalls() external onlySelf {
        payable(msg.sender).transfer(1);
    }
    function drainLeftoverTokens() external onlySelf {
        payable(msg.sender).transfer(1);
    }
    function handleV3AcrossMessage() external {
        this.attemptCalls();
        payable(msg.sender).transfer(0);
    }
}
contract AbsOutbox {
    uint256 public context;
    modifier onlyDelegated() { _; }
    function executeTransactionSimulation(uint256 v) external onlyDelegated { context = v; }
    function postUpgradeInit(uint256 v) external onlyDelegated { context = v; }
    function executeTransaction(uint256 v) external { context = v; }
}
contract ExpressLaneAuction {
    IERC20Permit public biddingToken;
    address public beneficiary;
    uint256 public beneficiaryBalance;
    modifier onlyRole() { _; }
    function resolveMultiBidAuction(uint256 amt) external onlyRole { beneficiaryBalance += amt; }
    function resolveSingleBidAuction(uint256 amt) external onlyRole { beneficiaryBalance += amt; }
    function flushBeneficiaryBalance() external {
        uint256 bal = beneficiaryBalance;
        beneficiaryBalance = 0;
        biddingToken.transfer(beneficiary, bal);
    }
}
contract TokenizationSpoke {
    IERC20Permit public asset;
    mapping(address => uint256) public shares;
    function _verify(uint256 deadline) internal view {
        require(block.timestamp <= deadline, "expired");
    }
    function depositWithSig(address user, uint256 amt, uint256 deadline) external {
        _verify(deadline);
        shares[user] += amt;
    }
    function mintWithSig(address user, uint256 amt, uint256 deadline) external {
        _verify(deadline);
        shares[user] += amt;
    }
    function depositWithPermit(uint256 amt, uint256 deadline, uint8 v, bytes32 r, bytes32 s) external {
        asset.permit(msg.sender, address(this), amt, deadline, v, r, s);
        shares[msg.sender] += amt;
    }
}
contract ProdToken {
    mapping(address => uint256) public balances;
    function _burn(address acct, uint256 amt) internal { balances[acct] -= amt; }
    function _spendAllowance(address owner, address spender, uint256 amt) internal {}
    function burn(uint256 amt) external { _burn(msg.sender, amt); }
    function burnFrom(address from, uint256 amt) external {
        _spendAllowance(from, msg.sender, amt);
        _burn(from, amt);
    }
}
contract CacheManager {
    bool public paused;
    uint256 public queueSize;
    modifier onlyOwner() { _; }
    modifier whenNotPaused() { require(!paused); _; }
    function makeSpace() external whenNotPaused { queueSize -= 1; }
    function placeBid() external whenNotPaused { queueSize += 1; }
    function evictPrograms() external onlyOwner { queueSize -= 1; }
}
"""
    files = {
        "src/MetaMorpho.sol": metamorpho,
        "src/SpokePool.sol": spokepool_and_helpers,
        "src/TemporalGovernor.sol": governor_and_admin,
        "src/RemainingControls.sol": multicall_outbox_auction_permit_burn_cache,
    }
    sga_hits = [f for f in audit_solidity_workspace(files) if f.detector == "sibling_guard_asymmetry"]
    assert sga_hits == []


def test_solidity_sibling_guard_asymmetry_positive_controls_still_fire():
    src = """
pragma solidity ^0.8.20;
interface IERC20 {
    function transfer(address to, uint256 amt) external returns (bool);
}
contract PositiveVault {
    IERC20 public token;
    uint256 public total;
    modifier nonReentrant() { _; }
    modifier whenNotPaused() { _; }
    modifier onlyOwner() { _; }

    function deposit(uint256 a) external nonReentrant whenNotPaused {
        total += a;
        token.transfer(msg.sender, a);
    }
    function withdraw(uint256 a) external nonReentrant whenNotPaused {
        total -= a;
        token.transfer(msg.sender, a);
    }
    function unsafeCompound(uint256 a) external {
        total += a;
        token.transfer(msg.sender, a);
    }
    function mint(uint256 a) external onlyOwner { total += a; }
    function mintBatch(uint256 a) external { total += a; }
}
"""
    hits = [f for f in audit_solidity_workspace({"src/PositiveVault.sol": src}) if f.detector == "sibling_guard_asymmetry"]
    hit_syms = {f.symbol for f in hits}
    assert "PositiveVault.unsafeCompound" in hit_syms
    assert "PositiveVault.mintBatch" in hit_syms


# ---------------------------------------------------------------------------
# 4. Python Mock / In-Memory test-double suppression
# ---------------------------------------------------------------------------


def test_python_mock_and_inmemory_classes_suppressed_while_prod_fires():
    files = {
        "pkg/repository/memory/_sync.py": """
def _query(limit: int = 10, force: bool = False):
    return (limit, force)

class SQLAlchemySyncMockRepository:
    def __init__(self, statement=None, session=None, auto_expunge: bool = False):
        self.statement = statement
        self.auto_expunge = auto_expunge

    def list(self, limit: int = 10, force: bool = False):
        return _query(limit=limit)

class InMemoryUserRepo:
    def list(self, limit: int = 10, force: bool = False):
        return _query(limit=limit)
""",
        "pkg/repository/prod.py": """
def _query(limit: int = 10, force: bool = False):
    return (limit, force)

class ProdRepository:
    def list(self, limit: int = 10, force: bool = False):
        return _query(limit=limit)
""",
    }
    findings = audit_workspace(files)
    assert [(f.detector, f.symbol) for f in findings] == [
        ("delegating_wrapper_review", "ProdRepository.list")
    ]


# ---------------------------------------------------------------------------
# 5. Python shared decorator context injection & @rpc uniform dispatch
# ---------------------------------------------------------------------------


def test_python_shared_decorator_context_and_rpc_suppressed_while_non_context_fires():
    files = {
        "pkg/mistral_db.py": """
class _B:
    def session_aware(self):
        return lambda fn: fn

b = _B()

@b.session_aware()
def _create_or_update(values, session=None, validate: bool = True):
    return (values, session, validate)

@b.session_aware()
def create_or_update_workflow(values, session=None, validate: bool = True):
    return _create_or_update(values)
""",
        "pkg/bitcart_daemon.py": """
def rpc(fn):
    return fn

class TRXDaemon:
    @rpc
    def get_default_gas(self, tx: dict, wallet=None):
        return tx.get("energy", 0)

    @rpc
    def get_default_fee(self, tx: dict, wallet=None):
        return self.get_default_gas(tx) * 100
""",
        "pkg/trogon_control.py": """
class Inner:
    def focus(self, scroll_visible: bool = True):
        return scroll_visible

class Mid:
    inner: Inner
    def focus(self, scroll_visible: bool = True):
        return self.inner.focus()

class Outer:
    mid: Mid
    def focus(self, scroll_visible: bool = True):
        return self.mid.focus()
""",
    }
    findings = audit_workspace(files)
    wrapper_pairs = [
        (f.symbol, f.evidence[0])
        for f in findings
        if f.detector == "delegating_wrapper_review"
    ]
    assert not any(
        sym == "create_or_update_workflow" and "parameter session" in ev
        for sym, ev in wrapper_pairs
    )
    assert any(
        sym == "create_or_update_workflow" and "parameter validate" in ev
        for sym, ev in wrapper_pairs
    )
    assert not any("TRXDaemon.get_default_fee" == sym for sym, _ in wrapper_pairs)
    assert any("Outer.focus" == sym and "scroll_visible" in ev for sym, ev in wrapper_pairs)
    assert any("Mid.focus" == sym and "scroll_visible" in ev for sym, ev in wrapper_pairs)


# ---------------------------------------------------------------------------
# 6. Python Data-Model suppression + verified-bug recall controls
# ---------------------------------------------------------------------------


def test_python_data_model_dto_suppressed_while_verified_bug_shapes_fire():
    files = {
        "pkg/models.py": """
from dataclasses import dataclass

def _hydrate(iso_code: str = "", accuracy_radius: int = 0) -> None:
    return None

class Record:
    pass

class Model:
    pass

class Traits(Record):
    def __init__(self, iso_code: str = "", is_anonymous: bool = False):
        self.iso_code = iso_code
        self.is_anonymous = is_anonymous
        _hydrate(iso_code=iso_code)

class Scale(Model):
    def __init__(self, goal_weight: float = 0.0, nickname: str = ""):
        self.goal_weight = goal_weight
        self.nickname = nickname
        _hydrate(iso_code=nickname)

@dataclass
class EndpointOptions:
    host: str = "localhost"
    retry_budget: int = 3
    def __init__(self, host: str = "localhost", retry_budget: int = 3):
        self.host = host
        self.retry_budget = retry_budget
        _hydrate(iso_code=host)
""",
        "pkg/verified_bugs.py": """
def diff_directories(dirs, changed=None):
    return [dirs]

class SequenceDataset:
    def __init__(self, max_ep_len: int = 1000, max_seq_len: int = 20):
        self.max_ep_len = max_ep_len
        self.max_seq_len = max_seq_len

    def step(self, episode_step: int, use_timeouts: bool):
        if use_timeouts:
            return episode_step % self.max_seq_len
        return episode_step == 1000 - 1

class WeaviateHandshake:
    def __init__(self, batch_size: int = 100, batch_dynamic: bool = True):
        self.batch_size = batch_size
        self.batch_dynamic = batch_dynamic

    def write(self, client):
        return client.batch(self.batch_size)

class DiffApp:
    def __init__(self, dirs, changed=None):
        self.dirs = dirs
        self.changed = changed

    def mount(self):
        return diff_directories(self.dirs)

class AProvider:
    def __init__(self, name, capabilities=None, jwks_uri: str = ""):
        self.name = name
        self.capabilities = capabilities
        self.jwks_uri = jwks_uri

class Provider(AProvider):
    def __init__(self, name, capabilities=None, jwks_uri: str = ""):
        AProvider.__init__(self, name=name)

class RegexFilter:
    def _match_any_patterns(self, text, patterns, nulls_match: bool = False):
        return (text, patterns, nulls_match)

    def _match_none_patterns(self, text, patterns, nulls_match: bool = False):
        return not self._match_any_patterns(text, patterns)
""",
    }
    findings = audit_workspace(files)
    sink_syms = {f.symbol for f in findings if f.detector == "parameter_sink_review"}
    assert "Traits.__init__" not in sink_syms
    assert "Scale.__init__" not in sink_syms
    assert "EndpointOptions.__init__" not in sink_syms

    # All verified bug patterns continue to fire cleanly
    assert "SequenceDataset.__init__" in sink_syms
    assert "WeaviateHandshake.__init__" in sink_syms
    assert "DiffApp.__init__" in sink_syms
    wrapper_pairs = {(f.symbol, f.evidence[0]) for f in findings if f.detector == "delegating_wrapper_review"}
    assert any(sym == "Provider.__init__" and "capabilities" in ev for sym, ev in wrapper_pairs)
    assert any(sym == "Provider.__init__" and "jwks_uri" in ev for sym, ev in wrapper_pairs)
    assert any(sym == "RegexFilter._match_none_patterns" and "nulls_match" in ev for sym, ev in wrapper_pairs)


# ---------------------------------------------------------------------------
# 7. Cross-module short-name mismatch & incomplete_coverage gating
# ---------------------------------------------------------------------------


def test_python_cross_module_short_name_mismatch_and_incomplete_coverage_gating():
    files = {
        "redis/sentinel.py": """
from redis.connection import Connection

class SentinelManagedConnection(Connection):
    async def read_response(self, *, disable_decoding: bool = False):
        return disable_decoding
""",
        # Intentionally omit redis/connection.py; only unrelated redis/asyncio/connection.py is present
        "redis/asyncio/connection.py": """
class Connection:
    async def read_response(self, disable_decoding: bool = False):
        return disable_decoding
""",
        "pkg/same_pkg.py": """
class BaseWorker:
    def run(self, timeout: int = 5):
        return timeout
""",
        "pkg/child_worker.py": """
from pkg.same_pkg import BaseWorker

class ChildWorker(BaseWorker):
    def run(self, *, timeout: int = 5):
        return timeout
""",
    }
    full_hits = [f.symbol for f in audit_workspace(files) if f.detector == "override_signature_review"]
    assert full_hits == ["ChildWorker.run"]

    # Ambiguous short name under incomplete_coverage=True skips cross-file override guess
    ambig_files = {
        "pkg_a/base.py": "class Base:\n    def run(self, x=1):\n        return x\n",
        "pkg_b/base.py": "class Base:\n    def run(self, x=1):\n        return x\n",
        "pkg_c/child.py": "class Child(Base):\n    def run(self, *, x=1):\n        return x\n",
    }
    assert [
        f.symbol for f in audit_workspace(ambig_files, incomplete_coverage=True) if f.detector == "override_signature_review"
    ] == []


def test_solidity_incomplete_coverage_gates_non_private_state_and_cross_library_rules():
    files = {
        "contracts/core/Types.sol": "pragma solidity ^0.8.20;\nlibrary Types { struct PoolData { uint256 x; } }\n",
        "contracts/core/LibA.sol": """
pragma solidity ^0.8.20;
import {Types} from "./Types.sol";
library LibA {
    function opA(Types.PoolData storage p, uint256 a) external { p.syncRates(); p.x += a; }
}
""",
        "contracts/core/LibB.sol": """
pragma solidity ^0.8.20;
import {Types} from "./Types.sol";
library LibB {
    function opB(Types.PoolData storage p, uint256 a) external { p.syncRates(); p.x += a; }
}
""",
        "contracts/core/LibC.sol": """
pragma solidity ^0.8.20;
import {Types} from "./Types.sol";
library LibC {
    function opC(Types.PoolData storage p, uint256 a) external { p.x += a; }
}
""",
        "contracts/BaseState.sol": """
pragma solidity ^0.8.20;
abstract contract BaseState {
    uint256 internal immutable _MAYBE_USED_IN_OMITTED_CHILD;
    uint256 private _DEF_PRIVATE_DEAD;
    constructor(uint256 v, uint256 p) {
        _MAYBE_USED_IN_OMITTED_CHILD = v;
        _DEF_PRIVATE_DEAD = p;
    }
    function helper(uint256 used, uint256 unusedParam) external pure returns (uint256) {
        return used + 1;
    }
}
""",
    }
    partial_hits = {(f.detector, f.symbol) for f in audit_solidity_workspace(files, incomplete_coverage=True)}
    assert ("sibling_guard_asymmetry", "LibC.opC") not in partial_hits
    assert ("state_sink_review", "BaseState._MAYBE_USED_IN_OMITTED_CHILD") not in partial_hits
    assert ("state_sink_review", "BaseState._DEF_PRIVATE_DEAD") in partial_hits
    assert ("parameter_sink_review", "BaseState.helper") in partial_hits
