"""Pinned Kinobi-style builders, independent execution checks and a real SDK sample."""

import hashlib
import importlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from mipdelta.consumer_drift import ConsumerSource, compare_idl_consumers


FIXTURES = Path(__file__).parent / "fixtures" / "consumer_agreement"
PINS = {
    "anchorpy/basic_2.json": "ab3449a04b5a7699808adb700f8fcbe9d65438b1b33a3478ffe2458a5c458214",
    "anchorpy/clientgen_example_program.json": "f4eab1ecf6a56864207dc07adb58a3999e095327efa156e098ad62d139b877ed",
    "anchorpy/basic_2/instructions/increment.py": "21b42251902a1276ffa4b381b727143892e1f3cab4006c6c07717b7ab831888e",
    "anchorpy/example_program_gen/instructions/increment_state_when_present.py": "f0fa0081e4a1e28289e502e21aba05ff86cc395325bfa21118e34ee60a06330a",
    "anchorpy/basic_2/program_id.py": "b6caaaa649a805ba710a2de82cb632c4032d00d0d207185357bd600bd0a576ec",
    "anchorpy/example_program_gen/program_id.py": "b6caaaa649a805ba710a2de82cb632c4032d00d0d207185357bd600bd0a576ec",
    "jito/initializeConfig.json": "f9579be021b34929477c90d677f15854ebc0262985d46f9b8ded5f101a14fd70",
    "jito/initializeConfig.ts": "5f4b11276c5421596bbf58908ede4498610dc83f7057090df94d4c5e5bb167eb",
    "jito/interface.json": "687d2c0874075357bb1d5eaffa868e8655ae96cedbb232cf0278c59e9d301ba2",
    "jito/setConfigAdmin.ts": "252f9ae0091bcd14bc57236f4f1d46a8df80093513cdd4326611109d3fe5a080",
    "interface.json": "b5faf7d15fa65425fb7dab107536cd1f3e0c28732371c9fdac36bf0225c67b31",
    "original.cjs": "b3249be37fafd347b433b182bd5d012a0bdc22d990a9d9d535ed9c0b8b3cb4c9",
    "alias.cjs": "dbea432209b5985e8258d27c256584108ef9b65915bd175b026d82417f5d1c48",
    "reordered.cjs": "b00cad1cc6f425080240737a110847667a1f9643df8a355e1b8c88c7eac0f10c",
}


def pinned_text(name):
    # Hash LF-normalized text so Git's checkout line endings do not change the pin.
    source = (FIXTURES / name).read_text(encoding="utf-8")
    assert hashlib.sha256(source.encode("utf-8")).hexdigest() == PINS[name]
    return source


@pytest.fixture
def idl():
    return json.loads(pinned_text("interface.json"))


@pytest.mark.parametrize("name", PINS)
def test_fixture_content_is_pinned(name):
    pinned_text(name)


@pytest.mark.parametrize(
    ("name", "expected_agreement"),
    [("original.cjs", True), ("alias.cjs", True), ("reordered.cjs", False)],
)
def test_fixture_emits_expected_roles(idl, name, expected_agreement):
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required to execute the synthetic builders")
    source = pinned_text(name)
    producer, consumer = PINS["interface.json"], PINS[name]
    check, = compare_idl_consumers(idl, {"RecordEntry": ConsumerSource(producer, consumer, source)},
                                   producer_rev=producer)
    request = check.verification_request()
    if expected_agreement:
        assert request is None
    else:
        assert (request.producer_rev, request.consumer_rev) == (producer, consumer)
        assert request.comparison == "input_role"
    # Distinct sentinels expose which input reaches each serialized account slot.
    roles = {"ledger": "input-A", "owner": "input-B"}
    expected = [roles[account["name"]] for account in idl["instructions"][0]["accounts"]]
    script = """
        const build = require(process.argv[1]);
        const inputs = JSON.parse(process.argv[2]);
        process.stdout.write(JSON.stringify(build(inputs, value => value).accounts));
    """
    run = subprocess.run(
        [node, "-e", script, str(FIXTURES / name), json.dumps(roles)],
        capture_output=True, text=True, check=True, timeout=10,
    )
    emitted = json.loads(run.stdout)
    assert emitted == (expected if expected_agreement else list(reversed(expected)))
    if request is not None:
        assert emitted == [roles[key] for key in request.observed]
        assert emitted != [roles[key] for key in request.expected]
        assert check.impact_status == "unverified"


def compare_pinned(idl, source):
    producer = hashlib.sha256(json.dumps(idl, sort_keys=True).encode()).hexdigest()
    consumer = hashlib.sha256(source.encode()).hexdigest()
    name = idl["instructions"][0]["name"]
    check, = compare_idl_consumers(idl, {name: ConsumerSource(producer, consumer, source)}, producer_rev=producer)
    assert (check.producer_rev, check.consumer_rev) == (producer, consumer)
    return check


@pytest.mark.parametrize(("name", "names", "roles"), [
    ("original.cjs", "matches", "matches"),
    ("alias.cjs", "drift", "matches"),
    ("reordered.cjs", "drift", "drift"),
])
def test_name_order_and_input_role_verdicts(idl, name, names, roles):
    check = compare_pinned(idl, pinned_text(name))
    assert (check.name_order_status, check.input_role_status, check.status) == (names, roles, roles)


@pytest.mark.parametrize(("old", "new", "inputs", "status"), [
    ("ledger: inputs.ledger, owner: inputs.owner", "owner: inputs.owner, ledger: inputs.ledger",
     ("ledger", "owner"), "matches"),
    ("ledger: inputs.ledger", "ledger: inputs.owner", ("owner", "owner"), "drift"),
])
def test_binding_declaration_order_and_reroute(idl, old, new, inputs, status):
    source = pinned_text("original.cjs").replace(old, new)
    check = compare_pinned(idl, source)
    assert (check.name_order_status, check.observed_inputs, check.status) == ("matches", inputs, status)


@pytest.mark.parametrize(("accounts", "names", "roles"), [
    ([{"name": "ledger"}], "drift", "drift"),  # consumer emits an extra account
    ([{"name": "ledger"}, {"name": "owner"}, {"name": "log"}], "drift", "drift"),
    ([{"name": "ledger"}, {"name": "owner", "optional": True}], "matches", "unknown"),
    ([{"name": "ledger"}, {"name": "log", "isOptional": True}, {"name": "owner"}], "drift", "unknown"),
    ([{"name": "ledger"}, {"name": "owner", "optional": False}], "matches", "matches"),
])
def test_required_and_optional_slots(idl, accounts, names, roles):
    idl["instructions"][0]["accounts"] = accounts
    check = compare_pinned(idl, pinned_text("original.cjs"))
    assert (check.name_order_status, check.status) == (names, roles)
    if roles == "unknown":
        assert "optional" in check.reason


@pytest.mark.parametrize(("interface", "builder", "role_status"), [
    ("interface.json", "setConfigAdmin.ts", "matches"),
    ("initializeConfig.json", "initializeConfig.ts", "unknown"),
])
def test_generated_sdk_and_idl_at_same_git_revision(interface, builder, role_status):
    rev = "db9084012f7e520d9c68bcfaa502da415bd38278"
    idl = json.loads(pinned_text("jito/" + interface))
    name = idl["instructions"][0]["name"]
    consumer = ConsumerSource(rev, rev, pinned_text("jito/" + builder))
    check, = compare_idl_consumers(idl, {name: consumer}, producer_rev=rev)
    assert (check.producer_rev, check.consumer_rev) == (rev, rev)
    assert check.observed == check.expected
    assert (check.name_order_status, check.status) == ("matches", role_status)
    if role_status == "matches":
        assert check.observed_inputs == ("config", "oldAdmin", "newAdmin")
    else:
        assert check.observed_inputs == ()
        assert "straight-line" in check.reason


@pytest.mark.parametrize(("variant", "names", "roles", "handoff"), [
    ("producer_added", "drift", "drift", "input_role"),
    ("producer_removed", "drift", "drift", "input_role"),
    ("producer_added_optional", "drift", "unknown", "name_order"),
    ("consumer_reordered_declarations", "matches", "matches", None),
])
def test_controlled_edits_to_pinned_jito_artifacts(variant, names, roles, handoff):
    rev = "db9084012f7e520d9c68bcfaa502da415bd38278"
    idl = json.loads(pinned_text("jito/interface.json"))
    source = pinned_text("jito/setConfigAdmin.ts")
    accounts = idl["instructions"][0]["accounts"]
    producer = consumer = rev
    if variant == "consumer_reordered_declarations":
        before = "    oldAdmin: { value: input.oldAdmin ?? null, isWritable: false },\n"
        after = "    newAdmin: { value: input.newAdmin ?? null, isWritable: false },\n"
        assert source.count(before + after) == 1
        source = source.replace(before + after, after + before)
        consumer = hashlib.sha256(source.encode()).hexdigest()
    else:
        if variant == "producer_removed":
            assert accounts.pop()["name"] == "newAdmin"
        else:
            accounts.append({"name": "record", "optional": variant == "producer_added_optional"})
        producer = hashlib.sha256(json.dumps(idl, sort_keys=True).encode()).hexdigest()
    check, = compare_idl_consumers(idl, {"SetConfigAdmin": ConsumerSource(producer, consumer, source)},
                                   producer_rev=producer)
    assert (check.name_order_status, check.input_role_status) == (names, roles)
    request = check.verification_request()
    if handoff is None:
        assert request is None
    else:
        assert (request.producer_rev, request.consumer_rev) == (producer, consumer)
        assert request.comparison == handoff
        assert request.expected == tuple(a["name"] for a in accounts)
        assert request.observed == ("config", "oldAdmin", "newAdmin")
        assert (request.execution_status, request.invariant_status, request.impact_status) == (
            "not_run", "not_run", "unverified")


@pytest.mark.parametrize(("interface", "builder"), [
    ("basic_2.json", "basic_2/instructions/increment.py"),
    ("clientgen_example_program.json", "example_program_gen/instructions/increment_state_when_present.py"),
])
def test_pinned_python_builder_abstains_in_typescript_reader(interface, builder):
    rev = "8d36e883421fb6638c57d845b264d3aa599e97b2"
    idl = json.loads(pinned_text("anchorpy/" + interface))
    instruction = idl["instructions"][0]["name"]
    source = ConsumerSource(rev, rev, pinned_text("anchorpy/" + builder))
    check, = compare_idl_consumers(idl, {instruction: source}, producer_rev=rev)
    assert (check.name_order_status, check.status) == ("unknown", "unknown")
    assert (check.producer_rev, check.consumer_rev) == (rev, rev)
    assert check.reason and check.verification_request() is None


def load_python_builder(monkeypatch, package, name):
    pytest.importorskip("solders", reason="install solders==0.26.0 for the offline SDK tests")
    pinned_text(f"anchorpy/{package}/instructions/{name}.py")
    pinned_text(f"anchorpy/{package}/program_id.py")
    monkeypatch.syspath_prepend(str(FIXTURES.parent))
    return importlib.import_module(f"consumer_agreement.anchorpy.{package}.instructions.{name}")


@pytest.mark.parametrize("append_remaining", [False, True])
@pytest.mark.parametrize("reverse_fields", [False, True])
def test_anchorpy_counter_slot_invariant(monkeypatch, append_remaining, reverse_fields):
    module = load_python_builder(monkeypatch, "basic_2", "increment")
    from solders.instruction import AccountMeta
    from solders.pubkey import Pubkey

    declared = json.loads(pinned_text("anchorpy/basic_2.json"))["instructions"][0]["accounts"]
    values = {a["name"]: Pubkey.new_unique() for a in declared}
    accounts = dict(reversed(list(values.items()))) if reverse_fields else values
    extra = [AccountMeta(Pubkey.new_unique(), False, True)] if append_remaining else []
    ix = module.increment(accounts, remaining_accounts=extra or None)
    expected = [AccountMeta(values[a["name"]], a["isSigner"], a["isMut"]) for a in declared]
    assert ix.accounts == expected + extra
    assert ix.program_id == module.PROGRAM_ID


def test_anchorpy_missing_required_slot(monkeypatch):
    module = load_python_builder(monkeypatch, "basic_2", "increment")
    from solders.pubkey import Pubkey

    with pytest.raises(KeyError) as missing:
        module.increment({"counter": Pubkey.new_unique()})
    assert missing.value.args == ("authority",)


@pytest.mark.parametrize("present", [True, False])
def test_anchorpy_optional_slot_stays_in_position(monkeypatch, present):
    module = load_python_builder(monkeypatch, "example_program_gen", "increment_state_when_present")
    from solders.instruction import AccountMeta
    from solders.pubkey import Pubkey
    from solders.system_program import ID

    declared = json.loads(pinned_text("anchorpy/clientgen_example_program.json"))["instructions"][0]["accounts"]
    assert [a["name"] for a in declared] == ["firstState", "secondState", "systemProgram"]
    assert declared[0]["isOptional"] is True
    first, second = Pubkey.new_unique(), Pubkey.new_unique()
    # Use a distinct program ID so an incidental default constant cannot pass.
    program = Pubkey.new_unique()
    ix = module.increment_state_when_present(
        {"second_state": second, "first_state": first if present else None}, program_id=program)
    assert ix.accounts == [
        AccountMeta(first if present else program, False, present),
        AccountMeta(second, False, False),
        AccountMeta(ID, False, False),
    ]
