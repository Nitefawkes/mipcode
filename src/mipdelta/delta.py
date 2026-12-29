from __future__ import annotations

import ast
import builtins
import io
import re
import tokenize
from dataclasses import dataclass
from typing import Iterable, Mapping, Sequence

from .cache import FactCache
from .facts import _is_logging_call, callable_stores, parse_file
from .model import CallFact, ClassFact, FileFacts, Finding, FunctionFact, ObservedCallEdge
from .resolve import (
    MutableResolutionIndex,
    build_index,
    resolve_call_with_provenance,
    value_refers_to_target,
)
from .signatures import call_head_is_parameter, signature_review_reason
from .stubs import parse_stub_tree

_DETECTOR_PRIORITY = {
    "required_keyword_missing": 1,
    "call_signature_review": 1,
    "removed_callable_review": 1,
    "try_catch_sink_review": 2,
    "callback_binding_review": 2,
    "override_signature_review": 3,
    "override_modifier_review": 3,
    "sibling_guard_asymmetry": 3,
    "anchor_sibling_constraint_asymmetry": 3,
    "fork_dropped_guard": 2,
    "fork_dropped_sync": 3,
    "fork_sync_order_shift": 3,
    "fork_rounding_shift": 3,
    "fork_safety_param_weakened": 3,
    "return_contract_review": 4,
    "exception_contract_review": 5,
    "delegating_wrapper_review": 6,
    "parameter_sink_review": 7,
    "state_sink_review": 8,
    "parameter_truthiness_review": 8,
    "state_field_review": 9,
    "optional_keyword_contract": 10,
}

# Detectors that report only when a caller names them.
# Target 10 frozen prospective shadow study (Dec 13-20, 2026; 60 paired revisions, finished=true, gate=true):
# - state_field_review: verdict `archive_zero_hits` (0/60 hits). Formally archived; retained only as a
#   legacy opt-in key for historical replay compatibility.
# - callback_binding_review: 1/60 hit (adjudicated false_positive on panxxpan/tela-h3-studio).
#   Across earlier held-out rounds 22 of 23 reports were false. Kept opt-in/parked.
# - parameter_truthiness_review: 1/60 hit (adjudicated false_positive on panxxpan/tela-h3-studio).
#   Upstream code routinely tests a None-default parameter by truth value on purpose. Kept opt-in/parked.
# removed_callable_review was opt-in for one round and is on again: its false reports were
# names still bound in the same scope, which it now recognizes.
OPT_IN_DETECTORS = frozenset({"parameter_truthiness_review", "callback_binding_review", "state_field_review"})


def enabled_detectors(enable: Iterable[str]) -> frozenset[str]:
    """Validate a request for opt-in detectors."""
    if isinstance(enable, str):
        enable = (enable,)
    names = frozenset(enable)
    unknown = sorted(names - OPT_IN_DETECTORS)
    if unknown:
        raise ValueError(
            f"Not an opt-in detector: {', '.join(unknown)}. Available: {', '.join(sorted(OPT_IN_DETECTORS))}"
        )
    return names


_PROVENANCE_TAG = {
    "observed_runtime": "rt-obs",
    "static_ast": "static",
    "static_type_candidate": "type-cand",
}


_VENDORED_DIRS = frozenset(
    {
        "vendor",
        "_vendor",
        "vendored",
        "third_party",
        "3rd_party",
        "third-party",
        "3rdparty",
        "extern",
        "external",
        "_click",
        "dependencies",
        "py_modules",
        "site-packages",
    }
)


def is_vendored_path(path: str) -> bool:
    """True for standard third-party vendored trees (vendor/, _vendor/, third_party/, <pkg>/packages/)."""
    parts = [p for p in path.replace("\\", "/").lower().split("/") if p]
    dirs = parts[:-1]
    if any(p in _VENDORED_DIRS for p in dirs):
        return True
    # Nested `<pkg>/packages/<dep>/...` (requests/packages, urllib3/packages),
    # without excluding top-level monorepo `packages/<subpkg>/...` roots.
    return "packages" in dirs[1:]


_SUPPORT_DIRS = frozenset({"docs", "doc", "examples", "benchmarks", "benches", "script", "scripts", "tasks", "mocks", "mock", "fixtures"})
_TEST_DIRS = frozenset({"test", "tests", "testing", "test_suite"})


def _is_test_path(path: str) -> bool:
    orig_parts = path.replace("\\", "/").split("/")
    parts = [p.lower() for p in orig_parts]
    if any(p in _TEST_DIRS for p in parts[:-1]):
        return True
    leaf = parts[-1] if parts else ""
    orig_leaf = orig_parts[-1] if orig_parts else ""
    return (
        leaf.startswith("test_")
        or leaf.endswith("_test.py")
        or leaf.endswith("_test.rs")
        or leaf == "tests.rs"
        or leaf.endswith(".t.sol")
        or leaf.endswith("_test.sol")
        or (
            orig_leaf.startswith("Test")
            and leaf.endswith(".sol")
            and len(orig_leaf) > 4
            and not orig_leaf[4].islower()
        )
        or orig_leaf in {"Test.sol", "Tests.sol"}
        or (
            orig_leaf.endswith(("Test.sol", "Tests.sol"))
            and len(orig_leaf) > (8 if orig_leaf.endswith("Test.sol") else 9)
        )
        or leaf == "conftest.py"
    )


def _is_mock_dir(segment: str) -> bool:
    return (
        segment in {"mock", "mocks"}
        or segment.endswith(("-mock", "-mocks", "_mock", "_mocks"))
        or segment.startswith(("mock-", "mocks-", "mock_", "mocks_"))
    )


def _path_tier(path: str) -> int:
    """Risk tier for a path: 0 = production source, 1 = docs/examples/scripts/mocks, 2 = tests."""
    if _is_test_path(path):
        return 2
    parts = [p for p in path.replace("\\", "/").lower().split("/") if p]
    if not parts:
        return 0
    leaf = parts[-1]
    if (
        parts[0] in _SUPPORT_DIRS
        or (len(parts) > 1 and any(p in _SUPPORT_DIRS or _is_mock_dir(p) for p in parts[:-1]))
        or (len(parts) == 1 and _is_mock_dir(parts[0]))
        or leaf in {"tasks.py", "mocks.py"}
        or leaf.endswith(".s.sol")
        or leaf.endswith("mock.sol")
        or leaf.startswith("mock_")
        or leaf.endswith("_mock.py")
        or leaf.endswith("_mocks.py")
        or leaf.endswith("_mock.rs")
        or leaf.endswith("_mocks.rs")
    ):
        return 1
    return 0


def _is_single_underscore_private(name: str) -> bool:
    return name.startswith("_") and not (name.startswith("__") and name.endswith("__"))


def _is_private_path(path: str) -> bool:
    parts = [p for p in path.replace("\\", "/").split("/") if p]
    if not parts:
        return False
    for directory in parts[:-1]:
        if _is_single_underscore_private(directory):
            return True
    stem = parts[-1].rsplit(".", 1)[0]
    return _is_single_underscore_private(stem)


def _is_private_symbol(symbol: str) -> bool:
    leaf = symbol.rsplit(".", 1)[-1]
    return _is_single_underscore_private(leaf)


CONFIDENCE_RANK: dict[str, int] = {
    "low": 0,
    "candidate": 1,
    "medium": 2,
    "high": 3,
}


def filter_findings_by_confidence(
    findings: Sequence[Finding],
    min_confidence: str = "candidate",
) -> tuple[list[Finding], int]:
    """Filter findings to those at or above `min_confidence` tier.

    Returns `(kept_findings, filtered_out_count)`.
    """
    if min_confidence not in CONFIDENCE_RANK:
        valid = ", ".join(sorted(CONFIDENCE_RANK))
        raise ValueError(f"Unknown min_confidence {min_confidence!r}; expected one of: {valid}")
    threshold = CONFIDENCE_RANK[min_confidence]
    kept: list[Finding] = []
    filtered_out = 0
    for finding in findings:
        rank = CONFIDENCE_RANK.get(finding.confidence, CONFIDENCE_RANK["candidate"])
        if rank >= threshold:
            kept.append(finding)
        else:
            filtered_out += 1
    return kept, filtered_out


def confidence_tier_counts(findings: Sequence[Finding]) -> dict[str, int]:
    """Count findings across canonical confidence tiers."""
    counts = {"high": 0, "medium": 0, "candidate": 0, "low": 0}
    for finding in findings:
        tier = finding.confidence if finding.confidence in counts else "candidate"
        counts[tier] += 1
    return counts


def finding_rank_key(finding: Finding) -> tuple:
    """Deterministic risk-stratified sort key preventing low-leverage tail clipping."""
    return (
        _path_tier(finding.path),
        _DETECTOR_PRIORITY.get(finding.detector, 99),
        0 if finding.confidence == "high" else (1 if finding.confidence == "candidate" else 2),
        0
        if finding.resolution_source == "observed_runtime"
        else (1 if finding.resolution_source == "static_ast" else 2),
        1 if _is_private_path(finding.path) else 0,
        1 if _is_private_symbol(finding.symbol) else 0,
        finding.path,
        finding.start_line,
        finding.symbol,
    )


def _required_kwonly(function: FunctionFact | None) -> set[str]:
    if function is None:
        return set()
    return {
        parameter.name
        for parameter in function.parameters
        if parameter.kind == "kwonly" and parameter.default is None
    }


def _parameter_map(function: FunctionFact | None):
    return {p.name: p for p in function.parameters} if function else {}


def _has_kwarg(function: FunctionFact | None) -> bool:
    return bool(function and any(p.kind == "kwarg" for p in function.parameters))


def _constructor_pair_reads(function: FunctionFact, parameter: str, facts: FileFacts | None) -> bool:
    """__new__ and __init__ receive the same arguments; either one may consume a parameter."""
    if facts is None or function.class_qualname is None or function.name not in {"__new__", "__init__"}:
        return False
    cls = facts.classes.get(function.class_qualname)
    partner = cls.methods.get("__init__" if function.name == "__new__" else "__new__") if cls else None
    return partner is not None and parameter in partner.local_name_reads


def _resolve_import_module(cls_file: FileFacts, raw_base: str) -> str | None:
    short = raw_base.split(".")[-1]
    imp = cls_file.imports.get(short)
    if imp is None and "." in raw_base:
        imp = cls_file.imports.get(raw_base.split(".")[0])
    if imp is None:
        return None
    mod = imp[0]
    if not mod:
        return None
    if mod.startswith("."):
        dots = len(mod) - len(mod.lstrip("."))
        rest = mod.lstrip(".")
        pkg_parts = cls_file.module.split(".")
        if dots >= len(pkg_parts):
            return rest or None
        prefix_parts = pkg_parts[:-dots]
        return ".".join([*prefix_parts, rest]) if rest else ".".join(prefix_parts)
    return mod


def _import_excludes_base_class(cls_file: FileFacts | None, raw_base: str, base_cls: ClassFact) -> bool:
    if cls_file is None or base_cls.path == cls_file.path:
        return False
    resolved_mod = _resolve_import_module(cls_file, raw_base)
    if not resolved_mod:
        return False
    base_mod = base_cls.module
    if (
        base_mod == resolved_mod
        or base_mod.endswith("." + resolved_mod)
        or resolved_mod.endswith("." + base_mod)
        or base_mod.startswith(resolved_mod + ".")
    ):
        return False
    return True


def _nearest_base_method(
    cls: ClassFact, method: str, index: MutableResolutionIndex
) -> tuple[FunctionFact | None, bool]:
    """The closest workspace base definition of a method, and whether every base was resolved."""
    seen: set[str] = set()
    resolved = True
    level: list[tuple[FileFacts | None, str]] = [(index.files.get(cls.path), base) for base in cls.bases]
    while level:
        following: list[tuple[FileFacts | None, str]] = []
        for owner_file, raw_base in level:
            name = raw_base.split(".")[-1]
            if name in seen or name == "object":
                continue
            seen.add(name)
            bases = index.classes_by_short.get(name)
            if not bases:
                resolved = False
                continue
            matched_any = False
            for base in bases.values():
                if _import_excludes_base_class(owner_file, raw_base, base):
                    continue
                matched_any = True
                if method in base.methods:
                    return base.methods[method], True
                base_file = index.files.get(base.path)
                following.extend((base_file, item) for item in base.bases)
            if not matched_any:
                resolved = False
        level = following
    return None, resolved


def _unread_parameter_is_expected(
    function: FunctionFact, parameter: str, facts: FileFacts | None, index: MutableResolutionIndex
) -> bool:
    """A new parameter can go unread where the signature is fixed by something else.

    Protocol methods, nested callbacks, and trivial hooks accept arguments they do not
    use. An override is still reported when the method it overrides consumes the
    parameter, or ignores it in a body that does real work.
    """
    if function.name.startswith("__") and function.name.endswith("__") and function.name != "__init__":
        return True
    if any(name in {"task", "ctask"} for name in function.decorator_names) and (
        parameter in {"ctx", "c", "context"}
        or bool(function.parameters and function.parameters[0].name == parameter)
    ):
        return True
    expected = f"{function.class_qualname}.{function.name}" if function.class_qualname else function.name
    if function.qualname != expected:
        # Nested functions are usually callbacks whose caller fixes the arguments.
        return True
    cls = facts.classes.get(function.class_qualname) if facts and function.class_qualname else None
    if cls is None:
        return False
    base, resolved = _nearest_base_method(cls, function.name, index)
    if base is not None:
        return parameter not in base.local_name_reads and not base.own_calls
    overridden = any(function.name in child.methods for child in index.subclasses_of(cls.name))
    # A hook, or a method that an unresolved base may declare, is expected to ignore
    # arguments only when its body does no work of its own.
    return (overridden or not resolved) and not function.own_calls


def _default_value(default: str | None, facts: FileFacts | None) -> str | None:
    """A default's text, with a reference to a module constant replaced by its value."""
    if default is None or facts is None:
        return default
    return facts.constant_defaults.get(default, default)


def _still_bound(old: FunctionFact, new_file: FileFacts | None) -> bool:
    """The scope that declared the removed name still assigns it something that could be called.

    An alias, a value returned by a helper, or a bound method stored on the instance keeps
    callers working. A literal, a loop variable, or a `del` does not.
    """
    if new_file is None:
        return False
    if old.qualname == old.name:
        return old.name in new_file.module_name_stores
    if old.class_qualname is not None and old.qualname == f"{old.class_qualname}.{old.name}":
        cls = new_file.classes.get(old.class_qualname)
        return cls is not None and old.name in cls.assigned_names
    owner = new_file.functions.get(old.qualname.rsplit(".", 1)[0])
    node = owner._ast_node if owner is not None else None
    return isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and old.name in callable_stores(node.body)


def _named_class_has_method(fn: FunctionFact, old: FunctionFact, call: CallFact, caller: FileFacts) -> bool:
    """The call names a class in the removed method's module, and that class has the method."""
    if fn.module != old.module or fn.name != old.name or fn.class_qualname is None:
        return False
    if len(call.callee_chain) < 2:
        return False
    receiver = call.callee_chain[-2]
    alias = caller.imports.get(receiver)
    return fn.class_qualname.rsplit(".", 1)[-1] == (alias[1] if alias and alias[1] else receiver)


def _class_may_inherit(cls: ClassFact, method: str, index: MutableResolutionIndex) -> bool:
    """A base class provides the method, or a base outside the workspace might."""
    seen: set[str] = set()
    pending = [base.split(".")[-1] for base in cls.bases]
    while pending:
        name = pending.pop()
        if name in seen or name == "object":
            continue
        seen.add(name)
        bases = index.classes_by_short.get(name)
        if not bases:
            return True
        for base in bases.values():
            if method in base.methods:
                return True
            pending.extend(item.split(".")[-1] for item in base.bases)
    return False


def _field_tokens(name: str) -> tuple[str, ...]:
    return tuple(
        token[:-1] if len(token) > 3 and token.endswith("s") else token
        for token in name.strip("_").lower().split("_")
        if token
    )


def _is_plural(name: str) -> bool:
    return name.rstrip("_").lower().endswith("s")


def _fields_share_stem(added: str, existing: str) -> bool:
    """Two attributes look like parallel state: limits/limit, or observers/_observer_minimum_levels."""
    first, second = _field_tokens(added), _field_tokens(existing)
    if not first or not second:
        return False
    if added.strip("_") == existing.strip("_"):
        # `_form` backing a `form` property is one field, not parallel state.
        return False
    if first == second:
        return True
    shorter, longer = sorted((first, second), key=len)
    # A longer name extending a collection's name is treated as a parallel collection.
    return longer[: len(shorter)] == shorter and _is_plural(added) and _is_plural(existing)


_BUILTIN_EXCEPTION_ANCESTORS = {
    name: frozenset(base.__name__ for base in value.__mro__ if base is not object)
    for name, value in vars(builtins).items()
    if isinstance(value, type) and issubclass(value, BaseException)
}
_MAX_EXCEPTION_HOPS = 1


def _exception_ancestors(name: str, index: MutableResolutionIndex) -> tuple[frozenset[str], bool]:
    """Class names an exception is an instance of, and whether every base was resolved."""
    seen: set[str] = set()
    resolved = True
    pending = [name]
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        classes = index.classes_by_short.get(current)
        if classes:
            # A workspace class shadows a builtin of the same name.
            for cls in classes.values():
                pending.extend(base.split(".")[-1] for base in cls.bases)
        elif current in _BUILTIN_EXCEPTION_ANCESTORS:
            seen |= _BUILTIN_EXCEPTION_ANCESTORS[current]
        else:
            resolved = False
    return frozenset(seen), resolved


def _uncaught_exceptions(
    raised: Iterable[str], caught: Iterable[str], index: MutableResolutionIndex
) -> list[str]:
    """Raised names that no handler accepts. Abstains where the class relationship is unknown."""
    handlers: set[str] = set()
    handlers_in_workspace = True
    for name in caught:
        if name in index.classes_by_short:
            handlers.add(name)
            continue
        handlers_in_workspace = False
        # IOError and EnvironmentError are aliases whose class name is OSError.
        handlers.add(getattr(builtins, name).__name__ if name in _BUILTIN_EXCEPTION_ANCESTORS else name)
    uncaught = []
    for name in sorted(raised):
        ancestors, resolved = _exception_ancestors(name, index)
        if ancestors & handlers:
            continue
        if not resolved and not handlers_in_workspace:
            # An external exception may derive from an external or builtin handler class.
            continue
        uncaught.append(name)
    return uncaught


def _exception_contract_findings(
    old: FunctionFact, new: FunctionFact, index: MutableResolutionIndex
) -> tuple[list[Finding], int]:
    """Narrow handlers that a newly raised exception passes, at the call and one unguarded caller above it."""
    added = new.raised_exceptions - old.raised_exceptions
    if not added:
        return [], 0
    added_params = set(_parameter_map(new)) - set(_parameter_map(old))
    positional_slots = [
        p.name for p in new.parameters if p.kind in {"posonly", "positional"} and p.name not in {"self", "cls"}
    ]
    findings: list[Finding] = []
    inspected = 0
    visited = {(new.path, new.qualname)}
    frontier: list[tuple[FunctionFact, frozenset[str]]] = [(new, frozenset(added))]
    for hop in range(_MAX_EXCEPTION_HOPS + 1):
        next_frontier: list[tuple[FunctionFact, frozenset[str]]] = []
        for target, exceptions in frontier:
            for caller_facts, call in index.calls_for_callee(target.name):
                inspected += 1
                if call.under_broad_except:
                    continue
                resolved = resolve_call_with_provenance(call, caller_facts, index)
                provenance = next(
                    (prov for item, prov in resolved if item.path == target.path and item.qualname == target.qualname),
                    None,
                )
                if provenance is None:
                    continue
                if hop and (provenance != "static_ast" or len(resolved) != 1):
                    # Propagation follows only calls with one source-resolved target.
                    continue
                effective = set(exceptions)
                if hop == 0 and added_params and not (added_params & set(call.keyword_names)) and not call.has_kwargs:
                    effective -= {"ValueError", "TypeError"}
                if hop == 0 and added_params and not (call.has_kwargs or call.has_varargs):
                    omitted = {
                        name
                        for name in added_params - set(call.keyword_names)
                        if name not in positional_slots[: call.positional_count]
                    }
                    # A raise reached only through a test of a new parameter needs that parameter.
                    effective = {
                        name
                        for name in effective
                        if not all(
                            omitted & set(guards)
                            for raised, guards in new.guarded_raises
                            if raised == name
                        )
                        or not any(raised == name for raised, _ in new.guarded_raises)
                    }
                if not effective:
                    continue
                caught = call.enclosing_caught_exceptions
                uncaught = _uncaught_exceptions(effective, caught, index) if caught else sorted(effective)
                if not uncaught:
                    continue
                if caught:
                    names = ", ".join(uncaught)
                    handlers = ", ".join(caught)
                    detail = (
                        f"{new.qualname} newly raises {names}, bypassing caller try/except ({handlers})"
                        if hop == 0
                        else f"{new.qualname} newly raises {names}, which propagates through "
                        f"{target.qualname} past caller try/except ({handlers})"
                    )
                    findings.append(
                        Finding(
                            "exception_contract_review",
                            new.qualname,
                            caller_facts.path,
                            call.line,
                            call.line,
                            "candidate",
                            (detail,),
                            provenance,
                        )
                    )
                owner = caller_facts.functions.get(call.owner_function or "")
                if hop < _MAX_EXCEPTION_HOPS and owner is not None and (owner.path, owner.qualname) not in visited:
                    visited.add((owner.path, owner.qualname))
                    next_frontier.append((owner, frozenset(uncaught)))
        frontier = next_frontier
        if not frontier:
            break
    return findings, inspected


def deduplicate_findings(findings: Iterable[Finding]) -> list[Finding]:
    unique: dict[tuple, Finding] = {}
    for row in findings:
        if row.detector == "state_field_review":
            key = (row.detector, row.symbol, row.path, row.start_line, row.end_line)
            existing = unique.get(key)
            if existing:
                evidence = tuple(sorted(set((*existing.evidence, *row.evidence))))
                unique[key] = Finding(
                    row.detector,
                    row.symbol,
                    row.path,
                    row.start_line,
                    row.end_line,
                    row.confidence,
                    evidence,
                    row.resolution_source,
                )
            else:
                unique[key] = row
        else:
            key = (row.detector, row.symbol, row.path, row.start_line, row.evidence)
            unique[key] = row
    return sorted(unique.values(), key=lambda r: (r.path, r.start_line, r.detector, r.symbol))


def rank_findings(findings: Iterable[Finding]) -> list[Finding]:
    """Deterministic risk-stratified ranking prioritizing production seams over support/test files."""
    deduped = deduplicate_findings(findings)
    return sorted(deduped, key=finding_rank_key)


def summarize_actual_delta(
    before_changed: Mapping[str, FileFacts | None],
    after_changed: Mapping[str, FileFacts],
    *,
    opened: Iterable[object] = (),
    discharged: Iterable[object] = (),
    open_obligations: Iterable[object] | None = None,
    findings: Iterable[Finding] = (),
) -> dict[str, object]:
    """Synthesize a deterministic canonical structural delta tuple from AST facts and obligations.

    Emits exact ground-truth mutations without trusting agent prose or commit messages:
    `{mutated_signatures, new_raises, opened_obligations, discharged_obligations, open_count}`.
    """
    mutated_signatures: list[str] = []
    new_raises: list[str] = []

    for path in sorted(before_changed.keys() | after_changed.keys(), key=lambda p: (_path_tier(p), p)):
        if is_vendored_path(path):
            continue
        old_file = before_changed.get(path)
        new_file = after_changed.get(path)
        if new_file is not None and new_file.parse_error is not None:
            continue
        old_map = old_file.functions if old_file and old_file.parse_error is None else {}
        new_map = new_file.functions if new_file else {}
        for qualname in sorted(old_map.keys() | new_map.keys()):
            old = old_map.get(qualname)
            new = new_map.get(qualname)
            if old is not None and new is None:
                mutated_signatures.append(f"{path}::{qualname} (removed)")
                continue
            if old is None and new is not None:
                if _required_kwonly(new):
                    mutated_signatures.append(f"{path}::{qualname} (added_required_kwonly)")
                continue
            if old is None or new is None:
                continue
            tags: list[str] = []
            if old.parameters != new.parameters:
                tags.append("params_changed")
            if old.is_async != new.is_async:
                tags.append("async_changed")
            if (
                old.return_tuple_arities != new.return_tuple_arities
                or old.has_explicit_none_return != new.has_explicit_none_return
            ):
                tags.append("return_changed")
            if tags:
                mutated_signatures.append(f"{path}::{qualname} ({','.join(tags)})")
            added_exc = sorted(new.raised_exceptions - old.raised_exceptions)
            for exc_name in added_exc:
                new_raises.append(f"{path}::{qualname} +{exc_name}")

    def _id_of(item: object) -> str:
        item_id = getattr(item, "id", None)
        if isinstance(item_id, str) and item_id:
            return item_id
        if isinstance(item, Finding):
            return f"{item.path}:{item.start_line}:{item.detector}:{item.symbol}"
        return str(item)

    opened_ids = [_id_of(item) for item in opened]
    discharged_ids = [_id_of(item) for item in discharged]
    if open_obligations is not None:
        open_count = sum(1 for _ in open_obligations)
    else:
        open_count = len(deduplicate_findings(findings))

    return {
        "mutated_signatures": mutated_signatures,
        "new_raises": new_raises,
        "opened_obligations": opened_ids,
        "discharged_obligations": discharged_ids,
        "open_count": open_count,
    }


def format_advisory(findings: Iterable[Finding], *, max_bytes: int = 250, max_items: int = 3) -> str:
    """Format ranked candidate findings into a bounded post-write advisory string (0 bytes when empty).

    Collapses identical `(path, start_line, detector, symbol, resolution_source)` sites with `(xN)`
    so multi-parameter drops on one line do not crowd out distinct sites inside the byte budget.
    """
    ranked = rank_findings(findings)
    if not ranked:
        return ""
    grouped: list[tuple[Finding, int]] = []
    group_index: dict[tuple[str, int, str, str, str], int] = {}
    for row in ranked:
        key = (row.path, row.start_line, row.detector, row.symbol, row.resolution_source)
        pos = group_index.get(key)
        if pos is None:
            group_index[key] = len(grouped)
            grouped.append((row, 1))
        else:
            lead, count = grouped[pos]
            grouped[pos] = (lead, count + 1)

    header = "[mip-delta]"
    items: list[str] = []
    total_count = len(ranked)
    shown_count = 0
    for row, count in grouped[:max_items]:
        tag = _PROVENANCE_TAG.get(row.resolution_source, "cand")
        mult = f" (x{count})" if count > 1 else ""
        item = f"{row.path}:{row.start_line} {row.detector}[{tag}] {row.symbol}{mult}"
        candidate_text = header + " " + "; ".join([*items, item])
        next_shown = shown_count + count
        if total_count > next_shown:
            rem = total_count - next_shown
            if len((candidate_text + f" (+{rem})").encode("utf-8")) > max_bytes:
                if not items:
                    trimmed = candidate_text.encode("utf-8")[: max(0, max_bytes - 3)].decode("utf-8", errors="ignore")
                    return trimmed + "..."
                break
        elif len(candidate_text.encode("utf-8")) > max_bytes:
            if not items:
                trimmed = candidate_text.encode("utf-8")[: max(0, max_bytes - 3)].decode("utf-8", errors="ignore")
                return trimmed + "..."
            break
        items.append(item)
        shown_count = next_shown
    rem = total_count - shown_count
    suffix = f" (+{rem})" if rem > 0 else ""
    out = header + " " + "; ".join(items) + suffix
    if len(items) == 1 and rem == 0 and total_count == 1 and ranked[0].evidence:
        with_ev = f"{out} ({ranked[0].evidence[0]})"
        if len(with_ev.encode("utf-8")) <= max_bytes:
            out = with_ev
    if len(out.encode("utf-8")) > max_bytes:
        out = out.encode("utf-8")[: max(0, max_bytes - 3)].decode("utf-8", errors="ignore") + "..."
    return out


def _call_forwards_param(call: CallFact, parameter: str, target_pos: Iterable[str] = ()) -> bool:
    """True when `parameter` reaches `call` directly, via kwargs, positionally, or via local def-use."""
    return (
        parameter in call.keyword_names
        or call.has_kwargs
        or parameter in call.value_names
        or parameter in call.forwarded_params
        or parameter in tuple(target_pos)[: call.positional_count]
    )


def _sibling_forwards_param(
    fn: FunctionFact, target_name: str, parameter: str, target_pos: Iterable[str] = ()
) -> bool:
    return any(
        sibling.callee_name == target_name and _call_forwards_param(sibling, parameter, target_pos)
        for sibling in fn.own_calls
    )


def _fn_deletes_param(fn: FunctionFact, param: str) -> bool:
    """True when `fn` explicitly executes `del <param>` (intentional suppression)."""
    fn_node = fn._ast_node
    if not isinstance(fn_node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return False
    for node in _iter_own_body_nodes(fn_node):
        if isinstance(node, ast.Delete):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == param:
                    return True
    return False


def _fn_ignores_param(fn: FunctionFact, param: str) -> bool:
    return (
        param in fn.ignored_params
        or _fn_deletes_param(fn, param)
        or _docstring_marks_ignored(fn, param)
        or _param_comment_marks_ignored(fn, param)
    )


def _is_not_implemented_override_stub(fn: FunctionFact) -> bool:
    """True when a method body is only an optional docstring and `raise NotImplementedError(...)`."""
    node = fn._ast_node
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) or not node.body:
        return False
    stmts = list(node.body)
    if (
        stmts
        and isinstance(stmts[0], ast.Expr)
        and isinstance(stmts[0].value, ast.Constant)
        and isinstance(stmts[0].value.value, str)
    ):
        stmts = stmts[1:]
    if not stmts:
        return False
    for stmt in stmts:
        if not isinstance(stmt, ast.Raise) or stmt.exc is None:
            return False
        raised = stmt.exc.func if isinstance(stmt.exc, ast.Call) else stmt.exc
        if isinstance(raised, ast.Name):
            exc_name = raised.id
        elif isinstance(raised, ast.Attribute):
            exc_name = raised.attr
        else:
            return False
        if exc_name != "NotImplementedError":
            return False
    return True


def _is_deprecation_sentinel_default(default_text: str | None) -> bool:
    """True only when a default expression is an explicit deprecation sentinel literal/name/attr."""
    if not default_text or "deprecat" not in default_text.lower():
        return False
    return default_text.startswith(("Constant(value='", 'Constant(value="', "Name(id=", "Attribute("))


def _iter_own_body_nodes(fn_node: ast.FunctionDef | ast.AsyncFunctionDef) -> Iterable[ast.AST]:
    stack: list[ast.AST] = list(reversed(fn_node.body))
    while stack:
        node = stack.pop()
        yield node
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        children = list(ast.iter_child_nodes(node))
        stack.extend(reversed(children))


def _root_name(expr: ast.AST) -> str | None:
    cur = expr
    while isinstance(cur, ast.Attribute):
        cur = cur.value
    return cur.id if isinstance(cur, ast.Name) else None


def _expr_rooted_at_self_or_cls(expr: ast.AST) -> bool:
    cur: ast.AST = expr
    while True:
        if isinstance(cur, ast.Attribute):
            cur = cur.value
        elif isinstance(cur, ast.Call):
            cur = cur.func
        elif isinstance(cur, ast.Subscript):
            cur = cur.value
        elif isinstance(cur, ast.Await):
            cur = cur.value
        else:
            break
    return isinstance(cur, ast.Name) and cur.id in {"self", "cls"}


def _callee_is_leaf_ignoring_param(
    target: FunctionFact,
    param: str,
    index: MutableResolutionIndex,
) -> bool:
    """True when `target` is a concrete leaf that never reads `param` and does not delegate onward."""
    if target.is_stub:
        return False
    if param in target.local_name_reads or param in target.params_with_sink or param in target.field_writes:
        return False
    fn_node = target._ast_node
    if not isinstance(fn_node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return False
    if any(call.callee_name in {"locals", "vars", "eval", "exec"} for call in target.own_calls):
        return False

    calls_in_body: list[ast.Call] = [
        node for node in _iter_own_body_nodes(fn_node) if isinstance(node, ast.Call)
    ]

    for call_node in calls_in_body:
        func = call_node.func
        has_kwarg_splat = any(kw.arg is None for kw in call_node.keywords)
        if isinstance(func, ast.Attribute):
            if isinstance(func.value, ast.Call):
                super_head = func.value.func
                if (isinstance(super_head, ast.Name) and super_head.id == "super") or (
                    isinstance(super_head, ast.Attribute) and super_head.attr == "super"
                ):
                    return False
                if _expr_rooted_at_self_or_cls(func.value) and (
                    func.attr == target.name or has_kwarg_splat
                ):
                    return False
            if func.attr == target.name:
                return False
            if (
                has_kwarg_splat
                and isinstance(func.value, ast.Attribute)
                and _root_name(func.value) in {"self", "cls"}
            ):
                return False
        elif isinstance(func, ast.Name):
            if func.id == target.name:
                return False

    target_file = index.files.get(target.path)
    if target_file is not None:
        for call in target.own_calls:
            for sub_target, _ in resolve_call_with_provenance(call, target_file, index):
                if sub_target.path == target.path and sub_target.qualname == target.qualname:
                    return False
                if any(
                    tp.name == param and tp.name not in {"self", "cls"}
                    for tp in sub_target.parameters
                ):
                    return False

    return True


def analyze_changed_files_in_index(
    before_changed: Mapping[str, FileFacts | None],
    after_changed: Mapping[str, FileFacts],
    index: MutableResolutionIndex,
    *,
    legacy_optional_keyword_all_callers: bool = False,
    enable: Iterable[str] = (),
    is_partial_workspace: bool = False,
    workspace_file_count: int | None = None,
) -> tuple[list[Finding], bool, int]:
    """Core incremental delta analyzer operating strictly on mutated files + MutableResolutionIndex.

    `enable` names detectors from OPT_IN_DETECTORS to run in addition to the default set.
    """
    enabled = enabled_detectors(enable)
    findings: list[Finding] = []
    changed_fns: list[tuple[FunctionFact | None, FunctionFact]] = []
    removed_fns: list[FunctionFact] = []
    changed_nullable_params: dict[tuple[str, str], set[str]] = {}
    added_optional_parameters: list[tuple[FunctionFact, str]] = []
    added_parameters: list[tuple[FunctionFact, str]] = []
    cross_file_triggered = False
    candidate_calls_inspected = 0

    removed_paths = before_changed.keys() - index.files.keys()
    for path in sorted(after_changed.keys() | removed_paths):
        if is_vendored_path(path):
            continue
        old_file = before_changed.get(path)
        new_file = after_changed.get(path)
        if new_file is not None and new_file.parse_error is not None:
            # Editors can temporarily submit incomplete source to DeltaSession.
            continue
        old_map = old_file.functions if old_file else {}
        new_map = new_file.functions if new_file else {}

        for qualname in sorted(old_map.keys() | new_map.keys()):
            old = old_map.get(qualname)
            new = new_map.get(qualname)
            if new is None and old is not None:
                removed_fns.append(old)
                cross_file_triggered = True
                continue
            if new and (
                old is None
                or old.parameters != new.parameters
                or old.is_async != new.is_async
                or (old.source_slice != new.source_slice and old.body_dump != new.body_dump)
            ):
                changed_fns.append((old, new))
                old_params = _parameter_map(old)
                new_params = _parameter_map(new)
                if old is not None and (old.parameters != new.parameters or old.is_async != new.is_async):
                    cross_file_triggered = True
                elif old is None and _required_kwonly(new):
                    cross_file_triggered = True

                for name, parameter in new_params.items():
                    prior = old_params.get(name)
                    if prior is None or prior.kind != parameter.kind or prior.default != parameter.default:
                        if parameter.default == "Constant(value=None)":
                            changed_nullable_params.setdefault((new.path, new.qualname), set()).add(name)
                    if (
                        prior is None
                        and name not in {"self", "cls"}
                        and parameter.kind in {"kwonly", "positional"}
                        and parameter.default is not None
                    ):
                        if not legacy_optional_keyword_all_callers or parameter.kind == "kwonly":
                            added_optional_parameters.append((new, name))
                    if (
                        old is not None
                        and prior is None
                        and name not in {"self", "cls"}
                        and not name.startswith("_")
                        and parameter.kind not in {"vararg", "kwarg"}
                        and len(new.parameters) > len(old.parameters)
                        and not new.is_stub
                        and not _unread_parameter_is_expected(new, name, new_file, index)
                        and not _constructor_pair_reads(new, name, new_file)
                    ):
                        # Abstract declarations and catch-all parameters have no body to read them.
                        added_parameters.append((new, name))

    before_index: MutableResolutionIndex | None = None
    for old in removed_fns:
        new_file = index.files.get(old.path)
        replacement_import = new_file.imports.get(old.name) if new_file and old.qualname == old.name else None
        if replacement_import and replacement_import[1] and replacement_import[0] != old.module:
            # A direct re-export keeps the original import name available.
            continue
        if old.qualname == old.name and any(
            facts.module == old.module and (old.name in facts.imports or "*" in facts.imports)
            for facts in index.files.values()
        ):
            # The module became a package whose __init__ imports the name.
            continue
        surviving_class = new_file.classes.get(old.class_qualname) if new_file and old.class_qualname else None
        if surviving_class is not None and _class_may_inherit(surviving_class, old.name, index):
            continue
        if _still_bound(old, new_file):
            # Rebound as an alias, an unpacked local, or an attribute: the name still resolves.
            continue
        for caller_facts, call in index.calls_for_callee(old.name):
            candidate_calls_inspected += 1
            if call_head_is_parameter(call, caller_facts):
                continue
            current = resolve_call_with_provenance(call, caller_facts, index)
            if any(
                (fn.module == old.module and fn.qualname == old.qualname)
                or (fn.path == caller_facts.path and fn.name == old.name)
                or _named_class_has_method(fn, old, call, caller_facts)
                for fn, _ in current
            ):
                # Still defined, defined under the same name in the caller's own file, or
                # defined on the class the call names after that class was renamed.
                continue
            if before_index is None:
                previous_files = {
                    path: facts for path, facts in index.files.items() if path not in before_changed
                }
                previous_files.update({path: facts for path, facts in before_changed.items() if facts is not None})
                before_index = build_index(previous_files)
            resolved = resolve_call_with_provenance(call, caller_facts, before_index)
            if resolved != ((old, "static_ast"),):
                continue
            findings.append(
                Finding(
                    "removed_callable_review",
                    old.qualname,
                    caller_facts.path,
                    call.line,
                    call.line,
                    "candidate",
                    (f"previous declaration at {old.path}:{old.line} was removed; review this call",),
                    "static_ast",
                )
            )

    for old, new in changed_fns:
        old_required = _required_kwonly(old)
        required_added = _required_kwonly(new) - old_required
        signature_changed = old is not None and (old.parameters != new.parameters or old.is_async != new.is_async)

        # 1. Check the changed signature at resolved calls.
        if required_added or signature_changed:
            cross_file_triggered = True
            for caller_facts, call in index.calls_for_callee(new.name):
                candidate_calls_inspected += 1
                resolved = resolve_call_with_provenance(call, caller_facts, index)
                matched_prov = next(
                    (prov for target, prov in resolved if target.path == new.path and target.qualname == new.qualname),
                    None,
                )
                if matched_prov is None:
                    continue
                missing = required_added - set(call.keyword_names) if not call.has_kwargs else set()
                if missing:
                    names = ", ".join(sorted(missing))
                    findings.append(
                        Finding(
                            "required_keyword_missing",
                            new.qualname,
                            caller_facts.path,
                            call.line,
                            call.line,
                            "candidate",
                            (f"new required keyword(s) {names} may be absent at this call",),
                            matched_prov,
                        )
                    )
                elif old is not None and signature_changed and len(resolved) == 1:
                    reason = signature_review_reason(
                        old,
                        new,
                        call,
                        caller_facts,
                        before_changed.get(caller_facts.path, caller_facts),
                        matched_prov,
                    )
                    if reason:
                        findings.append(
                            Finding(
                                "call_signature_review",
                                new.qualname,
                                caller_facts.path,
                                call.line,
                                call.line,
                                "candidate",
                                (reason,),
                                matched_prov,
                            )
                        )

        # 2. First-class callable / descriptor value bindings
        if old and old.parameters != new.parameters:
            old_params = _parameter_map(old)
            new_params = _parameter_map(new)
            changed_names = {
                name
                for name, parameter in new_params.items()
                if name not in old_params or old_params[name] != parameter
            }
            for caller_facts, call in index.calls_for_value_leaf(new.name):
                candidate_calls_inspected += 1
                owner = caller_facts.functions.get(call.owner_function or "")
                if owner is not None and (
                    new.name in owner.local_name_stores or any(p.name == new.name for p in owner.parameters)
                ):
                    # The name is a parameter or local variable in this scope.
                    continue
                scope = new.qualname.rpartition(".")[0]
                if scope and scope != new.class_qualname:
                    inside = call.owner_function or ""
                    if caller_facts.path != new.path or not (inside == scope or inside.startswith(scope + ".")):
                        # Another function's nested helper of the same name.
                        continue
                if any(value_refers_to_target(value, caller_facts, new) for value in call.value_names):
                    wrapper_adapts = any(
                        wrapped_name == new.name and changed_names <= set(forwarded_keywords)
                        for wrapped_name, forwarded_keywords in call.callback_wrapped_keywords
                    )
                    if wrapper_adapts:
                        continue
                    # Also suppress functools.partial(fn, strict=...) when changed keywords are supplied directly
                    if call.callee_name == "partial" and changed_names <= set(call.keyword_names):
                        continue
                    findings.append(
                        Finding(
                            "callback_binding_review",
                            new.qualname,
                            caller_facts.path,
                            call.line,
                            call.line,
                            "candidate",
                            (f"changed callable {new.name} is passed as a value",),
                            "static_ast",
                        )
                    )

        # 3. Subclass override signature compatibility & default drift
        if new.class_qualname and old and old.parameters != new.parameters:
            base_name = new.class_qualname.split(".")[-1]
            old_params = _parameter_map(old)
            changed_base_params = {
                name: parameter
                for name, parameter in _parameter_map(new).items()
                if name not in old_params or old_params[name] != parameter
            }
            for child in index.subclasses_of(base_name):
                if child.qualname == new.class_qualname and child.path == new.path:
                    continue
                override = child.methods.get(new.name)
                if override is None or _is_not_implemented_override_stub(override):
                    continue
                override_params = _parameter_map(override)
                evidence = []
                for name, base_parameter in changed_base_params.items():
                    override_parameter = override_params.get(name)
                    if override_parameter is None:
                        positional = {"posonly", "positional"}
                        base_slots = [p.name for p in new.parameters if p.kind in positional]
                        override_slots = [p.name for p in override.parameters if p.kind in positional]
                        renamed_in_place = (
                            base_parameter.kind in positional
                            and len(old.parameters) == len(new.parameters)
                            and base_slots.index(name) < len(override_slots)
                        )
                        if not _has_kwarg(override) and not renamed_in_place:
                            evidence.append(f"override may omit changed base parameter {name}")
                        continue
                    incompatible_kinds = (
                        (base_parameter.kind == "posonly" and override_parameter.kind == "kwonly")
                        or (base_parameter.kind == "positional" and override_parameter.kind in {"posonly", "kwonly"})
                        or (base_parameter.kind == "kwonly" and override_parameter.kind == "posonly")
                    )
                    if incompatible_kinds:
                        evidence.append(
                            f"override parameter {name} kind {override_parameter.kind} may not accept base calls ({base_parameter.kind})"
                        )
                    # Equal text is equal, as when an override imports the base's constant.
                    # Otherwise compare values where a module constant makes them known.
                    base_default = _default_value(base_parameter.default, after_changed.get(new.path))
                    if (
                        name in old_params
                        and old_params[name].default != base_parameter.default
                        and _default_value(old_params[name].default, before_changed.get(new.path)) != base_default
                        and override_parameter.default != base_parameter.default
                        and _default_value(override_parameter.default, index.files.get(override.path)) != base_default
                    ):
                        evidence.append(
                            f"override default for changed base parameter {name} differs from the new base default"
                        )
                if evidence:
                    findings.append(
                        Finding(
                            "override_signature_review",
                            override.qualname,
                            override.path,
                            override.line,
                            override.end_line,
                            "candidate",
                            tuple(evidence),
                            "static_ast",
                        )
                    )

        # 4. Opt-in: intra-class parallel state-field symmetry (strictly local to new.path)
        if "state_field_review" in enabled and old and new.class_qualname:
            added_fields = new.field_writes - old.field_writes
            cls = after_changed[new.path].classes.get(new.class_qualname)
            if added_fields and cls:
                old_file = before_changed.get(new.path)
                old_fns_in_file = old_file.functions if old_file else {}
                if new.name == "__init__":
                    operational_writers = []
                    for method in cls.methods.values():
                        if method.qualname == new.qualname:
                            continue
                        prior = old_fns_in_file.get(method.qualname)
                        prior_writes = prior.field_writes if prior else frozenset()
                        if (method.field_writes - prior_writes) & added_fields:
                            operational_writers.append(method)
                    if operational_writers:
                        continue
                for sibling in cls.methods.values():
                    if sibling.qualname == new.qualname:
                        continue
                    matched_fields = [
                        (field, read)
                        for field in added_fields
                        for read in sibling.field_reads
                        if field != read
                        and _fields_share_stem(field, read)
                        and read not in sibling.field_writes
                        and field not in sibling.field_reads
                        and field not in sibling.field_writes
                    ]
                    if matched_fields:
                        field, read = sorted(matched_fields)[0]
                        findings.append(
                            Finding(
                                "state_field_review",
                                sibling.qualname,
                                sibling.path,
                                sibling.line,
                                sibling.end_line,
                                "candidate",
                                (f"writer {new.qualname} adds self.{field}; {sibling.qualname} reads self.{read}",),
                                "static_ast",
                            )
                        )

        # 4b. Return contract review: fixed tuple-return arity change or newly nullable return
        if old is not None:
            tuple_arity_changed = (
                len(old.return_tuple_arities) == 1
                and len(new.return_tuple_arities) == 1
                and old.return_tuple_arities != new.return_tuple_arities
            )
            newly_nullable_return = (
                old.has_non_none_return
                and not old.has_explicit_none_return
                and not old.return_allows_none
                and new.has_non_none_return
                and new.has_explicit_none_return
                and not new.return_allows_none
            )
            if tuple_arity_changed or newly_nullable_return:
                cross_file_triggered = True
                old_arity = next(iter(old.return_tuple_arities)) if tuple_arity_changed else None
                new_arity = next(iter(new.return_tuple_arities)) if tuple_arity_changed else None
                for caller_facts, call in index.calls_for_callee(new.name):
                    candidate_calls_inspected += 1
                    resolved = resolve_call_with_provenance(call, caller_facts, index)
                    matched_prov = next(
                        (prov for item, prov in resolved if item.path == new.path and item.qualname == new.qualname),
                        None,
                    )
                    if matched_prov is None:
                        continue
                    if tuple_arity_changed and call.unpack_target_arity == old_arity:
                        findings.append(
                            Finding(
                                "return_contract_review",
                                new.qualname,
                                caller_facts.path,
                                call.line,
                                call.line,
                                "candidate",
                                (
                                    f"caller unpacks {old_arity} elements from {new.qualname}, which now returns {new_arity}-tuple",
                                ),
                                matched_prov,
                            )
                        )
                    elif newly_nullable_return and (call.result_dereferenced or call.unpack_target_arity is not None):
                        findings.append(
                            Finding(
                                "return_contract_review",
                                new.qualname,
                                caller_facts.path,
                                call.line,
                                call.line,
                                "candidate",
                                (
                                    f"{new.qualname} now returns None on a path while caller dereferences or unpacks result without guard",
                                ),
                                matched_prov,
                            )
                        )

        # 4c. Exception contract review: a newly raised exception passes a narrow caller handler
        if old is not None and new.raised_exceptions - old.raised_exceptions:
            cross_file_triggered = True
            exception_findings, inspected = _exception_contract_findings(old, new, index)
            findings.extend(exception_findings)
            candidate_calls_inspected += inspected

    # 5. Optional parameter forwarding: tightened v2 delegating-wrapper check (vs legacy all-callers mode)
    for target, parameter in added_optional_parameters:
        cross_file_triggered = True
        for caller_facts, call in index.calls_for_callee(target.name):
            candidate_calls_inspected += 1
            resolved = resolve_call_with_provenance(call, caller_facts, index)
            matched_prov = next(
                (prov for item, prov in resolved if item.path == target.path and item.qualname == target.qualname),
                None,
            )
            if matched_prov is None:
                continue

            if legacy_optional_keyword_all_callers:
                if parameter in call.keyword_names:
                    detail = f"call explicitly supplies new optional keyword {parameter}"
                else:
                    detail = f"call relies on new default for optional keyword {parameter}"
                findings.append(
                    Finding(
                        "optional_keyword_contract",
                        target.qualname,
                        caller_facts.path,
                        call.line,
                        call.line,
                        "candidate",
                        (detail,),
                        matched_prov,
                    )
                )
            else:
                # Tightened v2 rule: abstain when keyword or **kwargs is already supplied,
                # and abstain on ordinary consumers relying on backward-compatible defaults.
                # Only warn when an enclosing delegating wrapper (same method/function name
                # or accepting the same parameter name) calls target without forwarding it.
                if (
                    parameter in call.keyword_names
                    or call.has_kwargs
                    or parameter in call.value_names
                    or parameter in call.forwarded_params
                ):
                    continue
                owner_fn = caller_facts.functions.get(call.owner_function) if call.owner_function else None
                if owner_fn is None:
                    continue
                if owner_fn.path == target.path and owner_fn.qualname == target.qualname:
                    continue
                if _fn_ignores_param(owner_fn, parameter):
                    continue
                owner_params_map = _parameter_map(owner_fn)
                target_params_map = _parameter_map(target)
                owner_param = owner_params_map.get(parameter)
                target_param = target_params_map.get(parameter)
                if (owner_param is not None and _is_deprecation_sentinel_default(owner_param.default)) or (
                    target_param is not None and _is_deprecation_sentinel_default(target_param.default)
                ):
                    continue
                owner_param_names = set(owner_params_map)
                is_delegating_wrapper = (owner_fn.name == target.name) or (parameter in owner_param_names)
                if not is_delegating_wrapper:
                    continue
                # If the delegating wrapper accepts `parameter` and forwards it to `target.name` in a
                # conditional branch (e.g. `if base_iri is not None: return plugin.serialize(x, base_iri=base_iri)`
                # followed by fallback `return plugin.serialize(x)`), do not flag the fallback call.
                if parameter in owner_param_names and _sibling_forwards_param(owner_fn, target.name, parameter):
                    continue
                findings.append(
                    Finding(
                        "delegating_wrapper_review",
                        owner_fn.qualname,
                        caller_facts.path,
                        call.line,
                        call.line,
                        "candidate",
                        (
                            f"delegating wrapper {owner_fn.qualname} calls {target.qualname} without forwarding optional parameter {parameter}",
                        ),
                        matched_prov,
                    )
                )

    # 5b. Wrapper-side diff check: newly added wrapper parameter not forwarded to an accepting callee
    for owner_fn, parameter in added_parameters:
        if (
            owner_fn.is_stub
            or not owner_fn.own_calls
            or _fn_ignores_param(owner_fn, parameter)
            or parameter in owner_fn.params_with_sink
        ):
            continue
        owner_file = after_changed.get(owner_fn.path)
        if owner_file is None:
            continue
        for call in owner_fn.own_calls:
            if call.has_kwargs or call.has_varargs:
                continue
            candidate_calls_inspected += 1
            resolved = resolve_call_with_provenance(call, owner_file, index)
            if len(resolved) != 1:
                continue
            target, matched_prov = resolved[0]
            if target.path == owner_fn.path and target.qualname == owner_fn.qualname:
                continue
            target_params = _parameter_map(target)
            target_param = target_params.get(parameter)
            if target_param is None or target_param.default is None:
                continue
            owner_param = _parameter_map(owner_fn).get(parameter)
            if (owner_param is not None and _is_deprecation_sentinel_default(owner_param.default)) or (
                _is_deprecation_sentinel_default(target_param.default)
            ):
                continue
            if _callee_is_leaf_ignoring_param(target, parameter, index):
                continue
            target_pos = [
                p.name for p in target.parameters if p.name not in {"self", "cls"} and p.kind in {"posonly", "positional"}
            ]
            if _call_forwards_param(call, parameter, target_pos):
                continue
            if _sibling_forwards_param(owner_fn, target.name, parameter, target_pos):
                continue
            shared = {p.name for p in owner_fn.parameters if p.name not in {"self", "cls"}} & set(target_params)
            passed = {sp for sp in shared if _call_forwards_param(call, sp, target_pos)}
            if not (len(passed) >= 1 or owner_fn.name == target.name):
                continue
            findings.append(
                Finding(
                    "delegating_wrapper_review",
                    owner_fn.qualname,
                    owner_file.path,
                    call.line,
                    call.line,
                    "candidate",
                    (
                        f"delegating wrapper {owner_fn.qualname} calls {target.qualname} without forwarding optional parameter {parameter}",
                    ),
                    matched_prov,
                )
            )

    # 6. Intra-function unused added parameter & dead self.<param>/self._<param> store checks
    reported_step_params: set[tuple[str, str, str]] = set()
    for target, parameter in added_parameters:
        if _fn_ignores_param(target, parameter) or _is_inmemory_or_test_double_function(target):
            continue
        if parameter not in target.local_name_reads:
            reported_step_params.add((target.path, target.qualname, parameter))
            findings.append(
                Finding(
                    "parameter_sink_review",
                    target.qualname,
                    target.path,
                    target.line,
                    target.end_line,
                    "candidate",
                    (f"new parameter {parameter} is not read in the function body; verify its intended behavioral sink",),
                    "static_ast",
                )
            )
        elif target.class_qualname is not None:
            matched_attr: str | None = None
            if (
                parameter in target.field_writes
                and parameter not in target.non_self_store_reads
                and not any(
                    parameter in file_facts.attr_loads or parameter in file_facts.external_attr_stores
                    for file_facts in index.files.values()
                )
            ):
                matched_attr = parameter
            else:
                priv_attr = f"_{parameter}"
                if (
                    (parameter, priv_attr) in target.self_param_attr_stores
                    and parameter not in target.non_self_store_sunk_params
                    and not any(
                        priv_attr in file_facts.attr_loads or priv_attr in file_facts.external_attr_stores
                        for file_facts in index.files.values()
                    )
                ):
                    matched_attr = priv_attr
            if matched_attr is not None:
                cross_file_triggered = True
                if not is_partial_workspace:
                    reported_step_params.add((target.path, target.qualname, parameter))
                    findings.append(
                        Finding(
                            "parameter_sink_review",
                            target.qualname,
                            target.path,
                            target.line,
                            target.end_line,
                            "candidate",
                            (
                                f"new parameter {parameter} is only stored on self.{matched_attr}, which is never read; verify its intended behavioral sink",
                            ),
                            "static_ast",
                        )
                    )

    # 6b. PR-diff parity: newly added functions/classes (old is None), newly introduced
    #     or newly orphaned private self._<param> stores, and existing parameters whose
    #     last read was removed in a modified function.
    newly_added_symbols: set[tuple[str, str]] = set()
    newly_added_private_stores: set[tuple[str, str, str]] = set()
    removed_read_params: list[tuple[FunctionFact, ParameterFact]] = []
    for old, new in changed_fns:
        if is_vendored_path(new.path) or _is_audit_excluded_path(new.path):
            continue
        new_file = after_changed.get(new.path)
        if old is None:
            newly_added_symbols.add((new.path, new.qualname))
        old_stores = set(old.self_param_attr_stores) if old is not None else set()
        for pname, attr_name in new.self_param_attr_stores:
            if attr_name == f"_{pname}" and pname not in new.non_self_store_sunk_params:
                newly_stored = (pname, attr_name) not in old_stores
                newly_orphaned = old is not None and pname in old.non_self_store_sunk_params
                if newly_stored or newly_orphaned:
                    newly_added_private_stores.add((new.path, new.qualname, attr_name))
                    cross_file_triggered = True
        if old is not None and not new.is_stub and not _is_constant_or_noop_body(new):
            cls_new = new_file.classes.get(new.class_qualname) if (new_file and new.class_qualname) else None
            if (
                not _is_mock_or_test_double_class(new.class_qualname, new.path)
                and not _is_inmemory_or_test_double_function(new)
                and not (new.class_qualname and _NULL_OR_NOOP_CLASS_RE.search(new.class_qualname))
                and not (set(new.decorator_names) & _CLI_OR_FRAMEWORK_CALLBACK_DECORATORS)
                and not (cls_new is not None and _class_docstring_marks_test_double(cls_new))
            ):
                old_params_map = _parameter_map(old)
                for parameter in new.parameters:
                    if (
                        parameter.name not in old_params_map
                        or parameter.name in {"self", "cls"}
                        or parameter.name.startswith("_")
                        or parameter.kind not in {"posonly", "positional", "kwonly"}
                    ):
                        continue
                    if (
                        parameter.name in old.local_name_reads
                        and parameter.name not in new.local_name_reads
                        and not _fn_ignores_param(new, parameter.name)
                        and not _is_deprecation_sentinel_default(parameter.default)
                        and not _is_zero_arg_main_argv(new, parameter.name, parameter)
                        and not _constructor_pair_reads(new, parameter.name, new_file)
                        and not _unread_parameter_is_expected(new, parameter.name, new_file, index)
                    ):
                        removed_read_params.append((new, parameter))
                        cross_file_triggered = True

    # Also detect newly orphaned self._<param> stores when a modified file removes the last load of _<param>.
    for path in sorted(after_changed.keys()):
        if is_vendored_path(path) or _is_audit_excluded_path(path):
            continue
        old_file = before_changed.get(path)
        new_file = after_changed.get(path)
        if old_file is None or new_file is None or new_file.parse_error is not None:
            continue
        dropped_priv_attrs = {
            attr
            for attr in (old_file.attr_loads - new_file.attr_loads)
            if attr.startswith("_") and not attr.startswith("__")
        }
        if not dropped_priv_attrs:
            continue
        for fn_new in new_file.functions.values():
            for pname, attr_name in fn_new.self_param_attr_stores:
                if (
                    attr_name in dropped_priv_attrs
                    and attr_name == f"_{pname}"
                    and pname not in fn_new.non_self_store_sunk_params
                ):
                    newly_added_private_stores.add((new_file.path, fn_new.qualname, attr_name))
                    cross_file_triggered = True

    if newly_added_symbols or newly_added_private_stores or removed_read_params:
        changed_prod_paths = frozenset(
            p for p in after_changed if not is_vendored_path(p) and not _is_audit_excluded_path(p)
        )
        if changed_prod_paths and not is_partial_workspace:
            proof_callee_names: set[str] = set()
            wrapper_callee_names: set[str] = set()
            for sym_path, sym_qual in newly_added_symbols:
                sym_ff = after_changed.get(sym_path)
                sym_fn = sym_ff.functions.get(sym_qual) if sym_ff else None
                if sym_fn is not None:
                    sym_cls = sym_ff.classes.get(sym_fn.class_qualname) if sym_fn.class_qualname else None
                    proof_callee_names.add(sym_cls.name if sym_fn.name == "__init__" and sym_cls is not None else sym_fn.name)
                    for c in sym_fn.own_calls:
                        if c.callee_name:
                            wrapper_callee_names.add(c.callee_name)
            for sym_path, sym_qual, _attr in newly_added_private_stores:
                sym_ff = after_changed.get(sym_path)
                sym_fn = sym_ff.functions.get(sym_qual) if sym_ff else None
                if sym_fn is not None:
                    sym_cls = sym_ff.classes.get(sym_fn.class_qualname) if sym_fn.class_qualname else None
                    proof_callee_names.add(sym_cls.name if sym_fn.name == "__init__" and sym_cls is not None else sym_fn.name)
            for rr_fn, _rr_param in removed_read_params:
                rr_ff = after_changed.get(rr_fn.path)
                rr_cls = rr_ff.classes.get(rr_fn.class_qualname) if (rr_ff and rr_fn.class_qualname) else None
                proof_callee_names.add(rr_cls.name if rr_fn.name == "__init__" and rr_cls is not None else rr_fn.name)

            caller_proofs, config_proofs = _collect_param_proofs(
                index, None, target_callee_names=frozenset(proof_callee_names)
            )
            cold_wrapper_reported: set[tuple[str, str, str]] = set()
            if newly_added_symbols:
                forwarded_to_target = _collect_forwarded_keywords(
                    index, target_callee_names=frozenset(wrapper_callee_names)
                )
                w_hits, w_insp = _cold_wrapper_findings(
                    index,
                    forwarded_to_target,
                    caller_proofs=caller_proofs,
                    config_proofs=config_proofs,
                    reported_out=cold_wrapper_reported,
                    target_paths=changed_prod_paths,
                    workspace_file_count=workspace_file_count,
                )
                candidate_calls_inspected += w_insp
                for wf in w_hits:
                    if (wf.path, wf.symbol) in newly_added_symbols:
                        findings.append(wf)

            if newly_added_symbols or newly_added_private_stores:
                all_attr_loads_pr: set[str] = set()
                for ff_item in index.files.values():
                    all_attr_loads_pr.update(ff_item.attr_loads)
                    all_attr_loads_pr.update(ff_item.external_attr_stores)
                ds_hits = _cold_dead_store_findings(
                    index,
                    all_attr_loads_pr,
                    caller_proofs=caller_proofs,
                    config_proofs=config_proofs,
                    target_paths=changed_prod_paths,
                    workspace_file_count=workspace_file_count,
                )
                for df in ds_hits:
                    ev0 = df.evidence[0] if df.evidence else ""
                    m_store = re.search(r"parameter (\w+) is only stored on self\.(\w+),", ev0)
                    pname = m_store.group(1) if m_store else ""
                    attr = m_store.group(2) if m_store else ""
                    if (df.path, df.symbol, pname) in reported_step_params:
                        continue
                    if (df.path, df.symbol) in newly_added_symbols or (
                        (df.path, df.symbol, attr) in newly_added_private_stores
                    ):
                        reported_step_params.add((df.path, df.symbol, pname))
                        findings.append(df)

            if newly_added_symbols:
                up_hits = _cold_unread_param_findings(
                    index,
                    already_reported_wrapper_params=cold_wrapper_reported | reported_step_params,
                    caller_proofs=caller_proofs,
                    config_proofs=config_proofs,
                    target_paths=changed_prod_paths,
                    workspace_file_count=workspace_file_count,
                )
                for uf in up_hits:
                    if (uf.path, uf.symbol) in newly_added_symbols:
                        findings.append(uf)

            if removed_read_params:
                rr_method_names = frozenset(
                    rr_fn.name
                    for rr_fn, _ in removed_read_params
                    if rr_fn.class_qualname is not None and not rr_fn.name.startswith("_")
                )
                proto_methods, concrete_reads = (
                    _build_interface_parity_maps(index, candidate_method_names=rr_method_names)
                    if rr_method_names
                    else ({}, {})
                )
                for rr_fn, rr_param in removed_read_params:
                    if (rr_fn.path, rr_fn.qualname, rr_param.name) in reported_step_params:
                        continue
                    rr_ff = after_changed.get(rr_fn.path)
                    if rr_ff is None:
                        continue
                    rr_cls = rr_ff.classes.get(rr_fn.class_qualname) if rr_fn.class_qualname else None
                    if rr_cls is not None and not rr_fn.name.startswith("_"):
                        if rr_param.name in proto_methods.get(rr_fn.name, ()):
                            continue
                        if concrete_reads.get((rr_fn.name, rr_param.name), set()) - {(rr_cls.path, rr_cls.qualname)}:
                            continue
                    lookup_callee = rr_cls.name if rr_fn.name == "__init__" and rr_cls is not None else rr_fn.name
                    confidence, extra_ev = _format_param_proofs(
                        rr_fn, rr_ff, rr_param.name, lookup_callee, caller_proofs, config_proofs
                    )
                    reported_step_params.add((rr_fn.path, rr_fn.qualname, rr_param.name))
                    findings.append(
                        Finding(
                            "parameter_sink_review",
                            rr_fn.qualname,
                            rr_fn.path,
                            rr_fn.line,
                            rr_fn.end_line,
                            confidence,
                            (
                                f"existing parameter {rr_param.name} is no longer read in the function body; verify its intended behavioral sink",
                                *extra_ev,
                            ),
                            "static_ast",
                        )
                    )
        elif changed_prod_paths and is_partial_workspace and newly_added_symbols:
            up_hits = _cold_unread_param_findings(
                index,
                already_reported_wrapper_params=reported_step_params,
                target_paths=changed_prod_paths,
                workspace_file_count=workspace_file_count,
            )
            for uf in up_hits:
                if (uf.path, uf.symbol) in newly_added_symbols:
                    findings.append(uf)

    # 7. Opt-in: intra-function bare truthiness on newly added/changed None-default parameters
    #    (O(1) via bare_truthy_checks)
    for (path, qualname), nullable_names in sorted(changed_nullable_params.items()):
        fn = after_changed[path].functions.get(qualname)
        if fn is None:
            continue
        for tested_name, line in fn.bare_truthy_checks:
            if tested_name in nullable_names and not _fn_ignores_param(fn, tested_name):
                findings.append(
                    Finding(
                        "parameter_truthiness_review",
                        qualname,
                        path,
                        line,
                        line,
                        "candidate",
                        (f"new or changed None-default parameter {tested_name} is tested as a bare truth value",),
                        "static_ast",
                    )
                )

    findings = [
        f
        for f in findings
        if (f.detector not in OPT_IN_DETECTORS or f.detector in enabled) and not is_vendored_path(f.path)
    ]
    return deduplicate_findings(findings), cross_file_triggered, candidate_calls_inspected


def analyze_changed_only(
    before: Mapping[str, str],
    after: Mapping[str, str],
    *,
    cache: FactCache | None = None,
    enable: Iterable[str] = (),
) -> tuple[list[Finding], bool]:
    """Analyze changed files without the rest of the workspace.

    Returns the findings and whether a contract visible to other files changed. When
    that flag is False, the findings are complete and no other file needs to be read.
    When it is True, discard them and run analyze_delta over the whole workspace.
    `enable` names detectors from OPT_IN_DETECTORS to run as well.
    """
    parse = cache.load if cache is not None else parse_file
    paths = sorted(p for p in before.keys() | after.keys() if before.get(p) != after.get(p))
    before_changed = {p: (parse(p, before[p]) if p in before else None) for p in paths}
    after_changed = {p: parse(p, after[p]) for p in paths if p in after}
    index = build_index(after_changed)
    findings, cross_file_triggered, _ = analyze_changed_files_in_index(
        before_changed, after_changed, index, enable=enable, is_partial_workspace=True
    )
    return findings, cross_file_triggered


def analyze_delta(
    before: Mapping[str, str],
    after: Mapping[str, str],
    *,
    cache: FactCache | None = None,
    stub_files: Mapping[str, str] | None = None,
    runtime_edges: Iterable[ObservedCallEdge] | None = None,
    legacy_optional_keyword_all_callers: bool = False,
    enable: Iterable[str] = (),
    workspace_file_count: int | None = None,
) -> list[Finding]:
    """Stateless before/after package analyzer (preserving v1 API while eliminating redundant parses).

    `enable` names detectors from OPT_IN_DETECTORS to run in addition to the default set.
    """
    enable = enabled_detectors(enable)
    normalized_before = {p.replace("\\", "/"): text for p, text in before.items()}
    normalized_after = {p.replace("\\", "/"): text for p, text in after.items()}
    if stub_files is None:
        auto_stubs = {p: text for p, text in normalized_after.items() if p.endswith(".pyi")}
        if auto_stubs:
            stub_files = auto_stubs
            normalized_before = {p: text for p, text in normalized_before.items() if not p.endswith(".pyi")}
            normalized_after = {p: text for p, text in normalized_after.items() if not p.endswith(".pyi")}
    parse = cache.load if cache is not None else parse_file

    changed_paths = [
        p
        for p in sorted(normalized_before.keys() | normalized_after.keys())
        if normalized_before.get(p) != normalized_after.get(p)
    ]
    if not changed_paths:
        # Still populate cache if caller expects full load, else fast empty return
        if cache is not None:
            for p, text in normalized_after.items():
                parse(p, text)
        return []

    before_changed = {
        p: (parse(p, normalized_before[p]) if p in normalized_before else None)
        for p in changed_paths
    }
    after_files = {p: parse(p, text) for p, text in normalized_after.items()}
    after_changed = {p: after_files[p] for p in changed_paths if p in after_files}
    parsed_stubs = parse_stub_tree(stub_files) if stub_files else None
    index = build_index(after_files, stub_files=parsed_stubs, runtime_edges=runtime_edges)
    findings, _, _ = analyze_changed_files_in_index(
        before_changed,
        after_changed,
        index,
        legacy_optional_keyword_all_callers=legacy_optional_keyword_all_callers,
        enable=enable,
        workspace_file_count=workspace_file_count,
    )
    return findings


_AUDIT_EXCLUDED_DIRS = frozenset(
    {"docs", "doc", "examples", "example", "bench", "benchmarks", "scripts", "demo_engine", "test"}
)
_AUDIT_EXCLUDED_FILES = frozenset({"setup.py", "noxfile.py", "conftest.py", "tasks.py", "fabfile.py"})
_IGNORED_DOCSTRING_MARKERS = (
    "no effect",
    "ignored",
    "unused",
    "deprecated",
    "compatibility",
    "reserved",
    "no-op",
    "noop",
    "not used",
    "intentionally omitted",
)
_LOCAL_IGNORED_DOCSTRING_MARKERS = (
    "applied by",
    "handled by",
    "enforced by",
    "caller applies",
    "caller handles",
    "used by caller",
    "for parity",
    "interface parity",
    "accepted for",
    "not passed",
    "not auto-applied",
    "not automatically applied",
    "caller-owned",
    "caller-side",
    "kept for",
    "retained for",
    "retained on",
    "retained by",
    "left for",
    "preserved for",
)
_IGNORED_COMMENT_MARKERS = (
    "unused",
    "ignored",
    "type-checker",
    "type checker",
    "pyright",
    "mypy",
    "dataclass_transform",
    "noqa",
    "mip-delta: ignore",
)
_BODY_IGNORED_COMMENT_MARKERS = (
    "retained",
    "kept for",
    "kept on",
    "kept by",
    "unused",
    "ignored",
    "not used",
    "intentionally",
    "compatibility",
    "for parity",
    "interface parity",
    "no-op",
    "noop",
    "legacy",
    "deprecated",
    "mip-delta: ignore",
)


def _param_comment_marks_ignored(fn: FunctionFact, param: str) -> bool:
    if not fn.source_slice:
        return False
    lines = fn.source_slice.splitlines()
    if not lines:
        return False
    node = fn._ast_node
    header_limit = len(lines)
    start_lineno = 1
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
        start_lineno = node.decorator_list[0].lineno if node.decorator_list else node.lineno
        header_limit = max(1, min(len(lines), node.body[0].lineno - start_lineno))
    param_re = re.compile(rf"\b{re.escape(param)}\b")
    for idx, line in enumerate(lines[:header_limit]):
        if "#" not in line:
            continue
        code_part, comment_part = line.split("#", 1)
        lowered_comment = comment_part.lower()
        if param_re.search(code_part) and any(m in lowered_comment for m in _IGNORED_COMMENT_MARKERS):
            return True
        if not code_part.strip() and param_re.search(lowered_comment) and any(m in lowered_comment for m in _IGNORED_COMMENT_MARKERS):
            # Preceding comment-only line right above parameter declaration in signature
            if idx + 1 < header_limit and param_re.search(lines[idx + 1]):
                return True
    if "dataclass_transform" in fn.decorator_names:
        for line in lines:
            if "#" not in line:
                continue
            _, comment_part = line.split("#", 1)
            lowered_comment = comment_part.lower()
            if param_re.search(comment_part) and (
                any(m in lowered_comment for m in _IGNORED_COMMENT_MARKERS) or "type" in lowered_comment
            ):
                return True
    # Body comment blocks explaining why a parameter is retained (excluding nested defs/classes
    # and string literals by reading genuine COMMENT tokens via tokenize).
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and header_limit < len(lines) and "#" in fn.source_slice:
        real_comments: dict[int, tuple[str, bool]] = {}
        try:
            for tok in tokenize.generate_tokens(io.StringIO(fn.source_slice).readline):
                if tok.type == tokenize.COMMENT:
                    rel_idx = tok.start[0] - 1
                    is_standalone = not lines[rel_idx][: tok.start[1]].strip()
                    real_comments[rel_idx] = (tok.string[1:].strip().lower(), is_standalone)
        except (tokenize.TokenError, IndentationError):
            real_comments = {}
        if real_comments:
            nested_ranges: list[tuple[int, int]] = []
            for child in ast.walk(node):
                if child is node:
                    continue
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    ns = child.decorator_list[0].lineno if child.decorator_list else child.lineno
                    ne = getattr(child, "end_lineno", child.lineno) or child.lineno
                    nested_ranges.append((ns, ne))
            block_parts: list[str] = []
            for rel_idx in range(header_limit, len(lines)):
                lineno = start_lineno + rel_idx
                if any(ns <= lineno <= ne for ns, ne in nested_ranges):
                    if block_parts:
                        joined = " ".join(block_parts)
                        if param_re.search(joined) and any(m in joined for m in _BODY_IGNORED_COMMENT_MARKERS):
                            return True
                        block_parts = []
                    continue
                entry = real_comments.get(rel_idx)
                if entry is not None and entry[1]:
                    block_parts.append(entry[0])
                else:
                    if block_parts:
                        joined = " ".join(block_parts)
                        if param_re.search(joined) and any(m in joined for m in _BODY_IGNORED_COMMENT_MARKERS):
                            return True
                        block_parts = []
                    if entry is not None:
                        inline_comment = entry[0]
                        if param_re.search(inline_comment) and any(
                            m in inline_comment for m in _BODY_IGNORED_COMMENT_MARKERS
                        ):
                            return True
            if block_parts:
                joined = " ".join(block_parts)
                if param_re.search(joined) and any(m in joined for m in _BODY_IGNORED_COMMENT_MARKERS):
                    return True
    return False


def _is_sync_async_annotation_mismatch(owner: FunctionFact, target: FunctionFact, param: str) -> bool:
    owner_ann = dict(owner.param_annotations).get(param)
    target_ann = dict(target.param_annotations).get(param)
    if not owner_ann or not target_ann:
        return False

    def _leaf(ann: str) -> str:
        return ann.split("[", 1)[0].rsplit(".", 1)[-1]

    def _is_async_type(leaf: str) -> bool:
        return leaf.startswith("Async") or leaf in {"Coroutine", "Awaitable"}

    owner_leaf = _leaf(owner_ann)
    target_leaf = _leaf(target_ann)
    if not owner_leaf or not target_leaf:
        return False
    owner_async = _is_async_type(owner_leaf)
    target_async = _is_async_type(target_leaf)
    if owner_async == target_async:
        return False
    non_async_leaf = target_leaf if owner_async else owner_leaf
    return non_async_leaf not in {"Any", "object", "Union"}


def _is_audit_excluded_path(path: str) -> bool:
    """True for vendored, test, docs, example, benchmark, or build-script files."""
    if is_vendored_path(path) or _is_test_path(path):
        return True
    parts = [p for p in path.replace("\\", "/").lower().split("/") if p]
    if any(part in _AUDIT_EXCLUDED_DIRS for part in parts[:-1]):
        return True
    return bool(parts and parts[-1] in _AUDIT_EXCLUDED_FILES)


def _prefix_stem(name: str) -> str:
    parts = [p for p in name.strip("_").lower().split("_") if p]
    return parts[0] if len(parts) >= 2 and len(parts[0]) >= 3 else ""


def _docstring_marks_ignored(fn: FunctionFact, param: str) -> bool:
    node = fn._ast_node
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return False
    doc = ast.get_docstring(node)
    if not doc:
        return False
    lowered = doc.lower()
    param_low = param.lower()
    if param_low not in lowered:
        return False
    if any(marker in lowered for marker in _IGNORED_DOCSTRING_MARKERS):
        return True
    # Broader caller-delegation / retention phrasing must appear within -2..+4 lines of `param`.
    lines = lowered.splitlines()
    param_re = re.compile(rf"\b{re.escape(param_low)}\b")
    for idx, line in enumerate(lines):
        if param_re.search(line):
            window = " ".join(lines[max(0, idx - 2) : min(len(lines), idx + 5)])
            if any(marker in window for marker in _LOCAL_IGNORED_DOCSTRING_MARKERS):
                return True
    return False


_CTYPES_RECORD_BASES = frozenset(
    {
        "Structure",
        "Union",
        "BigEndianStructure",
        "LittleEndianStructure",
        "BigEndianUnion",
        "LittleEndianUnion",
    }
)


def _is_exception_class(cls: ClassFact, index: MutableResolutionIndex) -> bool:
    seen: set[str] = set()
    pending = [base.split(".")[-1] for base in cls.bases]
    while pending:
        name = pending.pop()
        if not name or name in seen or name == "object":
            continue
        seen.add(name)
        if name.endswith(("Error", "Exception", "Warning")):
            return True
        for base_cls in index.classes_by_short.get(name, {}).values():
            pending.extend(item.split(".")[-1] for item in base_cls.bases)
    return False


def _is_ctypes_struct_class(cls: ClassFact, index: MutableResolutionIndex) -> bool:
    if "_fields_" in cls.attr_annotations or "_fields_" in cls.assigned_names:
        return True
    seen: set[str] = set()
    pending = [base.split(".")[-1] for base in cls.bases]
    while pending:
        name = pending.pop()
        if not name or name in seen or name == "object":
            continue
        seen.add(name)
        if name in _CTYPES_RECORD_BASES:
            return True
        for base_cls in index.classes_by_short.get(name, {}).values():
            if "_fields_" in base_cls.attr_annotations or "_fields_" in base_cls.assigned_names:
                return True
            pending.extend(item.split(".")[-1] for item in base_cls.bases)
    return False


def _iter_class_hierarchy(cls: ClassFact, index: MutableResolutionIndex) -> Iterable[ClassFact]:
    seen_classes: set[str] = set()
    queue: list[ClassFact] = [cls]
    while queue:
        cur = queue.pop()
        if cur.qualname in seen_classes:
            continue
        seen_classes.add(cur.qualname)
        yield cur
        for base in cur.bases:
            short = base.split(".")[-1]
            if not short or short == "object":
                continue
            for base_cls in index.classes_by_short.get(short, {}).values():
                if base_cls.qualname not in seen_classes:
                    queue.append(base_cls)


def _has_property_descriptor(cls: ClassFact, name: str, index: MutableResolutionIndex) -> bool:
    for cur in _iter_class_hierarchy(cls, index):
        method = cur.methods.get(name)
        if method is not None and (method.is_property or "setter" in method.decorator_names):
            return True
    return False


def _class_defines_custom_setattr(cls: ClassFact, index: MutableResolutionIndex) -> bool:
    for cur in _iter_class_hierarchy(cls, index):
        method = cur.methods.get("__setattr__")
        if method is not None and not method.is_stub:
            return True
    return False


def _has_data_descriptor(cls: ClassFact, name: str, index: MutableResolutionIndex) -> bool:
    if _has_property_descriptor(cls, name, index):
        return True
    for cur in _iter_class_hierarchy(cls, index):
        desc_type = cur.descriptor_types.get(name)
        if not desc_type:
            continue
        for desc_cls in index.classes_by_short.get(desc_type, {}).values():
            for dcur in _iter_class_hierarchy(desc_cls, index):
                set_fn = dcur.methods.get("__set__")
                if set_fn is not None and not set_fn.is_stub:
                    return True
    return False


def _class_has_dynamic_self_attr_read(cls: ClassFact, index: MutableResolutionIndex) -> bool:
    any_has_slots = False
    has_slots_attr_access = False
    for cur in _iter_class_hierarchy(cls, index):
        if cur.has_slots:
            any_has_slots = True
        for method in cur.methods.values():
            fn_node = method._ast_node
            if not isinstance(fn_node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for node in _iter_own_body_nodes(fn_node):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    if (
                        node.func.id == "getattr"
                        and len(node.args) >= 2
                        and isinstance(node.args[0], ast.Name)
                        and node.args[0].id == "self"
                    ):
                        if not (isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str)):
                            return True
                    elif (
                        node.func.id == "vars"
                        and len(node.args) == 1
                        and isinstance(node.args[0], ast.Name)
                        and node.args[0].id == "self"
                    ):
                        return True
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "__getattribute__":
                    recv = node.func.value
                    if (
                        (isinstance(recv, ast.Name) and recv.id == "self")
                        or (isinstance(recv, ast.Call) and isinstance(recv.func, ast.Name) and recv.func.id == "super")
                    ):
                        if node.args and not (isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
                            return True
                    elif (
                        isinstance(recv, ast.Name)
                        and recv.id == "object"
                        and len(node.args) >= 2
                        and isinstance(node.args[0], ast.Name)
                        and node.args[0].id == "self"
                        and not (isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str))
                    ):
                        return True
                elif isinstance(node, ast.Attribute):
                    if (
                        node.attr == "__dict__"
                        and isinstance(node.value, ast.Name)
                        and node.value.id == "self"
                    ):
                        return True
                    if node.attr == "__slots__":
                        has_slots_attr_access = True
    return any_has_slots and has_slots_attr_access


def _split_stubs_and_sources(
    files: Mapping[str, str], stub_files: Mapping[str, str] | None
) -> tuple[dict[str, str], Mapping[str, str] | None]:
    normalized = {p.replace("\\", "/"): text for p, text in files.items()}
    if stub_files is None:
        auto_stubs = {p: text for p, text in normalized.items() if p.endswith(".pyi")}
        if auto_stubs:
            stub_files = auto_stubs
            normalized = {p: text for p, text in normalized.items() if not p.endswith(".pyi")}
    return normalized, stub_files


def _collect_forwarded_keywords(
    index: MutableResolutionIndex,
    *,
    target_callee_names: frozenset[str] | None = None,
) -> dict[tuple[str, str], set[str]]:
    forwarded: dict[tuple[str, str], set[str]] = {}
    if target_callee_names is not None:
        for cname in sorted(target_callee_names):
            for ff, call in index.calls_for_callee(cname):
                if _is_audit_excluded_path(ff.path):
                    continue
                for target, _ in resolve_call_with_provenance(call, ff, index):
                    forwarded.setdefault((target.path, target.qualname), set()).update(call.keyword_names)
        return forwarded
    for ff in index.files.values():
        if _is_audit_excluded_path(ff.path):
            continue
        for fn in ff.functions.values():
            for call in fn.own_calls:
                for target, _ in resolve_call_with_provenance(call, ff, index):
                    forwarded.setdefault((target.path, target.qualname), set()).update(call.keyword_names)
    return forwarded


_MOCK_CLASS_RE = re.compile(r"(?:^|(?<![A-Z]))(?:Mock|Fake|Stub|Dummy|InMemory)(?=[A-Z0-9_]|$)")
_STANDARD_DECORATORS = frozenset(
    {
        "classmethod",
        "staticmethod",
        "property",
        "abstractmethod",
        "override",
        "final",
        "overload",
        "lru_cache",
        "cache",
        "cached_property",
        "wraps",
        "deprecated",
        "contextmanager",
        "asynccontextmanager",
    }
)
_CONTEXT_INJECT_DECORATOR_RE = re.compile(r"(?:session|context|ctx|inject|transact|atomic|aware|db_)", re.IGNORECASE)
_UNIFORM_DISPATCH_DECORATOR_RE = re.compile(r"(?:^|_)(?:rpc|endpoint|route|handler|command|cli)(?:_|$)", re.IGNORECASE)
_CONTEXT_PARAM_NAMES = frozenset(
    {"session", "db", "db_session", "conn", "connection", "tx", "txn", "transaction", "ctx", "context", "wallet", "request", "cursor"}
)
_DATA_MODEL_BASES = frozenset(
    {
        "BaseModel",
        "Model",
        "Record",
        "BaseRecord",
        "NamedTuple",
        "TypedDict",
        "BaseSettings",
        "Schema",
        "BaseSchema",
        "DTO",
        "DataClass",
        "Struct",
        "Attrs",
    }
)
_DATA_MODEL_DECORATORS = frozenset({"dataclass", "define", "frozen", "mutable", "attrs", "s"})


def _is_mock_or_test_double_class(class_qualname: str | None, path: str) -> bool:
    norm = path.replace("\\", "/").lower()
    parts = [p for p in norm.split("/") if p]
    if parts:
        if any(_is_mock_dir(seg) for seg in parts[:-1]):
            return True
        leaf = parts[-1]
        if leaf in {"mocks.py", "mock.py"} or leaf.startswith("mock_") or leaf.endswith(("_mock.py", "_mocks.py")):
            return True
    if class_qualname:
        if any(_MOCK_CLASS_RE.search(seg) for seg in class_qualname.split(".")):
            return True
    return False


def _decorator_injects_or_uniforms_param(owner: FunctionFact, target: FunctionFact, param: str) -> bool:
    shared_custom = (set(owner.decorator_names) & set(target.decorator_names)) - _STANDARD_DECORATORS
    if not shared_custom:
        return False
    low_param = param.lower()
    for dec in shared_custom:
        if _CONTEXT_INJECT_DECORATOR_RE.search(dec) and (
            low_param in _CONTEXT_PARAM_NAMES or low_param in dec.lower()
        ):
            return True
        if (
            _UNIFORM_DISPATCH_DECORATOR_RE.search(dec)
            and param not in target.local_name_reads
            and param not in target.params_with_sink
            and param not in target.field_writes
        ):
            return True
    return False


def _is_data_model_class(cls: ClassFact, index: MutableResolutionIndex) -> bool:
    for cur in _iter_class_hierarchy(cls, index):
        if any(dec in _DATA_MODEL_DECORATORS for dec in cur.decorator_names):
            return True
        if any(base.split(".")[-1] in _DATA_MODEL_BASES for base in cur.bases):
            return True
    return False


def _is_polymorphic_interface_parity_param(
    fn: FunctionFact,
    target: FunctionFact,
    param: str,
    ff: FileFacts,
    index: MutableResolutionIndex,
) -> bool:
    """Suppress wrapper drops when a polymorphic method family requires uniform signature parity."""
    if (
        fn.class_qualname is None
        or fn.name == "__init__"
        or target.name == fn.name
        or param in fn.local_name_reads
    ):
        return False
    cls = ff.classes.get(fn.class_qualname)
    if cls is None:
        return False

    ancestors = list(_iter_class_hierarchy(cls, index))
    roots = [c for c in ancestors if fn.name in c.methods] or [cls]

    visited: set[tuple[str, str]] = set()
    queue: list[ClassFact] = [*roots, cls]
    family: dict[tuple[str, str], FunctionFact] = {}
    while queue:
        cur = queue.pop(0)
        key = (cur.path, cur.qualname)
        if key in visited:
            continue
        visited.add(key)
        method = cur.methods.get(fn.name)
        if method is not None:
            family[(method.path, method.qualname)] = method
        for sub in index.subclasses_of(cur.name):
            if (sub.path, sub.qualname) not in visited:
                queue.append(sub)

    if len(family) < 2:
        return False
    self_key = (fn.path, fn.qualname)
    return any(
        k != self_key and param in other.local_name_reads
        for k, other in family.items()
    )


_CONFIG_KEY_RE = re.compile(
    r"""^\s*(?:["'])?(?:[A-Za-z0-9_.-]+\.)?([A-Za-z_][A-Za-z0-9_]*)(?:["'])?\s*(?:=|:)\s*(\S+)"""
)
_TEMPLATE_EXPR_RE = re.compile(r"(?:\{\{[\s\S]*?\}\}|\{%[\s\S]*?%\}|\$\{[\s\S]*?\}|<%[\s\S]*?%>)")
_TEMPLATE_ATTR_RE = re.compile(r"\.\s*([A-Za-z_][A-Za-z0-9_]*)\b")
_TEMPLATE_GETATTR_RE = re.compile(r"""\bgetattr\s*\([^,]+,\s*['"]([A-Za-z_][A-Za-z0-9_]*)['"]""")


def _extract_template_attr_loads(template_files: Mapping[str, str] | None) -> set[str]:
    """Extract attribute loads inside template expression blocks (`{{ ... }}`, `{% ... %}`, `${...}`)."""
    if not template_files:
        return set()
    loads: set[str] = set()
    for text in template_files.values():
        for block_m in _TEMPLATE_EXPR_RE.finditer(text):
            block = block_m.group(0)
            for am in _TEMPLATE_ATTR_RE.finditer(block):
                loads.add(am.group(1))
            for gm in _TEMPLATE_GETATTR_RE.finditer(block):
                loads.add(gm.group(1))
    return loads


_GENERIC_CLIENT_METHOD_NAMES = frozenset(
    {
        "get", "post", "put", "patch", "delete", "head", "options",
        "request", "send", "run", "call", "close", "open", "read", "write",
        "execute", "handle", "process", "apply", "dispatch", "fetch",
        "load", "save", "update", "create", "remove", "clear", "reset",
        "start", "stop",
    }
)
_GENERIC_MODULE_STEMS = frozenset(
    {
        "utils", "util", "wiring", "handlers", "handler", "models", "model",
        "runtime", "config", "configs", "client", "clients", "common",
        "helpers", "helper", "types", "base", "core", "main", "init",
        "service", "services", "errors", "constants",
    }
)


def _collect_param_proofs(
    index: MutableResolutionIndex,
    config_files: Mapping[str, str] | None = None,
    *,
    target_callee_names: frozenset[str] | None = None,
) -> tuple[dict[tuple[str, str], list[tuple[str | None, str, int]]], dict[str, list[tuple[str, str]]]]:
    """Index resolved call sites and non-source config assignments for evidence corroboration."""
    caller_proofs: dict[tuple[str, str], list[tuple[str | None, str, int]]] = {}
    funcs_by_name: dict[str, list[FunctionFact]] = {}
    if target_callee_names is not None:
        for name in target_callee_names:
            bucket_fns = index.by_short_name.get(name)
            if bucket_fns:
                funcs_by_name[name] = list(bucket_fns.values())
    else:
        for ff_item in index.files.values():
            for fn_item in ff_item.functions.values():
                funcs_by_name.setdefault(fn_item.name, []).append(fn_item)

    def _add_caller_proof(callee_key: str, param_name: str, item: tuple[str | None, str, int]) -> None:
        bucket = caller_proofs.setdefault((callee_key, param_name), [])
        if item not in bucket and len(bucket) < 4:
            bucket.append(item)

    if target_callee_names is not None:
        call_iter: Iterable[tuple[FileFacts, CallFact]] = (
            (ff_item, call_item)
            for cname in sorted(target_callee_names)
            for ff_item, call_item in index.calls_for_callee(cname)
            if not _is_audit_excluded_path(ff_item.path)
        )
    else:
        call_iter = (
            (ff_item, call_item)
            for path, ff_item in sorted(index.files.items())
            if not _is_audit_excluded_path(path)
            for call_item in ff_item.calls
        )

    for ff, call in call_iter:
        if not call.callee_name:
            continue
        resolved = resolve_call_with_provenance(call, ff, index)
        if len(resolved) == 1:
            target_fn, prov = resolved[0]
        elif len(resolved) == 0:
            cls_bucket = index.classes_by_short.get(call.callee_name)
            if cls_bucket and len(cls_bucket) == 1:
                cls_fact = next(iter(cls_bucket.values()))
                init_fn = cls_fact.methods.get("__init__")
                if init_fn is None:
                    continue
                if cls_fact.path != ff.path:
                    imp = ff.imports.get(call.callee_name)
                    if imp is not None:
                        imp_mod, imp_sym = imp
                        if imp_sym and imp_sym != cls_fact.name:
                            continue
                        if imp_mod and not (
                            cls_fact.module == imp_mod
                            or cls_fact.module.endswith("." + imp_mod.lstrip("."))
                            or imp_mod.lstrip(".").endswith("." + cls_fact.module)
                        ):
                            continue
                    elif len(call.callee_chain) < 2:
                        continue
                target_fn, prov = init_fn, "static_ast"
            elif call.callee_name not in _GENERIC_CLIENT_METHOD_NAMES:
                candidates = funcs_by_name.get(call.callee_name)
                if not candidates or len(candidates) != 1:
                    continue
                cand_fn = candidates[0]
                if cand_fn.name == "__init__":
                    continue
                cand_pnames = {p.name for p in cand_fn.parameters if p.name not in {"self", "cls"}}
                if call.keyword_names and not (set(call.keyword_names) <= cand_pnames):
                    continue
                if not call.keyword_names and call.positional_count == 0:
                    continue
                target_fn, prov = cand_fn, "static_ast"
            else:
                continue
        else:
            continue
        if prov == "static_type_candidate" and target_fn.name in _GENERIC_CLIENT_METHOD_NAMES:
            continue
        resolved_key = f"{target_fn.path}::{target_fn.qualname}"
        item = (call.owner_function, call.path, call.line)
        for kw in call.keyword_names:
            _add_caller_proof(resolved_key, kw, item)
        if call.positional_count > 0 and not call.has_varargs:
            pos_count = call.positional_count
            if (
                call.receiver_name
                and call.receiver_name[:1].isupper()
                and target_fn.parameters
                and target_fn.parameters[0].name in {"self", "cls"}
                and "staticmethod" not in target_fn.decorator_names
            ):
                pos_count = max(0, pos_count - 1)
            target_pos_params = [
                tp
                for tp in target_fn.parameters
                if tp.name not in {"self", "cls"} and tp.kind in {"posonly", "positional"}
            ]
            for idx, tp in enumerate(target_pos_params):
                if idx < pos_count and tp.default is not None:
                    _add_caller_proof(resolved_key, tp.name, item)

    config_proofs: dict[str, list[tuple[str, str]]] = {}
    if config_files:
        for cfg_path, text in sorted(config_files.items()):
            cfg_scope_text = f"{cfg_path}\n{text}".lower()
            for lineno, raw_line in enumerate(text.splitlines(), 1):
                stripped = raw_line.strip()
                if not stripped or stripped.startswith(("#", "//", ";")):
                    continue
                match = _CONFIG_KEY_RE.match(raw_line)
                if not match:
                    continue
                key, val = match.group(1), match.group(2).rstrip(",")
                if val in {"{", "[", "|", ">"}:
                    continue
                bucket = config_proofs.setdefault(key, [])
                loc = f"{cfg_path}:{lineno}"
                entry = (loc, cfg_scope_text)
                if all(existing_loc != loc for existing_loc, _ in bucket) and len(bucket) < 16:
                    bucket.append(entry)
    return caller_proofs, config_proofs


def _config_entry_matches_owner(fn: FunctionFact, ff: FileFacts, cfg_scope_text: str) -> bool:
    """True when a config file references the owning class, function, or specific module name."""
    tokens: list[str] = []
    if fn.class_qualname:
        cls_short = fn.class_qualname.split(".")[-1].lower()
        if len(cls_short) >= 3:
            tokens.append(cls_short)
    elif len(fn.name) >= 4:
        tokens.append(fn.name.lower())
    mod_leaf = ff.module.split(".")[-1].lower() if ff.module else ""
    if len(mod_leaf) >= 5 and mod_leaf not in _GENERIC_MODULE_STEMS:
        tokens.append(mod_leaf)
    return any(re.search(rf"\b{re.escape(tok)}\b", cfg_scope_text) for tok in tokens)


def _format_param_proofs(
    fn: FunctionFact,
    ff: FileFacts,
    param_name: str,
    callee_name: str,
    caller_proofs: Mapping[tuple[str, str], Sequence[tuple[str | None, str, int]]] | None,
    config_proofs: Mapping[str, Sequence[str | tuple[str, str]]] | None,
) -> tuple[str, tuple[str, ...]]:
    """Return `(confidence, extra_evidence)` when resolved callers or scoped configs corroborate `param_name`."""
    caller_locs: list[str] = []
    if caller_proofs:
        resolved_key = (f"{ff.path}::{fn.qualname}", param_name)
        rows = caller_proofs.get(resolved_key)
        if rows is None and not any("::" in ck for ck, _ in caller_proofs):
            rows = caller_proofs.get((callee_name, param_name), ())
        for owner_fn, c_path, c_line in rows or ():
            if owner_fn == fn.qualname and c_path == ff.path:
                continue
            loc = f"{c_path}:{c_line}"
            if loc not in caller_locs:
                caller_locs.append(loc)
    config_locs: list[str] = []
    if config_proofs:
        for entry in config_proofs.get(param_name, ()):
            if isinstance(entry, tuple):
                loc, cfg_scope_text = entry
                if not _config_entry_matches_owner(fn, ff, cfg_scope_text):
                    continue
            else:
                loc = entry
            if loc not in config_locs:
                config_locs.append(loc)
            if len(config_locs) >= 2:
                break
    extras: list[str] = []
    if config_locs:
        extras.append(f"configured at {', '.join(config_locs[:2])}")
    if caller_locs:
        extras.append(f"passed by caller at {', '.join(caller_locs[:2])}")
    return ("high" if extras else "candidate", tuple(extras))


def _is_closed_intraclass_unexercised_wrapper_param(
    fn: FunctionFact,
    ff: FileFacts,
    param: str,
    owner_params: Mapping[str, ParameterFact],
    target_params: Mapping[str, ParameterFact],
    index: MutableResolutionIndex,
    *,
    incomplete_coverage: bool,
    config_proofs: Mapping[str, Sequence[str]] | None,
) -> bool:
    """Suppress closed intra-class wrapper drops when all callers exist in-class and omit `param`."""
    if incomplete_coverage or fn.class_qualname is None or fn.name == "__init__" or fn.is_property:
        return False
    if owner_params[param].default != target_params[param].default:
        return False
    if config_proofs and param in config_proofs:
        return False
    owner_cls = ff.classes.get(fn.class_qualname)
    if owner_cls is None or fn.name in owner_cls.assigned_names or fn.name in ff.module_name_stores:
        return False
    cls_short = fn.class_qualname.split(".")[-1]
    if any("*" in other_ff.imports for other_ff in index.files.values()):
        return False
    has_external_class_consumer = False
    for other_path, other_ff in index.files.items():
        if other_path == ff.path:
            continue
        if fn.name in other_ff.attr_loads or any(c.callee_name == fn.name for c in other_ff.calls):
            return False
        if not has_external_class_consumer and not _is_audit_excluded_path(other_path):
            if (
                cls_short in other_ff.imports
                or any(
                    imp[0].endswith(f".{cls_short}") or imp[1] == cls_short
                    for imp in other_ff.imports.values()
                )
                or any(c.receiver_name == cls_short or c.callee_name == cls_short for c in other_ff.calls)
            ):
                has_external_class_consumer = True
    if not has_external_class_consumer:
        return False

    fn_pos_params = [
        p.name
        for p in fn.parameters
        if p.name not in {"self", "cls"} and p.kind in {"posonly", "positional"}
    ]
    param_pos_idx = fn_pos_params.index(param) if param in fn_pos_params else None

    # Reject if `fn.name` is referenced as a first-class value outside call targets in `ff`.
    call_func_ids: set[int] = set()
    for other_fn in ff.functions.values():
        if other_fn._ast_node is None:
            continue
        for node in ast.walk(other_fn._ast_node):
            if isinstance(node, ast.Call):
                call_func_ids.add(id(node.func))
    for other_fn in ff.functions.values():
        if other_fn._ast_node is None:
            continue
        for node in ast.walk(other_fn._ast_node):
            if id(node) in call_func_ids:
                continue
            if isinstance(node, ast.Attribute) and node.attr == fn.name:
                return False
            if isinstance(node, ast.Name) and node.id == fn.name:
                return False

    intraclass_calls = 0
    for c in ff.calls:
        if c.callee_name != fn.name:
            continue
        if c.owner_function is None or not (
            c.owner_function == fn.class_qualname or c.owner_function.startswith(f"{fn.class_qualname}.")
        ):
            return False
        if c.owner_function == fn.qualname:
            continue
        if c.has_kwargs or c.has_varargs or param in c.keyword_names:
            return False
        pos_count = c.positional_count
        if (
            c.receiver_name == cls_short
            and fn.parameters
            and fn.parameters[0].name in {"self", "cls"}
            and "staticmethod" not in fn.decorator_names
        ):
            pos_count = max(0, pos_count - 1)
        if param_pos_idx is not None and pos_count > param_pos_idx:
            return False
        intraclass_calls += 1
    return intraclass_calls > 0


def _test_checks_missing_param(expr: ast.AST, param: str) -> bool:
    """True when a boolean test checks that `param` is missing/falsy (`not p`, `p is None`, `not x or not p`)."""
    if isinstance(expr, ast.UnaryOp) and isinstance(expr.op, ast.Not):
        if isinstance(expr.operand, ast.Name) and expr.operand.id == param:
            return True
    elif isinstance(expr, ast.Compare) and len(expr.ops) == 1 and len(expr.comparators) == 1:
        op, rhs = expr.ops[0], expr.comparators[0]
        if (
            isinstance(op, ast.Is)
            and isinstance(expr.left, ast.Name)
            and expr.left.id == param
            and isinstance(rhs, ast.Constant)
            and rhs.value is None
        ):
            return True
    elif isinstance(expr, ast.BoolOp) and isinstance(expr.op, ast.Or):
        return any(_test_checks_missing_param(v, param) for v in expr.values)
    return False


def _call_inside_missing_param_guard(fn: FunctionFact, call: CallFact, param: str) -> bool:
    """True when `call` runs inside an `if not <param>:` / `if <param> is None:` fallback branch."""
    fn_node = fn._ast_node
    if not isinstance(fn_node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return False
    for node in _iter_own_body_nodes(fn_node):
        if not isinstance(node, ast.If) or not node.body:
            continue
        if not _test_checks_missing_param(node.test, param):
            continue
        body_start = node.body[0].lineno
        body_end = max(getattr(s, "end_lineno", s.lineno) or s.lineno for s in node.body)
        if body_start <= call.line <= body_end:
            return True
    return False


def _is_unexercised_internal_wrapper_param(
    fn: FunctionFact,
    ff: FileFacts,
    param: str,
    owner_params: Mapping[str, ParameterFact],
    target_params: Mapping[str, ParameterFact],
    index: MutableResolutionIndex,
    *,
    incomplete_coverage: bool,
    config_proofs: Mapping[str, Sequence[str]] | None,
    workspace_file_count: int | None = None,
) -> bool:
    """Suppress unexercised default-matching wrapper params on internal helpers or unexercised non-exported funcs."""
    effective_file_count = max(len(index.files), workspace_file_count or 0)
    if incomplete_coverage or fn.name == "__init__" or fn.is_property or effective_file_count < 5:
        return False
    if owner_params[param].default != target_params[param].default:
        return False
    if config_proofs and param in config_proofs:
        return False
    if any("*" in other_ff.imports for other_ff in index.files.values()):
        return False

    path_dirs = ff.path.replace("\\", "/").split("/")[:-1]
    in_private_pkg = any(seg.startswith("_") for seg in path_dirs)
    is_private_or_internal = fn.name.startswith("_") or in_private_pkg

    # Bail out if listed in any `__all__` export in the workspace.
    if not fn.name.startswith("_"):
        for other_ff in index.files.values():
            all_node = other_ff.module_all if hasattr(other_ff, "module_all") else None
            if all_node and fn.name in all_node:
                return False

    fn_pos_params = [
        p.name
        for p in fn.parameters
        if p.name not in {"self", "cls"} and p.kind in {"posonly", "positional"}
    ]
    param_pos_idx = fn_pos_params.index(param) if param in fn_pos_params else None
    owner_cls_short = fn.class_qualname.split(".")[-1] if fn.class_qualname else None

    call_count = 0
    for other_path, other_ff in index.files.items():
        if _is_audit_excluded_path(other_path):
            continue
        for c in other_ff.calls:
            if c.callee_name != fn.name:
                continue
            if other_path == ff.path and c.owner_function == fn.qualname:
                continue
            if c.has_kwargs or c.has_varargs or param in c.keyword_names:
                return False
            pos_count = c.positional_count
            if (
                owner_cls_short
                and c.receiver_name == owner_cls_short
                and fn.parameters
                and fn.parameters[0].name in {"self", "cls"}
                and "staticmethod" not in fn.decorator_names
            ):
                pos_count = max(0, pos_count - 1)
            if param_pos_idx is not None and pos_count > param_pos_idx:
                return False
            call_count += 1
        # Bail if referenced as a first-class value in another file (only for non-underscore funcs)
        if not is_private_or_internal and other_path != ff.path:
            if fn.name in other_ff.attr_loads and not any(c.callee_name == fn.name for c in other_ff.calls):
                return False

    if in_private_pkg:
        return True
    return call_count >= 1


_MLIR_CTX_DECORATOR_RE = re.compile(r"(?:dsl_user_op|cute\.jit|triton\.jit|mlir)", re.IGNORECASE)
_MLIR_CTX_KWONLY_PARAMS = frozenset({"loc", "ip"})
_GENERIC_DEAD_STORE_STEMS = frozenset(
    {
        "bot",
        "space",
        "user",
        "client",
        "config",
        "data",
        "file",
        "path",
        "name",
        "item",
        "node",
        "task",
        "job",
        "app",
        "ctx",
        "model",
        "state",
        "result",
        "value",
        "key",
        "id",
    }
)


def _is_mlir_context_kwonly_param(owner: FunctionFact, param: str, param_fact) -> bool:
    if param not in _MLIR_CTX_KWONLY_PARAMS:
        return False
    if param_fact.kind != "kwonly" or param_fact.default not in ("None", "Constant(value=None)"):
        return False
    return any(_MLIR_CTX_DECORATOR_RE.search(dec) for dec in owner.decorator_names)


def _is_zero_caller_unexported_module_helper(
    fn: FunctionFact,
    ff: FileFacts,
    index: MutableResolutionIndex,
    *,
    incomplete_coverage: bool = False,
    workspace_file_count: int | None = None,
) -> bool:
    effective_file_count = max(len(index.files), workspace_file_count or 0)
    if (
        incomplete_coverage
        or effective_file_count < 10
        or fn.class_qualname is not None
        or fn.name.startswith("__")
    ):
        return False
    for other_path, other_ff in index.files.items():
        mod_all = getattr(other_ff, "module_all", None)
        if mod_all and fn.name in mod_all:
            return False
        if other_path.replace("\\", "/").endswith("/__init__.py") or other_path == "__init__.py":
            if fn.name in other_ff.imports or any(
                imp[0].endswith(f".{fn.name}") or imp[1] == fn.name for imp in other_ff.imports.values()
            ):
                return False
        for c in other_ff.calls:
            if c.callee_name == fn.name and not (other_path == ff.path and c.owner_function == fn.qualname):
                return False
        if other_path != ff.path and fn.name in other_ff.attr_loads:
            return False
    return True


def _is_orphaned_subpackage_file(path: str, index: MutableResolutionIndex) -> bool:
    norm = path.replace("\\", "/")
    parts = [p for p in norm.split("/") if p]
    if len(parts) < 3:
        return False
    pkg_dir = "/".join(parts[:-1])
    pkg_name = parts[-2]
    stem = parts[-1].removesuffix(".py")
    if pkg_name in {"src", "lib", "app", "core", "utils"}:
        return False
    prefix = pkg_dir + "/"
    pkg_prefix_mod = pkg_dir.replace("/", ".")
    for other_path, other_ff in index.files.items():
        other_norm = other_path.replace("\\", "/")
        if other_norm.startswith(prefix):
            continue
        if pkg_name in other_ff.imports or stem in other_ff.imports:
            return False
        for mod_name, sym_name in other_ff.imports.values():
            if pkg_dir.replace("/", ".") in mod_name or pkg_name in mod_name.split(".") or sym_name in {pkg_name, stem}:
                return False
        if stem in other_ff.attr_loads or pkg_name in other_ff.attr_loads:
            return False
        if pkg_prefix_mod in (getattr(other_ff, "module_all", None) or ()):
            return False
    return True


def _cold_wrapper_findings(
    index: MutableResolutionIndex,
    forwarded_to_target: Mapping[tuple[str, str], set[str]],
    *,
    include_local_read: bool = False,
    incomplete_coverage: bool = False,
    caller_proofs: Mapping[tuple[str, str], Sequence[tuple[str | None, str, int]]] | None = None,
    config_proofs: Mapping[str, Sequence[str | tuple[str, str]]] | None = None,
    reported_out: set[tuple[str, str, str]] | None = None,
    target_paths: frozenset[str] | None = None,
    workspace_file_count: int | None = None,
) -> tuple[list[Finding], int]:
    findings: list[Finding] = []
    emitted_keys: set[tuple[str, str, str, str, str]] = set()
    inspected = 0
    for path, ff in sorted(index.files.items()):
        if (target_paths is not None and path not in target_paths) or _is_audit_excluded_path(path):
            continue
        for qn, fn in sorted(ff.functions.items()):
            if fn.is_stub or not fn.own_calls:
                continue
            if _is_mock_or_test_double_class(fn.class_qualname, path) or _is_inmemory_or_test_double_function(fn):
                continue
            owner_params = {
                p.name: p
                for p in fn.parameters
                if p.name not in {"self", "cls"} and p.kind in {"posonly", "positional", "kwonly"}
            }
            for call in fn.own_calls:
                inspected += 1
                if call.has_kwargs or call.has_varargs:
                    continue
                resolved = resolve_call_with_provenance(call, ff, index)
                if len(resolved) != 1:
                    continue
                target, prov = resolved[0]
                if _is_audit_excluded_path(target.path) or _is_mock_or_test_double_class(target.class_qualname, target.path):
                    continue
                target_params = {
                    p.name: p
                    for p in target.parameters
                    if p.name not in {"self", "cls"} and p.kind in {"posonly", "positional", "kwonly"}
                }
                shared = set(owner_params) & set(target_params)
                if not shared:
                    continue
                target_pos = [
                    p.name for p in target.parameters if p.name not in {"self", "cls"} and p.kind in {"posonly", "positional"}
                ]
                passed = {sp for sp in shared if _call_forwards_param(call, sp, target_pos)}
                forwarded_opt = {p for p in passed if target_params[p].default is not None}
                forwarded_stems = {_prefix_stem(p) for p in forwarded_opt if _prefix_stem(p)}
                repo_forwarded = forwarded_to_target.get((target.path, target.qualname), set())
                is_recursive = fn.path == target.path and fn.qualname == target.qualname

                for p in sorted(shared - passed):
                    if p.startswith("_") or target_params[p].default is None or owner_params[p].default is None:
                        continue
                    if _fn_ignores_param(fn, p):
                        continue
                    if _is_deprecation_sentinel_default(owner_params[p].default) or _is_deprecation_sentinel_default(
                        target_params[p].default
                    ):
                        continue
                    if _is_sync_async_annotation_mismatch(fn, target, p):
                        continue
                    if _callee_is_leaf_ignoring_param(target, p, index):
                        continue
                    if _decorator_injects_or_uniforms_param(fn, target, p):
                        continue
                    if _sibling_forwards_param(fn, target.name, p, target_pos):
                        continue
                    if _is_polymorphic_interface_parity_param(fn, target, p, ff, index):
                        continue
                    if _is_closed_intraclass_unexercised_wrapper_param(
                        fn,
                        ff,
                        p,
                        owner_params,
                        target_params,
                        index,
                        incomplete_coverage=incomplete_coverage,
                        config_proofs=config_proofs,
                    ):
                        continue
                    if _call_inside_missing_param_guard(fn, call, p):
                        continue
                    if _is_unexercised_internal_wrapper_param(
                        fn,
                        ff,
                        p,
                        owner_params,
                        target_params,
                        index,
                        incomplete_coverage=incomplete_coverage,
                        config_proofs=config_proofs,
                        workspace_file_count=workspace_file_count,
                    ):
                        continue
                    if _is_mlir_context_kwonly_param(fn, p, owner_params[p]):
                        continue
                    stem = _prefix_stem(p)
                    owner_cls_for_init = (
                        ff.classes.get(fn.class_qualname)
                        if fn.name == "__init__" and fn.class_qualname
                        else None
                    )
                    deferred_init_fwd = fn.name == "__init__" and _init_param_forwarded_in_method(
                        owner_cls_for_init, target.name, p
                    )
                    unread_hit = (
                        not is_recursive
                        and p not in fn.local_name_reads
                        and (len(passed) >= 1 or fn.name == target.name)
                        and not _unread_parameter_is_expected(fn, p, ff, index)
                        and not _constructor_pair_reads(fn, p, ff)
                    )
                    stored_hit = (
                        not is_recursive
                        and not deferred_init_fwd
                        and p not in fn.non_self_store_reads
                        and p in fn.field_writes
                        and bool(forwarded_opt)
                        and (stem in forwarded_stems or (p in repo_forwarded and len(shared) >= 3))
                    )
                    family_hit = (
                        not deferred_init_fwd
                        and bool(stem)
                        and stem in forwarded_stems
                        and p in repo_forwarded
                        and (len(forwarded_opt) >= 3 if is_recursive else len(forwarded_opt) >= 2)
                    )
                    local_read_hit = (
                        include_local_read
                        and not is_recursive
                        and p in fn.local_name_reads
                        and p not in fn.params_with_sink
                        and bool(forwarded_opt)
                        and not _unread_parameter_is_expected(fn, p, ff, index)
                        and not _constructor_pair_reads(fn, p, ff)
                    )
                    if unread_hit or stored_hit or family_hit or local_read_hit:
                        emit_key = (ff.path, fn.qualname, target.path, target.qualname, p)
                        if emit_key in emitted_keys:
                            continue
                        emitted_keys.add(emit_key)
                        owner_cls = ff.classes.get(fn.class_qualname) if fn.class_qualname else None
                        lookup_callee = (
                            owner_cls.name
                            if fn.name == "__init__" and owner_cls is not None
                            else fn.name
                        )
                        confidence, extra_ev = _format_param_proofs(
                            fn, ff, p, lookup_callee, caller_proofs, config_proofs
                        )
                        if confidence != "high" and _is_zero_caller_unexported_module_helper(
                            fn,
                            ff,
                            index,
                            incomplete_coverage=incomplete_coverage,
                            workspace_file_count=workspace_file_count,
                        ):
                            continue
                        if reported_out is not None:
                            reported_out.add((ff.path, fn.qualname, p))
                        findings.append(
                            Finding(
                                "delegating_wrapper_review",
                                fn.qualname,
                                ff.path,
                                call.line,
                                call.line,
                                confidence,
                                (
                                    f"delegating wrapper {fn.qualname} calls {target.qualname} without forwarding optional parameter {p}",
                                    *extra_ev,
                                ),
                                prov,
                            )
                        )
    return findings, inspected


def _collect_calls_by_callee(index: MutableResolutionIndex) -> dict[str, list[tuple[str, CallFact]]]:
    calls_by_callee: dict[str, list[tuple[str, CallFact]]] = {}
    for cpath, cff in sorted(index.files.items()):
        if _is_audit_excluded_path(cpath) or _is_mock_or_test_double_class(None, cpath):
            continue
        for call in cff.calls:
            if not call.callee_name:
                continue
            calls_by_callee.setdefault(call.callee_name, []).append((cpath, call))
    return calls_by_callee


def _init_param_forwarded_in_method(
    owner_cls: ClassFact | None,
    target_name: str,
    param_name: str,
) -> bool:
    """True when another instance method on `owner_cls` forwards `self.<param_name>` to `target_name`."""
    if owner_cls is None:
        return False
    for mname, method in owner_cls.methods.items():
        if mname == "__init__":
            continue
        if any(d in {"classmethod", "staticmethod"} for d in method.decorator_names):
            continue
        for c in method.own_calls:
            if c.callee_name != target_name or c._ast_node is None:
                continue
            if any(
                isinstance(arg, ast.Attribute)
                and isinstance(arg.value, ast.Name)
                and arg.value.id == "self"
                and arg.attr == param_name
                for arg in c._ast_node.args
            ):
                return True
            if any(
                kw.arg is not None
                and isinstance(kw.value, ast.Attribute)
                and isinstance(kw.value.value, ast.Name)
                and kw.value.value.id == "self"
                and kw.value.attr == param_name
                for kw in c._ast_node.keywords
            ):
                return True
    return False


def _is_unexercised_optional_init_param(
    fn: FunctionFact,
    ff: FileFacts,
    cls: ClassFact | None,
    name: str,
    callee_param_names: set[str],
    confidence: str,
    calls_by_callee: Mapping[str, Sequence[tuple[str, CallFact]]] | MutableResolutionIndex,
) -> bool:
    """Suppress dead-store noise on optional `__init__` params omitted at all non-dynamic call sites."""
    if fn.name != "__init__" or cls is None or confidence == "high" or name in callee_param_names:
        return False
    param = _parameter_map(fn).get(name)
    if param is None or param.default is None:
        return False
    if isinstance(calls_by_callee, MutableResolutionIndex):
        raw_calls = [
            (cff.path, call)
            for cff, call in calls_by_callee.calls_for_callee(cls.name)
            if not _is_audit_excluded_path(cff.path) and not _is_mock_or_test_double_class(None, cff.path)
        ]
    else:
        raw_calls = list(calls_by_callee.get(cls.name, ()))
    all_calls = [
        (cpath, call)
        for cpath, call in raw_calls
        if not (cpath == ff.path and call.owner_function == fn.qualname)
    ]
    if not all_calls:
        return False
    if any(call.has_varargs or call.has_kwargs for _, call in all_calls):
        return False
    pos_params = [p.name for p in fn.parameters if p.name not in {"self", "cls"} and p.kind in {"posonly", "positional"}]
    p_idx = pos_params.index(name) if name in pos_params else None
    for _, call in all_calls:
        if name in call.keyword_names:
            return False
        if p_idx is not None and p_idx < call.positional_count:
            return False
    return True


_DATA_EXPORT_METHODS = frozenset(
    {"to_dict", "as_dict", "to_json", "from_dict", "from_json", "keys", "items", "values", "copy"}
)


def _is_pure_data_export_container(cls: ClassFact) -> bool:
    """True when `cls` has only `__init__` (pure attribute stores) and optional dict/json helpers."""
    init_fn = cls.methods.get("__init__")
    if init_fn is None or init_fn.own_calls:
        return False
    for mname, method in cls.methods.items():
        if mname.startswith("__") and mname.endswith("__"):
            continue
        if mname not in _DATA_EXPORT_METHODS:
            return False
    return True


def _class_referenced_outside_file(cls: ClassFact, ff: FileFacts, index: MutableResolutionIndex) -> bool:
    short = cls.name
    if short in ff.module_all:
        return True
    for other_path, other_ff in index.files.items():
        if other_path == ff.path or _is_audit_excluded_path(other_path):
            continue
        if short in other_ff.imports or any(
            imp[0].endswith(f".{short}") or imp[1] == short for imp in other_ff.imports.values()
        ):
            return True
        if short in other_ff.attr_loads or any(
            c.callee_name == short or c.receiver_name == short for c in other_ff.calls
        ):
            return True
    # Also check same-file references outside the class definition itself.
    for other_fn in ff.functions.values():
        if other_fn.class_qualname == cls.qualname:
            continue
        if any(c.callee_name == short or c.receiver_name == short for c in other_fn.own_calls):
            return True
    return False


def _class_consumed_via_cross_file_dict(
    cls: ClassFact,
    dict_reflection_files: Sequence[FileFacts],
) -> bool:
    """True when another file uses `.__dict__` / `vars(...)` and imports or references `cls`."""
    short = cls.name
    for other_ff in dict_reflection_files:
        if short in other_ff.imports or any(
            imp[0].endswith(f".{short}") or imp[1] == short for imp in other_ff.imports.values()
        ):
            return True
        if short in other_ff.attr_loads or any(
            c.callee_name == short or c.receiver_name == short for c in other_ff.calls
        ):
            return True
    return False


def _cold_dead_store_findings(
    index: MutableResolutionIndex,
    all_attr_loads: set[str],
    *,
    incomplete_coverage: bool = False,
    caller_proofs: Mapping[tuple[str, str], Sequence[tuple[str | None, str, int]]] | None = None,
    config_proofs: Mapping[str, Sequence[str | tuple[str, str]]] | None = None,
    target_paths: frozenset[str] | None = None,
    workspace_file_count: int | None = None,
) -> list[Finding]:
    if incomplete_coverage:
        # Whole-repo unread-attribute claims are unsound when files were skipped by source_file_limit.
        return []
    effective_file_count = max(len(index.files), workspace_file_count or 0)
    findings: list[Finding] = []
    callee_params_by_class: dict[tuple[str, str], set[str]] = {}
    calls_source: Mapping[str, Sequence[tuple[str, CallFact]]] | MutableResolutionIndex = (
        index if target_paths is not None else _collect_calls_by_callee(index)
    )
    dict_reflection_files = [
        other_ff
        for other_path, other_ff in index.files.items()
        if not _is_audit_excluded_path(other_path)
        and ("__dict__" in other_ff.attr_loads or any(c.callee_name == "vars" for c in other_ff.calls))
    ]
    for path, ff in sorted(index.files.items()):
        if (
            (target_paths is not None and path not in target_paths)
            or _is_audit_excluded_path(path)
            or "__dict__" in ff.attr_loads
        ):
            continue
        for qn, fn in sorted(ff.functions.items()):
            if fn.class_qualname is None or fn.is_stub:
                continue
            if _is_mock_or_test_double_class(fn.class_qualname, path):
                continue
            candidate_names = [
                param.name
                for param in fn.parameters
                if param.name not in {"self", "cls"}
                and not param.name.startswith("_")
                and param.kind in {"positional", "kwonly"}
                and param.name in fn.field_writes
                and param.name not in fn.non_self_store_reads
                and param.name not in all_attr_loads
                and not _fn_ignores_param(fn, param.name)
            ]
            param_map = _parameter_map(fn)
            private_pairs = [
                (pname, attr_name)
                for pname, attr_name in fn.self_param_attr_stores
                if attr_name == f"_{pname}"
                and pname not in {"self", "cls"}
                and not pname.startswith("_")
                and (p_obj := param_map.get(pname)) is not None
                and p_obj.kind in {"positional", "kwonly"}
                and attr_name not in all_attr_loads
                and pname not in fn.non_self_store_sunk_params
                and not _fn_ignores_param(fn, pname)
            ]
            if not candidate_names and not private_pairs:
                continue
            cls = ff.classes.get(fn.class_qualname)
            if cls is not None and (
                _class_docstring_marks_test_double(cls)
                or _is_exception_class(cls, index)
                or _is_ctypes_struct_class(cls, index)
                or _class_defines_custom_setattr(cls, index)
                or _class_has_dynamic_self_attr_read(cls, index)
                or _is_data_model_class(cls, index)
                or _class_consumed_via_cross_file_dict(cls, dict_reflection_files)
            ):
                continue
            lookup_callee = (
                cls.name
                if fn.name == "__init__" and cls is not None
                else fn.name
            )
            # Tier 1: private `self._<param> = <param>` dead stores (repo-internal, so no sibling/callee gate)
            for pname, attr_name in private_pairs:
                if cls is not None and _has_data_descriptor(cls, attr_name, index):
                    continue
                confidence, extra_ev = _format_param_proofs(
                    fn, ff, pname, lookup_callee, caller_proofs, config_proofs
                )
                if effective_file_count >= 10 and confidence != "high" and _is_orphaned_subpackage_file(path, index):
                    continue
                if (
                    cls is not None
                    and confidence != "high"
                    and (
                        _is_pure_data_export_container(cls)
                        or (effective_file_count >= 5 and not _class_referenced_outside_file(cls, ff, index))
                    )
                ):
                    continue
                findings.append(
                    Finding(
                        "parameter_sink_review",
                        fn.qualname,
                        ff.path,
                        fn.line,
                        fn.end_line,
                        confidence,
                        (
                            f"parameter {pname} is only stored on self.{attr_name}, which is never read; verify its intended behavioral sink",
                            *extra_ev,
                        ),
                        "static_ast",
                    )
                )
            if not candidate_names:
                continue
            filtered_names = [
                name
                for name in candidate_names
                if cls is None or not _has_data_descriptor(cls, name, index)
            ]
            if not filtered_names:
                continue
            class_fields = set().union(*(m.field_writes for m in cls.methods.values())) if cls else set(fn.field_writes)
            callee_param_names: set[str] | None = None
            for name in filtered_names:
                stem = _prefix_stem(name)
                sibling_stem_read = bool(stem) and any(
                    other_field != name and _prefix_stem(other_field) == stem and other_field in all_attr_loads
                    for other_field in class_fields
                )
                if callee_param_names is None and (not sibling_stem_read or fn.name == "__init__"):
                    cache_key = (path, fn.class_qualname)
                    callee_param_names = callee_params_by_class.get(cache_key)
                    if callee_param_names is None:
                        callee_param_names = set()
                        methods_to_check = cls.methods.values() if cls else (fn,)
                        for method in methods_to_check:
                            for call in method.own_calls:
                                for target, _ in resolve_call_with_provenance(call, ff, index):
                                    callee_param_names.update(
                                        tp.name for tp in target.parameters if tp.name not in {"self", "cls"}
                                    )
                        callee_params_by_class[cache_key] = callee_param_names
                if not sibling_stem_read and name not in (callee_param_names or set()):
                    continue
                param_obj = param_map.get(name)
                if (
                    sibling_stem_read
                    and stem in _GENERIC_DEAD_STORE_STEMS
                    and name not in (callee_param_names or set())
                    and (param_obj is None or param_obj.default is None)
                ):
                    continue
                confidence, extra_ev = _format_param_proofs(
                    fn, ff, name, lookup_callee, caller_proofs, config_proofs
                )
                if effective_file_count >= 10 and confidence != "high" and _is_orphaned_subpackage_file(path, index):
                    continue
                if _is_unexercised_optional_init_param(
                    fn,
                    ff,
                    cls,
                    name,
                    callee_param_names or set(),
                    confidence,
                    calls_source,
                ):
                    continue
                if (
                    cls is not None
                    and confidence != "high"
                    and name not in (callee_param_names or set())
                    and (
                        _is_pure_data_export_container(cls)
                        or (effective_file_count >= 5 and not _class_referenced_outside_file(cls, ff, index))
                    )
                ):
                    continue
                findings.append(
                    Finding(
                        "parameter_sink_review",
                        fn.qualname,
                        ff.path,
                        fn.line,
                        fn.end_line,
                        confidence,
                        (
                            f"parameter {name} is only stored on self.{name}, which is never read; verify its intended behavioral sink",
                            *extra_ev,
                        ),
                        "static_ast",
                    )
                )
    return findings


_CLI_OR_FRAMEWORK_CALLBACK_DECORATORS = frozenset(
    {
        "command",
        "group",
        "option",
        "argument",
        "pass_context",
        "pass_obj",
        "make_pass_decorator",
        "callback",
        "subcommand",
        "task",
        "ctask",
        "route",
        "get",
        "post",
        "put",
        "patch",
        "delete",
        "websocket",
        "api_route",
        "field_validator",
        "model_validator",
        "validator",
        "root_validator",
        "fixture",
        "hookimpl",
        "receiver",
        "signal",
        "listener",
        "on_event",
        "event_handler",
        "abstractmethod",
        "overload",
        "override",
        "register",
    }
)
_INMEMORY_OR_TEST_DOUBLE_FN_RE = re.compile(
    r"(?:^|_)(?:inmemory|in_memory|mock|fake|stub|dummy)(?:_|$)",
    re.IGNORECASE,
)


def _is_inmemory_or_test_double_function(fn: FunctionFact) -> bool:
    return bool(_INMEMORY_OR_TEST_DOUBLE_FN_RE.search(fn.name))


def _is_zero_arg_main_argv(fn: FunctionFact, param_name: str, param_fact: ParameterFact) -> bool:
    """True for zero-argument `def main(argv=None):` entry points that do not invoke argparse."""
    if (
        fn.class_qualname is not None
        or fn.name != "main"
        or param_name != "argv"
        or param_fact.default is None
    ):
        return False
    return not any(
        c.callee_name in {"parse_args", "parse_known_args", "ArgumentParser"}
        for c in fn.own_calls
    )


def _build_interface_parity_maps(
    index: MutableResolutionIndex,
    *,
    candidate_method_names: frozenset[str] | None = None,
) -> tuple[dict[str, set[str]], dict[tuple[str, str], set[tuple[str, str]]]]:
    protocol_or_abc_methods: dict[str, set[str]] = {}
    concrete_method_reads: dict[tuple[str, str], set[tuple[str, str]]] = {}
    for ff in index.files.values():
        for cls in ff.classes.values():
            is_proto_or_abc = any(b.split(".")[-1] in {"Protocol", "ABC", "ABCMeta"} for b in cls.bases)
            for mname, method in cls.methods.items():
                if mname.startswith("_"):
                    continue
                if candidate_method_names is not None and mname not in candidate_method_names:
                    continue
                pnames = {p.name for p in method.parameters if p.name not in {"self", "cls"}}
                if is_proto_or_abc or "abstractmethod" in method.decorator_names:
                    protocol_or_abc_methods.setdefault(mname, set()).update(pnames)
                for pname in pnames:
                    if pname in method.local_name_reads:
                        concrete_method_reads.setdefault((mname, pname), set()).add((cls.path, cls.qualname))
    return protocol_or_abc_methods, concrete_method_reads
_NULL_OR_NOOP_CLASS_RE = re.compile(
    r"(?:Noop|NoOp|Null|InMemory|Inmemory|Replay|Recorded|Playback|Canned)"
)
_TEST_DOUBLE_DOCSTRING_MARKERS = (
    "test double",
    "test stand-in",
    "test standin",
    "stand-in for",
    "mock implementation",
    "stub implementation",
    "fake implementation",
    "replay transport",
    "for testing",
    "recorded replay",
    "in-memory implementation",
    "no-op implementation",
    "noop implementation",
)


def _class_docstring_marks_test_double(cls: ClassFact | None) -> bool:
    if cls is None or not cls.docstring:
        return False
    lowered = cls.docstring.lower()
    return any(marker in lowered for marker in _TEST_DOUBLE_DOCSTRING_MARKERS)


def _is_constant_or_noop_body(fn: FunctionFact) -> bool:
    """True when `fn` only logs/deletes or returns a constant/empty literal or raises."""
    node = fn._ast_node
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return True
    stmts = list(node.body)
    if (
        stmts
        and isinstance(stmts[0], ast.Expr)
        and isinstance(stmts[0].value, ast.Constant)
        and isinstance(stmts[0].value.value, str)
    ):
        stmts = stmts[1:]
    meaningful = [
        stmt
        for stmt in stmts
        if not isinstance(stmt, (ast.Pass, ast.Delete))
        and not (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant))
        and not (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call) and _is_logging_call(stmt.value))
    ]
    if not meaningful:
        return True
    if len(meaningful) == 1:
        stmt = meaningful[0]
        if isinstance(stmt, ast.Raise):
            return True
        if isinstance(stmt, ast.Return):
            val = stmt.value
            if val is None or isinstance(val, ast.Constant):
                return True
            if isinstance(val, (ast.List, ast.Tuple, ast.Dict, ast.Set)) and not (
                getattr(val, "elts", None) or getattr(val, "keys", None)
            ):
                return True
    return False


def _cold_unread_param_findings(
    index: MutableResolutionIndex,
    *,
    already_reported_wrapper_params: set[tuple[str, str, str]] | None = None,
    caller_proofs: Mapping[tuple[str, str], Sequence[tuple[str | None, str, int]]] | None = None,
    config_proofs: Mapping[str, Sequence[str | tuple[str, str]]] | None = None,
    target_paths: frozenset[str] | None = None,
    workspace_file_count: int | None = None,
) -> list[Finding]:
    """Detect unread parameters on concrete non-override, non-callback functions/methods.

    Covers:
    - Tier 2: forwarding wrappers (including required keyword-only parameters) that forward
      multiple sibling keywords by name (`k=k`) while omitting an unread parameter.
    - Tier 3: concrete non-Protocol/non-ABC/non-noop functions and methods with unread
      optional parameters (excluding structural interface-parity implementations).
    """
    reported = already_reported_wrapper_params or set()
    effective_file_count = max(len(index.files), workspace_file_count or 0)
    candidate_method_names: frozenset[str] | None = None
    if target_paths is not None:
        needed_methods: set[str] = set()
        for tpath in target_paths:
            tff = index.files.get(tpath)
            if tff is None or _is_audit_excluded_path(tpath):
                continue
            for tfn in tff.functions.values():
                if (
                    tfn.class_qualname is None
                    or tfn.name.startswith("_")
                    or tfn.is_stub
                    or _is_constant_or_noop_body(tfn)
                ):
                    continue
                if any(
                    p.name not in {"self", "cls"}
                    and not p.name.startswith("_")
                    and p.kind in {"posonly", "positional", "kwonly"}
                    and p.name not in tfn.local_name_reads
                    for p in tfn.parameters
                ):
                    needed_methods.add(tfn.name)
        candidate_method_names = frozenset(needed_methods)
    protocol_or_abc_methods, concrete_method_reads = (
        _build_interface_parity_maps(index, candidate_method_names=candidate_method_names)
        if candidate_method_names is None or candidate_method_names
        else ({}, {})
    )

    findings: list[Finding] = []
    for path, ff in sorted(index.files.items()):
        if (target_paths is not None and path not in target_paths) or _is_audit_excluded_path(path):
            continue
        for qn, fn in sorted(ff.functions.items()):
            if fn.is_stub or _is_constant_or_noop_body(fn):
                continue
            if _is_mock_or_test_double_class(fn.class_qualname, path) or _is_inmemory_or_test_double_function(fn):
                continue
            if fn.class_qualname and _NULL_OR_NOOP_CLASS_RE.search(fn.class_qualname):
                continue
            if fn.name.startswith("__") and fn.name.endswith("__"):
                continue
            expected_qual = f"{fn.class_qualname}.{fn.name}" if fn.class_qualname else fn.name
            if fn.qualname != expected_qual:
                continue
            if set(fn.decorator_names) & _CLI_OR_FRAMEWORK_CALLBACK_DECORATORS:
                continue
            if any(c.callee_name in {"locals", "vars", "eval", "exec"} for c in fn.own_calls):
                continue
            cls = ff.classes.get(fn.class_qualname) if fn.class_qualname else None
            if cls is not None and (cls.bases or _class_docstring_marks_test_double(cls)):
                continue
            all_pnames = {p.name for p in fn.parameters if p.name not in {"self", "cls"}}
            lookup_callee = cls.name if fn.name == "__init__" and cls is not None else fn.name
            for p in fn.parameters:
                if (
                    p.name in {"self", "cls"}
                    or p.name.startswith("_")
                    or p.kind not in {"posonly", "positional", "kwonly"}
                    or p.name in fn.local_name_reads
                ):
                    continue
                if (ff.path, fn.qualname, p.name) in reported:
                    continue
                if (
                    _fn_ignores_param(fn, p.name)
                    or _is_deprecation_sentinel_default(p.default)
                    or _is_zero_arg_main_argv(fn, p.name, p)
                    or _constructor_pair_reads(fn, p.name, ff)
                    or _is_mlir_context_kwonly_param(fn, p.name, p)
                ):
                    continue
                if cls is not None and not fn.name.startswith("_"):
                    if p.name in protocol_or_abc_methods.get(fn.name, ()):
                        continue
                    if concrete_method_reads.get((fn.name, p.name), set()) - {(cls.path, cls.qualname)}:
                        continue

                fwd_hit = False
                for call in fn.own_calls:
                    if call.has_kwargs or call._ast_node is None:
                        continue
                    fwd_kws = [
                        kw.arg
                        for kw in call._ast_node.keywords
                        if kw.arg
                        and isinstance(kw.value, ast.Name)
                        and kw.value.id == kw.arg
                        and kw.arg in all_pnames
                    ]
                    if p.name not in call.keyword_names and (
                        len(fwd_kws) >= 3 or (p.kind == "kwonly" and len(fwd_kws) >= 2)
                    ):
                        fwd_hit = True
                        break

                is_optional_unread = p.default is not None and p.default != "Constant(value=Ellipsis)"
                if not fwd_hit and not is_optional_unread:
                    continue

                confidence, extra_ev = _format_param_proofs(
                    fn, ff, p.name, lookup_callee, caller_proofs, config_proofs
                )
                if effective_file_count >= 10 and confidence != "high" and _is_orphaned_subpackage_file(path, index):
                    continue
                if fwd_hit:
                    detail = (
                        f"parameter {p.name} is never read while sibling parameters are forwarded; "
                        "verify its intended behavioral sink"
                    )
                else:
                    detail = (
                        f"optional parameter {p.name} is not read in the function body; "
                        "verify its intended behavioral sink"
                    )
                findings.append(
                    Finding(
                        "parameter_sink_review",
                        fn.qualname,
                        ff.path,
                        fn.line,
                        fn.end_line,
                        confidence,
                        (detail, *extra_ev),
                        "static_ast",
                    )
                )
    return findings


_ORM_SOFT_DELETE_SKIP_FN_RE = re.compile(
    r"(?:deleted|restore|purge|trash|archive|cleanup|history|audit)",
    re.IGNORECASE,
)
_SOFT_DELETE_ATTRS = frozenset({"deleted_at", "is_deleted", "deleted"})
_BROAD_EXCEPT_NAMES = frozenset({"Exception", "BaseException"})


def _dotted_expr_chain(node: ast.AST) -> tuple[str, ...]:
    parts: list[str] = []
    cur: ast.AST | None = node
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
        return tuple(reversed(parts))
    return ()


def _iter_non_nested_nodes(node: ast.AST) -> Iterable[ast.AST]:
    yield node
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        yield from _iter_non_nested_nodes(child)


def _extract_select_primary_model(call: ast.Call) -> str | None:
    if isinstance(call.func, ast.Name):
        cname = call.func.id
    elif isinstance(call.func, ast.Attribute):
        cname = call.func.attr
    else:
        return None
    if cname != "select" or not call.args:
        return None
    arg0 = call.args[0]
    if isinstance(arg0, ast.Call) and isinstance(arg0.func, ast.Name) and arg0.func.id == "col" and arg0.args:
        arg0 = arg0.args[0]
    if isinstance(arg0, ast.Name) and arg0.id[:1].isupper():
        return arg0.id
    if isinstance(arg0, ast.Attribute) and isinstance(arg0.value, ast.Name) and arg0.value.id[:1].isupper():
        return arg0.value.id
    return None


def _expr_has_soft_delete_filter(pred: ast.AST) -> tuple[bool, bool]:
    """Return `(has_active_non_deleted_filter, mentions_soft_delete_attr)` for an ORM predicate."""
    mentions = False
    for node in _iter_non_nested_nodes(pred):
        if isinstance(node, ast.Attribute) and node.attr in _SOFT_DELETE_ATTRS:
            mentions = True
            break
    if not mentions:
        return False, False
    for node in _iter_non_nested_nodes(pred):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "is_":
            if (
                len(node.args) == 1
                and isinstance(node.args[0], ast.Constant)
                and node.args[0].value is None
                and any(isinstance(sub, ast.Attribute) and sub.attr in _SOFT_DELETE_ATTRS for sub in _iter_non_nested_nodes(node.func.value))
            ):
                return True, True
        elif isinstance(node, ast.Compare) and len(node.ops) == 1 and len(node.comparators) == 1:
            op = node.ops[0]
            rhs = node.comparators[0]
            if (
                isinstance(op, (ast.Eq, ast.Is))
                and isinstance(rhs, ast.Constant)
                and rhs.value in (None, False)
                and any(isinstance(sub, ast.Attribute) and sub.attr in _SOFT_DELETE_ATTRS for sub in _iter_non_nested_nodes(node.left))
            ):
                return True, True
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Invert):
            if any(isinstance(sub, ast.Attribute) and sub.attr in {"is_deleted", "deleted"} for sub in _iter_non_nested_nodes(node.operand)):
                return True, True
    return False, True


@dataclass
class _OrmSelectQuery:
    fn: FunctionFact
    model: str
    line: int
    predicates: list[ast.AST]


def _collect_orm_queries_in_fn(fn: FunctionFact) -> list[_OrmSelectQuery]:
    fn_node = fn._ast_node
    if not isinstance(fn_node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return []
    queries: list[_OrmSelectQuery] = []
    by_var: dict[str, _OrmSelectQuery] = {}
    seen_calls: set[int] = set()

    def _unwrap_chain(call: ast.Call) -> tuple[ast.Call, list[ast.Call]]:
        chain: list[ast.Call] = [call]
        cur = call
        while isinstance(cur.func, ast.Attribute) and isinstance(cur.func.value, ast.Call):
            cur = cur.func.value
            chain.append(cur)
        chain.reverse()
        return cur, chain

    def _scan_expr_for_chain(expr: ast.AST) -> _OrmSelectQuery | None:
        if isinstance(expr, ast.Await):
            expr = expr.value
        if not isinstance(expr, ast.Call):
            return None
        if id(expr) in seen_calls:
            return None
        root, chain = _unwrap_chain(expr)
        for c in chain:
            seen_calls.add(id(c))
        model = _extract_select_primary_model(root)
        preds: list[ast.AST] = []
        if model is not None:
            for c in chain[1:]:
                if isinstance(c.func, ast.Attribute) and c.func.attr in {"where", "filter"}:
                    preds.extend(c.args)
            q = _OrmSelectQuery(fn=fn, model=model, line=root.lineno, predicates=preds)
            queries.append(q)
            return q
        if isinstance(root.func, ast.Attribute) and isinstance(root.func.value, ast.Name):
            base_q = by_var.get(root.func.value.id)
            if base_q is not None:
                for c in chain:
                    if isinstance(c.func, ast.Attribute) and c.func.attr in {"where", "filter"}:
                        base_q.predicates.extend(c.args)
                return base_q
        return None

    def _walk_stmt_order(stmts: Sequence[ast.stmt]) -> None:
        for stmt in stmts:
            if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
                q = _scan_expr_for_chain(stmt.value)
                if q is not None:
                    by_var[stmt.targets[0].id] = q
            elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name) and stmt.value is not None:
                q = _scan_expr_for_chain(stmt.value)
                if q is not None:
                    by_var[stmt.target.id] = q
            for sub in _iter_non_nested_nodes(stmt):
                if isinstance(sub, ast.Call) and id(sub) not in seen_calls:
                    _scan_expr_for_chain(sub)

    _walk_stmt_order(fn_node.body)
    return queries


def _orm_soft_delete_findings_for_file(ff: FileFacts) -> list[Finding]:
    all_queries: list[_OrmSelectQuery] = []
    for fn in sorted(ff.functions.values(), key=lambda f: (f.line, f.qualname)):
        if fn.is_stub or _is_mock_or_test_double_class(fn.class_qualname, ff.path):
            continue
        all_queries.extend(_collect_orm_queries_in_fn(fn))
    if not all_queries:
        return []

    by_model: dict[str, list[tuple[_OrmSelectQuery, bool, bool, set[str]]]] = {}
    for q in all_queries:
        has_sd = False
        mentions_sd = False
        cols: set[str] = set()
        for pred in q.predicates:
            sd_ok, sd_ref = _expr_has_soft_delete_filter(pred)
            has_sd = has_sd or sd_ok
            mentions_sd = mentions_sd or sd_ref
            for sub in _iter_non_nested_nodes(pred):
                if (
                    isinstance(sub, ast.Attribute)
                    and isinstance(sub.value, ast.Name)
                    and sub.value.id == q.model
                    and sub.attr not in _SOFT_DELETE_ATTRS
                ):
                    cols.add(sub.attr)
        by_model.setdefault(q.model, []).append((q, has_sd, mentions_sd, cols))

    findings: list[Finding] = []
    for model, rows in sorted(by_model.items()):
        guarded = [row for row in rows if row[1]]
        if len(guarded) < 2:
            continue
        guarded_cols = set().union(*(row[3] for row in guarded))
        for q, has_sd, mentions_sd, cols in rows:
            if has_sd or mentions_sd:
                continue
            if _ORM_SOFT_DELETE_SKIP_FN_RE.search(q.fn.name):
                continue
            if any("deleted" in p.name.lower() for p in q.fn.parameters):
                continue
            if len(cols) < 3 or not (cols & guarded_cols):
                continue
            col_list = ", ".join(sorted(cols)[:4])
            findings.append(
                Finding(
                    "sibling_guard_asymmetry",
                    q.fn.qualname,
                    ff.path,
                    q.line,
                    q.line,
                    "candidate",
                    (
                        f"select({model}) filters on {len(cols)} columns ({col_list}) but omits soft-delete filter enforced by {len(guarded)} sibling queries in module",
                    ),
                    "static_ast",
                )
            )
    return findings


def _except_handler_names(handler: ast.ExceptHandler) -> tuple[str, ...]:
    if handler.type is None:
        return ("BaseException",)
    names: list[str] = []
    nodes = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    for item in nodes:
        chain = _dotted_expr_chain(item)
        if chain:
            names.append(chain[-1])
    return tuple(names)


_SAFE_ACCESSOR_METHODS = frozenset(
    {
        "get", "items", "keys", "values", "copy", "strip", "lstrip", "rstrip",
        "split", "lower", "upper", "format", "join",
        "append", "extend", "add", "update", "pop", "remove", "discard", "clear", "insert", "setdefault",
        "monotonic", "perf_counter", "time",
        "debug", "info", "warning", "error", "exception", "critical",
    }
)


def _post_await_uncaught_recheck_findings(fn: FunctionFact, ff: FileFacts) -> list[Finding]:
    fn_node = fn._ast_node
    if not isinstance(fn_node, ast.AsyncFunctionDef):
        return []
    # Track dotted call -> (first_try_line, required_exceptions, await_seen_since_try)
    caught_calls: dict[str, tuple[int, set[str], bool]] = {}
    retry_exempt_calls: set[str] = set()
    model_dump_vars: set[str] = set()
    findings: list[Finding] = []
    seen_lines: set[int] = set()

    def _mark_await_seen() -> None:
        for key, (tline, excs, _) in list(caught_calls.items()):
            caught_calls[key] = (tline, excs, True)

    def _is_model_dump_call(expr: ast.AST) -> bool:
        if isinstance(expr, ast.Call) and isinstance(expr.func, ast.Attribute):
            if expr.func.attr in {"model_dump", "dict"}:
                return True
        return False

    def _visit_expr_calls(
        expr: ast.AST,
        active_caught: set[str],
        *,
        allow_record: bool = False,
        is_tail_return: bool = False,
    ) -> list[str]:
        seen_dotted: list[str] = []
        for node in _iter_non_nested_nodes(expr):
            if isinstance(node, ast.Await):
                _mark_await_seen()
            elif isinstance(node, ast.Call):
                chain = _dotted_expr_chain(node.func)
                if len(chain) >= 2 and chain[0] not in {"self", "cls"} and chain[-1] not in _SAFE_ACCESSOR_METHODS:
                    dotted = ".".join(chain)
                    # Suppress json.dumps(data) when `data` came from `.model_dump(...)` / `.dict()`.
                    if (
                        dotted == "json.dumps"
                        and node.args
                        and (
                            _is_model_dump_call(node.args[0])
                            or (isinstance(node.args[0], ast.Name) and node.args[0].id in model_dump_vars)
                        )
                    ):
                        continue
                    seen_dotted.append(dotted)
                    specific_caught = active_caught - _BROAD_EXCEPT_NAMES
                    if specific_caught and allow_record:
                        prev = caught_calls.get(dotted)
                        if prev is None:
                            caught_calls[dotted] = (node.lineno, set(specific_caught), False)
                        else:
                            caught_calls[dotted] = (prev[0], prev[1] | specific_caught, False)
                    elif dotted in caught_calls:
                        if is_tail_return and dotted in retry_exempt_calls:
                            continue
                        tline, req_exc, seen_await = caught_calls[dotted]
                        if seen_await and not (active_caught & (req_exc | _BROAD_EXCEPT_NAMES)):
                            if node.lineno not in seen_lines:
                                seen_lines.add(node.lineno)
                                findings.append(
                                    Finding(
                                        "sibling_guard_asymmetry",
                                        fn.qualname,
                                        ff.path,
                                        node.lineno,
                                        node.lineno,
                                        "candidate",
                                        (
                                            f"post-await call {dotted}(...) omits try/except ({', '.join(sorted(req_exc))}) guard enforced at line {tline}",
                                        ),
                                        "static_ast",
                                    )
                                )
        return seen_dotted

    def _handler_refreshes_and_falls_through(handlers: Sequence[ast.ExceptHandler]) -> bool:
        for h in handlers:
            if not h.body:
                continue
            last_stmt = h.body[-1]
            if isinstance(last_stmt, (ast.Raise, ast.Return)):
                continue
            has_refresh = any(
                isinstance(sub, (ast.Await, ast.Call))
                for hs in h.body
                for sub in _iter_non_nested_nodes(hs)
            )
            if has_refresh:
                return True
        return False

    def _walk_stmts(stmts: Sequence[ast.stmt], active_caught: set[str], *, allow_record: bool = False) -> None:
        for idx, stmt in enumerate(stmts):
            if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
                if _is_model_dump_call(stmt.value):
                    model_dump_vars.add(stmt.targets[0].id)
            elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name) and stmt.value is not None:
                if _is_model_dump_call(stmt.value):
                    model_dump_vars.add(stmt.target.id)
            if isinstance(stmt, ast.Try):
                try_exc = set(active_caught)
                for h in stmt.handlers:
                    try_exc.update(_except_handler_names(h))
                try_has_await = any(
                    isinstance(sub, ast.Await)
                    for body_s in stmt.body
                    for sub in _iter_non_nested_nodes(body_s)
                )
                small_sync_try = len(stmt.body) <= 2 and not try_has_await
                before_keys = set(caught_calls)
                _walk_stmts(stmt.body, try_exc, allow_record=(allow_record or small_sync_try))
                # Exclude `except` handler bodies so error-recovery retries (e.g. cleanup-and-retry) never flag.
                if _handler_refreshes_and_falls_through(stmt.handlers):
                    for bs in stmt.body:
                        for sub in _iter_non_nested_nodes(bs):
                            if isinstance(sub, ast.Call):
                                chain = _dotted_expr_chain(sub.func)
                                if len(chain) >= 2 and chain[0] not in {"self", "cls"}:
                                    retry_exempt_calls.add(".".join(chain))
                    retry_exempt_calls.update(set(caught_calls) - before_keys)
                _walk_stmts(stmt.orelse, active_caught, allow_record=allow_record)
                continue
            if isinstance(stmt, ast.If):
                _visit_expr_calls(stmt.test, active_caught, allow_record=allow_record)
                _walk_stmts(stmt.body, active_caught, allow_record=allow_record)
                _walk_stmts(stmt.orelse, active_caught, allow_record=allow_record)
                continue
            if isinstance(stmt, (ast.With, ast.AsyncWith)):
                for item in stmt.items:
                    _visit_expr_calls(item.context_expr, active_caught, allow_record=allow_record)
                _walk_stmts(stmt.body, active_caught, allow_record=allow_record)
                continue
            if isinstance(stmt, (ast.For, ast.AsyncFor, ast.While)):
                iter_expr = stmt.test if isinstance(stmt, ast.While) else stmt.iter
                _visit_expr_calls(iter_expr, active_caught, allow_record=allow_record)
                _walk_stmts(stmt.body, active_caught, allow_record=allow_record)
                _walk_stmts(stmt.orelse, active_caught, allow_record=allow_record)
                continue
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            is_tail_ret = isinstance(stmt, ast.Return) and idx == len(stmts) - 1
            _visit_expr_calls(stmt, active_caught, allow_record=allow_record, is_tail_return=is_tail_ret)

    _walk_stmts(fn_node.body, set())
    return findings


def _asgi_middleware_url_path_findings(fn: FunctionFact, ff: FileFacts) -> list[Finding]:
    if fn.class_qualname is None or fn.name != "__call__":
        return []
    pos_names = [p.name for p in fn.parameters if p.name != "self"]
    if tuple(pos_names[:3]) != ("scope", "receive", "send"):
        return []
    fn_node = fn._ast_node
    if not isinstance(fn_node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return []
    for sub in _iter_non_nested_nodes(fn_node):
        if (
            isinstance(sub, ast.Subscript)
            and isinstance(sub.value, ast.Name)
            and sub.value.id == "scope"
            and isinstance(sub.slice, ast.Constant)
            and sub.slice.value == "path"
        ):
            return []
        if (
            isinstance(sub, ast.Call)
            and isinstance(sub.func, ast.Attribute)
            and sub.func.attr == "get"
            and isinstance(sub.func.value, ast.Name)
            and sub.func.value.id == "scope"
            and sub.args
            and isinstance(sub.args[0], ast.Constant)
            and sub.args[0].value == "path"
        ):
            return []

    findings: list[Finding] = []
    seen_if_lines: set[int] = set()
    for node in _iter_non_nested_nodes(fn_node):
        if not isinstance(node, ast.If) or node.lineno in seen_if_lines:
            continue
        for sub in _iter_non_nested_nodes(node.test):
            if (
                isinstance(sub, ast.Attribute)
                and sub.attr == "path"
                and isinstance(sub.value, ast.Attribute)
                and sub.value.attr == "url"
            ):
                seen_if_lines.add(node.lineno)
                findings.append(
                    Finding(
                        "sibling_guard_asymmetry",
                        fn.qualname,
                        ff.path,
                        sub.lineno,
                        sub.lineno,
                        "candidate",
                        (
                            "ASGI __call__ gates request flow using request.url.path instead of raw scope['path']",
                        ),
                        "static_ast",
                    )
                )
                break
    return findings


def _cold_python_sibling_guard_findings(index: MutableResolutionIndex) -> list[Finding]:
    findings: list[Finding] = []
    for path, ff in sorted(index.files.items()):
        if _is_audit_excluded_path(path) or _is_mock_or_test_double_class(None, path):
            continue
        findings.extend(_orm_soft_delete_findings_for_file(ff))
        for fn in sorted(ff.functions.values(), key=lambda f: (f.line, f.qualname)):
            if fn.is_stub or _is_mock_or_test_double_class(fn.class_qualname, path):
                continue
            findings.extend(_post_await_uncaught_recheck_findings(fn, ff))
            findings.extend(_asgi_middleware_url_path_findings(fn, ff))
    return findings


def _cold_override_findings(
    index: MutableResolutionIndex,
    *,
    incomplete_coverage: bool = False,
) -> list[Finding]:
    findings: list[Finding] = []
    for path, ff in sorted(index.files.items()):
        if _is_audit_excluded_path(path):
            continue
        for cls in sorted(ff.classes.values(), key=lambda c: (c.line, c.qualname)):
            for override in sorted(cls.methods.values(), key=lambda f: (f.line, f.qualname)):
                if (
                    override.name in {"__init__", "__new__"}
                    or override.name.startswith("_")
                    or _has_kwarg(override)
                    or any(p.kind == "vararg" for p in override.parameters)
                    or _is_not_implemented_override_stub(override)
                ):
                    continue
                base, _ = _nearest_base_method(cls, override.name, index)
                if base is None or _is_audit_excluded_path(base.path) or override.is_async != base.is_async:
                    continue
                if incomplete_coverage and base.path != ff.path and base.class_qualname:
                    base_short = base.class_qualname.split(".")[-1]
                    if len(index.classes_by_short.get(base_short, {})) > 1:
                        continue
                base_params = _parameter_map(base)
                override_params = _parameter_map(override)
                evidence = []
                for name, base_param in base_params.items():
                    if name in {"self", "cls"}:
                        continue
                    override_param = override_params.get(name)
                    if override_param is None:
                        continue
                    incompatible_kinds = (
                        (base_param.kind == "posonly" and override_param.kind == "kwonly")
                        or (base_param.kind == "positional" and override_param.kind in {"posonly", "kwonly"})
                        or (base_param.kind == "kwonly" and override_param.kind == "posonly")
                    )
                    if incompatible_kinds:
                        evidence.append(
                            f"override parameter {name} kind {override_param.kind} may not accept base calls ({base_param.kind})"
                        )
                if evidence:
                    findings.append(
                        Finding(
                            "override_signature_review",
                            override.qualname,
                            override.path,
                            override.line,
                            override.end_line,
                            "candidate",
                            tuple(evidence),
                            "static_ast",
                        )
                    )
    return findings


def audit_index(
    index: MutableResolutionIndex,
    *,
    include_local_read: bool = False,
    incomplete_coverage: bool = False,
    config_files: Mapping[str, str] | None = None,
    template_files: Mapping[str, str] | None = None,
) -> tuple[list[Finding], int]:
    """Scan a workspace snapshot without a diff for standing wrapper, dead-store, and override contracts."""
    caller_proofs, config_proofs = _collect_param_proofs(index, config_files)
    forwarded_to_target = _collect_forwarded_keywords(index)
    reported_wrapper_params: set[tuple[str, str, str]] = set()
    wrapper_findings, inspected = _cold_wrapper_findings(
        index,
        forwarded_to_target,
        include_local_read=include_local_read,
        incomplete_coverage=incomplete_coverage,
        caller_proofs=caller_proofs,
        config_proofs=config_proofs,
        reported_out=reported_wrapper_params,
    )
    all_attr_loads: set[str] = set()
    for ff in index.files.values():
        all_attr_loads.update(ff.attr_loads)
        all_attr_loads.update(ff.external_attr_stores)
    if template_files:
        all_attr_loads.update(_extract_template_attr_loads(template_files))
    dead_store_findings = _cold_dead_store_findings(
        index,
        all_attr_loads,
        incomplete_coverage=incomplete_coverage,
        caller_proofs=caller_proofs,
        config_proofs=config_proofs,
    )
    unread_param_findings = _cold_unread_param_findings(
        index,
        already_reported_wrapper_params=reported_wrapper_params,
        caller_proofs=caller_proofs,
        config_proofs=config_proofs,
    )
    override_findings = _cold_override_findings(index, incomplete_coverage=incomplete_coverage)
    python_guard_findings = _cold_python_sibling_guard_findings(index)
    combined = [
        *wrapper_findings,
        *dead_store_findings,
        *unread_param_findings,
        *override_findings,
        *python_guard_findings,
    ]
    filtered = [f for f in combined if not is_vendored_path(f.path)]
    return deduplicate_findings(filtered), inspected


def audit_workspace(
    files: Mapping[str, str],
    *,
    cache: FactCache | None = None,
    stub_files: Mapping[str, str] | None = None,
    runtime_edges: Iterable[ObservedCallEdge] | None = None,
    include_local_read: bool = False,
    incomplete_coverage: bool = False,
    config_files: Mapping[str, str] | None = None,
    template_files: Mapping[str, str] | None = None,
) -> list[Finding]:
    """Audit a complete Python source mapping at rest for standing contract defects."""
    parse = cache.load if cache is not None else parse_file
    normalized, stub_files = _split_stubs_and_sources(files, stub_files)
    parsed_files = {
        path: facts
        for path, text in normalized.items()
        if (facts := parse(path, text)).parse_error is None
    }
    parsed_stubs = parse_stub_tree(stub_files) if stub_files else None
    index = build_index(parsed_files, stub_files=parsed_stubs, runtime_edges=runtime_edges)
    findings, _ = audit_index(
        index,
        include_local_read=include_local_read,
        incomplete_coverage=incomplete_coverage,
        config_files=config_files,
        template_files=template_files,
    )
    return findings
