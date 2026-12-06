"""Two-sided mutation controls over an owned two-byte record format."""
import ast
import hashlib
import struct

from .delta import audit_workspace


ORIGINAL = """def pack_record(first, second=0):
    return bytes((first, second))


def serialize(first, second=0):
    return pack_record(first, second=second)
"""


def generate_sources():
    for mutation in ("original", "drop_forwarded_field", "swap_fields", "equivalent_container"):
        tree = ast.parse(ORIGINAL)
        pack_return = tree.body[0].body[0].value
        wrapper_call = tree.body[1].body[0].value
        if mutation == "drop_forwarded_field":
            wrapper_call.keywords.clear()
        elif mutation == "swap_fields":
            pack_return.args[0].elts.reverse()
        elif mutation == "equivalent_container":
            pack_return.args[0] = ast.List(elts=pack_return.args[0].elts, ctx=ast.Load())
        yield mutation, ast.unparse(ast.fix_missing_locations(tree)) + "\n"


def evaluate_mutants():
    rows = []
    for mutation, source in generate_sources():
        namespace = {"__builtins__": {"bytes": bytes}}
        exec(compile(source, "<owned-record-control>", "exec"), namespace)
        encode = namespace["serialize"]
        differences, witness = 0, None
        for first in range(256):
            for second in range(256):
                expected = struct.pack(">BB", first, second)
                actual = encode(first, second)
                if actual != expected:
                    differences += 1
                    if witness is None:
                        witness = {"inputs": [first, second], "expected_hex": expected.hex(), "observed_hex": actual.hex()}
        findings = audit_workspace({"codec.py": source})
        rules = sorted({f.detector for f in findings})
        equivalent = mutation in {"original", "equivalent_container"}
        guard_passed = (not rules if equivalent else
                        "delegating_wrapper_review" in rules if mutation == "drop_forwarded_field" else True)
        rows.append({"id": mutation, "sha256": hashlib.sha256(source.encode()).hexdigest(),
                     "inputs": 65536, "different_outputs": differences, "witness": witness,
                     "detectors": rules, "detector_gate": "exploratory" if mutation == "swap_fields" else "required",
                     "passed": (differences == 0) == equivalent and guard_passed})
    return {"domain": "two unsigned bytes, ordered serialization", "cases": rows,
            "all_passed": all(r["passed"] for r in rows)}
