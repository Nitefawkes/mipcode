"""Check which named address inputs occur in a recorded ABI encoding.

The caller supplies a paired function ABI, its four-byte selector and labeled
input markers. The verdict describes this encoding of a read-only function.
"""
import re
from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class ABIObservation:
    status: str
    observed_roles: tuple[str, ...]
    reason: str
    producer_sha256: str | None
    consumer_sha256: str | None


def compare_address_roles(function, selector: bytes, payload: bytes, markers: Mapping, *,
                          producer_sha256: str | None, consumer_sha256: str | None) -> ABIObservation:
    """Pairing hashes identify caller-supplied artifacts, not deployed contracts."""
    def unknown(reason):
        return ABIObservation("unknown", (), reason, producer_sha256, consumer_sha256)

    if not all(isinstance(pin, str) and re.fullmatch(r"[a-f0-9]{64}", pin)
               for pin in (producer_sha256, consumer_sha256)):
        return unknown("requires SHA-256 pins for both artifacts")
    if (not isinstance(function, Mapping) or function.get("type") != "function" or
            function.get("stateMutability") not in ("view", "pure")):
        return unknown("requires a read-only function ABI")
    inputs = function.get("inputs")
    if not isinstance(inputs, list) or not inputs or not all(
        isinstance(slot, Mapping) and slot.get("type") == "address" and
        isinstance(slot.get("name"), str) and slot["name"] for slot in inputs
    ):
        return unknown("requires named static address parameters")
    roles = tuple(slot["name"] for slot in inputs)
    if len(set(roles)) != len(roles) or set(roles) != set(markers):
        return unknown("requires a unique input marker for every declared role")
    if len(selector) != 4 or payload[:4] != selector or len(payload) != 4 + 32 * len(roles):
        return unknown("unexpected selector or length")
    lookup = {}
    for name, address in markers.items():
        if not isinstance(address, str) or not re.fullmatch(r"0x[0-9a-fA-F]{40}", address):
            return unknown("invalid address marker")
        lookup[bytes.fromhex(address[2:])] = name
    if len(lookup) != len(roles):
        return unknown("equal input values cannot distinguish roles")
    observed = []
    for offset in range(4, len(payload), 32):
        word = payload[offset:offset + 32]
        if any(word[:12]) or word[12:] not in lookup:
            return unknown("unrecognized or noncanonical address word")
        observed.append(lookup[word[12:]])
    return ABIObservation("matches" if tuple(observed) == roles else "drift", tuple(observed),
                          "compared distinct input markers with declared slot order", producer_sha256, consumer_sha256)
