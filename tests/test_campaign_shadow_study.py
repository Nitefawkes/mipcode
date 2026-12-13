"""Synthetic sensitivity, separate from observed precision."""
import ast
from collections import Counter

import pytest

from experiments.codec_safety.participants import PARAMETERS, inspect_tree


def classify(source, candidate=True):
    return [(alert.rule, alert.weight)
            for alert in inspect_tree(ast.parse(source), candidate, Counter())]


@pytest.mark.parametrize("name", sorted(PARAMETERS))
def test_control_weighting(name):
    source = f"def send({name}): return next_call({name}=1)"
    assert classify(source) == [("safety_parameter", 3)]
    assert classify(source.replace("=1", "=" + name)) == []
    omitted = f"def deliver({name}=1): return {name}\ndef send({name}): return deliver()"
    assert classify(omitted) == [("safety_parameter", 2)]
    stub = f"def send({name}): pass"
    assert classify(stub, False) == [("safety_parameter", 1)]
    assert classify(stub) == []


def test_same_call_duplicate_and_intentional_repetition():
    source = "def pair(a,b): return a,b\ndef emit(a,b): return pair(a,a)"
    assert classify(source) == [("duplicate_argument", 1)]
    assert not classify(source.replace("pair(a,a)", "pair(a,b)"))
    assert not classify("def square(x): return area(x,x)")


@pytest.mark.parametrize("source", [
    "def encode(x): return pack('>i', x)\ndef decode(data): return unpack('<i', data)",
    "def encode(x,y): return {'x':x, 'y':y}\ndef decode(d): return d['x'],d['z']",
])
def test_representation_mismatch(source):
    assert classify(source) == [("codec_drift", 1)]
    assert not classify(source.replace("<i", ">i").replace("'z'", "'y'"))



@pytest.mark.parametrize("name", sorted(PARAMETERS))
def test_owned_behavioral_control_and_reference(name):
    # Only fixed, locally authored functions. No corpus text is executed.
    source = f"def deliver({name}=0): return {name}\ndef send({name}): return deliver({name}=1)"
    for body, expected, alert in ((source, 1, True), (source.replace("=1)", "=" + name + ")"), 7, False)):
        namespace = {"__builtins__": {}}
        exec(body, namespace)
        assert namespace["send"](7) == expected
        assert bool(classify(body)) is alert


def test_owned_codec_and_duplicate_behavioral_controls():
    from struct import pack, unpack

    codec = "def encode(x): return pack('>i', x)\ndef decode(data): return unpack('<i', data)[0]"
    pair = "def pair(a,b): return a,b\ndef emit(a,b): return pair(a,a)"
    for mutant in (True, False):
        namespace = {"__builtins__": {}, "pack": pack, "unpack": unpack}
        source = codec + "\n" + pair
        if not mutant:
            source = source.replace("<i", ">i").replace("pair(a,a)", "pair(a,b)")
        exec(source, namespace)
        assert (namespace["decode"](namespace["encode"](42)) != 42) is mutant
        assert (namespace["emit"](1, 2) != (1, 2)) is mutant
        assert len(classify(source)) == (2 if mutant else 0)


def test_frozen_review_integrity():
    from experiments.codec_safety.score import score

    for prefix, n in (("", 302), ("supplement_", 188)):
        rules = score(prefix)["rules"]
        assert sum(r["baseline"]["alerts"] for r in rules.values()) == n
        assert all(r["candidate"]["precision"] is None and not r["candidate"]["admit"]
                   for r in rules.values())
