from copy import deepcopy

import pytest

from mipdelta.abi_roles import compare_address_roles


ABI = {"type": "function", "stateMutability": "view",
       "inputs": [{"type": "address", "name": name} for name in ("left", "right")]}
MARKERS = {"left": "0x" + "11" * 20, "right": "0x" + "22" * 20}
SELECTOR = bytes.fromhex("01020304")
WORDS = tuple(bytes(12) + bytes.fromhex(marker[2:]) for marker in MARKERS.values())
PAYLOAD = SELECTOR + b"".join(WORDS)
PINS = {"producer_sha256": "a" * 64, "consumer_sha256": "b" * 64}


@pytest.mark.parametrize(("payload", "verdict", "roles"), [
    (PAYLOAD, "matches", ("left", "right")),
    (SELECTOR + WORDS[1] + WORDS[0], "drift", ("right", "left")),
    (SELECTOR + WORDS[0] * 2, "drift", ("left", "left")),
    (b"abcd" + PAYLOAD[4:], "unknown", ()),
    (PAYLOAD[:-1], "unknown", ()),
    (PAYLOAD + bytes(32), "unknown", ()),
    (SELECTOR + b"Z" + PAYLOAD[5:], "unknown", ()),
    (SELECTOR + bytes(32) + WORDS[1], "unknown", ()),
])
def test_observes_only_bound_words(payload, verdict, roles):
    result = compare_address_roles(ABI, SELECTOR, payload, MARKERS, **PINS)
    assert (result.status, result.observed_roles) == (verdict, roles)
    assert (result.producer_sha256, result.consumer_sha256) == tuple(PINS.values())


@pytest.mark.parametrize("change", ["unbound", "duplicate", "wrong_type", "mutable", "pin",
                                    "equal_values", "bad_marker", "unnamed"])
def test_ambiguous_pairings_and_shapes_abstain(change):
    abi, markers, pins = deepcopy(ABI), dict(MARKERS), dict(PINS)
    if change == "unbound":
        del markers["left"]
    elif change == "duplicate":
        abi["inputs"][1]["name"] = "left"
    elif change == "wrong_type":
        abi["inputs"][0]["type"] = "address[]"
    elif change == "mutable":
        abi["stateMutability"] = "payable"
    elif change == "pin":
        pins["consumer_sha256"] = "unknown"
    elif change == "equal_values":
        markers["right"] = markers["left"]
    elif change == "bad_marker":
        markers["left"] = "0x123"
    else:
        abi["inputs"][0]["name"] = ""
    assert compare_address_roles(abi, SELECTOR, PAYLOAD, markers, **pins).status == "unknown"
