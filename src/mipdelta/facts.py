from __future__ import annotations

import ast
import io
import operator
import re
import tokenize
from dataclasses import replace
from pathlib import PurePosixPath
from typing import Iterable

from .model import CallFact, ClassFact, FileFacts, FunctionFact, ParameterFact


def module_name(path: str) -> str:
    clean = path.replace("\\", "/").lstrip("/")
    p = PurePosixPath(clean)
    parts = list(p.with_suffix("").parts)
    if parts and parts[0] == "src" and len(parts) > 1:
        parts = parts[1:]
    if parts and parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def dotted(node: ast.AST | None) -> tuple[str, ...]:
    if isinstance(node, ast.Name):
        return (node.id,)
    if isinstance(node, ast.Attribute):
        prefix = dotted(node.value)
        return (prefix + (node.attr,)) if prefix else ()
    return ()


def _annotation_head(node: ast.expr | None) -> str | None:
    """Extract primary named type from simple annotations (e.g. Reporter, Optional[Reporter], Reporter | None)."""
    if node is None:
        return None
    if isinstance(node, ast.Name):
        return None if node.id in {"None", "Any", "object"} else node.id
    if isinstance(node, ast.Attribute):
        chain = dotted(node)
        return ".".join(chain) if chain else None
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        try:
            parsed = ast.parse(node.value, mode="eval")
            return _annotation_head(parsed.body)
        except SyntaxError:
            return None
    if isinstance(node, ast.Subscript):
        head = dotted(node.value)
        if head and head[-1] in {"Optional", "ClassVar", "Final"}:
            return _annotation_head(node.slice)
        if head and head[-1] == "Union" and isinstance(node.slice, ast.Tuple):
            candidates = [t for elt in node.slice.elts if (t := _annotation_head(elt))]
            return candidates[0] if len(candidates) == 1 else None
        return ".".join(head) if head else None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        left = _annotation_head(node.left)
        right = _annotation_head(node.right)
        if left and not right:
            return left
        if right and not left:
            return right
        return None
    return None


def _return_allows_none(node: ast.expr | None) -> bool:
    """Return True if a return annotation explicitly permits None (Optional[T], T | None, None, Any)."""
    if node is None:
        return False
    if isinstance(node, ast.Constant):
        if node.value is None:
            return True
        if isinstance(node.value, str):
            try:
                parsed = ast.parse(node.value, mode="eval")
                return _return_allows_none(parsed.body)
            except SyntaxError:
                return "None" in node.value or "Optional" in node.value
    if isinstance(node, ast.Name):
        return node.id in {"None", "Any", "object"}
    if isinstance(node, ast.Subscript):
        head = dotted(node.value)
        if head and head[-1] == "Optional":
            return True
        if head and head[-1] == "Union":
            if isinstance(node.slice, ast.Tuple):
                return any(_return_allows_none(e) for e in node.slice.elts)
            return _return_allows_none(node.slice)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return _return_allows_none(node.left) or _return_allows_none(node.right)
    return False


def _extract_narrow_caught_exceptions(handlers: list[ast.ExceptHandler]) -> tuple[str, ...] | None:
    """Return sorted caught exception leaf names if all handlers are narrow, or None if broad (Exception/BaseException/bare)."""
    if not handlers:
        return ()
    caught: set[str] = set()
    for handler in handlers:
        if handler.type is None:
            return None
        elts = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
        for elt in elts:
            chain = dotted(elt)
            if not chain:
                return None
            leaf = chain[-1]
            if leaf in {"Exception", "BaseException"}:
                return None
            caught.add(leaf)
    return tuple(sorted(caught))


_FOLDABLE = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.FloorDiv: operator.floordiv,
    ast.LShift: operator.lshift,
    ast.Pow: operator.pow,
}


def _fold_number(node: ast.expr) -> int | float | None:
    """Value of a small arithmetic expression over number literals, such as `2**16`."""
    if isinstance(node, ast.Constant):
        return node.value if type(node.value) in (int, float) else None
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        value = _fold_number(node.operand)
        if value is None:
            return None
        return -value if isinstance(node.op, ast.USub) else value
    if isinstance(node, ast.BinOp) and type(node.op) in _FOLDABLE:
        left, right = _fold_number(node.left), _fold_number(node.right)
        if left is None or right is None:
            return None
        if isinstance(node.op, (ast.Pow, ast.LShift)) and not (abs(left) <= 2**32 and abs(right) <= 64):
            # Keep the result small enough to compute while parsing.
            return None
        try:
            value = _FOLDABLE[type(node.op)](left, right)
        except (ArithmeticError, TypeError, ValueError):
            return None
        if isinstance(value, int) and value.bit_length() > 256:
            # A product of bounded powers can still grow past what int-to-text conversion allows.
            return None
        return value if type(value) in (int, float) else None
    return None


def _default_text(node: ast.expr | None) -> str | None:
    """Text that is equal for defaults of equal value, where that is cheap to know."""
    if node is None:
        return None
    if not isinstance(node, ast.Constant):
        value = _fold_number(node)
        if value is not None:
            node = ast.Constant(value=value, kind=None)
    return ast.dump(node, include_attributes=False)


_OWN_SCOPE = (
    ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda,
    ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp,
)


# Expressions whose value could be a function, class, or bound method. Literals are not.
_CALLABLE_VALUES = (
    ast.Name, ast.Attribute, ast.Call, ast.Lambda, ast.IfExp, ast.BoolOp, ast.Subscript, ast.NamedExpr, ast.Await,
)


def callable_stores(body: list[ast.stmt], *, attribute_of: str | None = None) -> frozenset[str]:
    """Names one scope assigns from an expression that could be a callable.

    A loop target, a `del`, an annotation without a value, and an assignment of a literal
    do not count. With `attribute_of`, collect attributes assigned on that name instead,
    as in `self.finish = self._safe`.
    """
    names: set[str] = set()
    pending: list[ast.AST] = list(body)
    while pending:
        node = pending.pop()
        if isinstance(node, _OWN_SCOPE):
            continue
        pending.extend(ast.iter_child_nodes(node))
        if isinstance(node, ast.Assign):
            targets, value = list(node.targets), node.value
        elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
            targets, value = [node.target], node.value
        else:
            continue
        if not isinstance(value, _CALLABLE_VALUES):
            continue
        while targets:
            target = targets.pop()
            if isinstance(target, (ast.Tuple, ast.List)):
                targets.extend(target.elts)
            elif attribute_of is None and isinstance(target, ast.Name):
                names.add(target.id)
            elif (
                attribute_of is not None
                and isinstance(target, ast.Attribute)
                and isinstance(target.value, ast.Name)
                and target.value.id == attribute_of
            ):
                names.add(target.attr)
    return frozenset(names)


def _scope_stores(body: list[ast.stmt], counts: dict[str, int]) -> None:
    """Count every way one scope binds or unbinds a name, without entering nested scopes."""
    pending: list[ast.AST] = list(body)
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            counts[node.name] = counts.get(node.name, 0) + 1
        if isinstance(node, _OWN_SCOPE):
            continue
        if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
            counts[node.id] = counts.get(node.id, 0) + 1
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                bound = alias.asname or alias.name.split(".")[0]
                counts[bound] = counts.get(bound, 0) + 1
        pending.extend(ast.iter_child_nodes(node))


def _module_constants(tree: ast.Module) -> dict[str, str]:
    """Small literal values of module names that are bound exactly once.

    Keys are the default text of a reference to the name, so a parameter default can be
    looked up directly. A name is left out when anything else could give it another
    value: a second binding, an import, a `global` statement, or a class attribute of the
    same name, which is what a method's default would read.
    """
    stores: dict[str, int] = {}
    _scope_stores(tree.body, stores)
    excluded: dict[str, int] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Global):
            for name in node.names:
                excluded[name] = 1
        elif isinstance(node, ast.ClassDef):
            _scope_stores(node.body, excluded)

    constants: dict[str, str] = {}
    for statement in tree.body:
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target, value = statement.targets[0], statement.value
        elif isinstance(statement, ast.AnnAssign) and statement.value is not None:
            target, value = statement.target, statement.value
        else:
            continue
        if not isinstance(target, ast.Name) or stores.get(target.id) != 1 or target.id in excluded:
            continue
        small_literal = isinstance(value, ast.Constant) and not (
            isinstance(value.value, (str, bytes)) and len(value.value) > 200
        )
        if small_literal or _fold_number(value) is not None:
            reference = _default_text(ast.Name(id=target.id, ctx=ast.Load()))
            constants[reference] = _default_text(value)
    return constants


def _parameters(args: ast.arguments) -> tuple[tuple[ParameterFact, ...], tuple[tuple[str, str], ...]]:
    rows: list[ParameterFact] = []
    annotations: list[tuple[str, str]] = []
    pos = list(args.posonlyargs) + list(args.args)
    defaults = [None] * (len(pos) - len(args.defaults)) + list(args.defaults)
    posonly_count = len(args.posonlyargs)
    for index, (arg, default) in enumerate(zip(pos, defaults)):
        kind = "posonly" if index < posonly_count else "positional"
        rows.append(ParameterFact(arg.arg, kind, _default_text(default)))
        ann = _annotation_head(arg.annotation)
        if ann:
            annotations.append((arg.arg, ann))
    if args.vararg:
        rows.append(ParameterFact(args.vararg.arg, "vararg", None))
    for arg, default in zip(args.kwonlyargs, args.kw_defaults):
        rows.append(ParameterFact(arg.arg, "kwonly", _default_text(default)))
        ann = _annotation_head(arg.annotation)
        if ann:
            annotations.append((arg.arg, ann))
    if args.kwarg:
        rows.append(ParameterFact(args.kwarg.arg, "kwarg", None))
    return tuple(rows), tuple(annotations)


def _value_names(node: ast.AST, *, in_lambda: bool = False) -> tuple[str, ...]:
    found: list[str] = []

    def visit(cur: ast.AST, deferred: bool) -> None:
        if isinstance(cur, ast.Lambda):
            visit(cur.body, True)
            return
        if isinstance(cur, ast.Call):
            fn_chain = dotted(cur.func)
            is_partial = bool(fn_chain and fn_chain[-1] == "partial")
            if deferred or is_partial:
                visit(cur.func, deferred)
            for idx, arg in enumerate(cur.args):
                visit(arg, True if (is_partial and idx == 0) else deferred)
            for kw in cur.keywords:
                visit(kw.value, deferred)
            return
        if isinstance(cur, ast.Name):
            if cur.id not in found:
                found.append(cur.id)
            return
        if isinstance(cur, ast.Attribute):
            chain = dotted(cur)
            if chain:
                value = ".".join(chain)
                if value not in found:
                    found.append(value)
                return
        for child in ast.iter_child_nodes(cur):
            visit(child, deferred)

    visit(node, in_lambda)
    return tuple(found)


def _adapter_keywords(value: ast.expr) -> list[tuple[str, tuple[str, ...]]]:
    """Keywords a lambda or functools.partial supplies to the callable it wraps."""
    rows: list[tuple[str, tuple[str, ...]]] = []
    if isinstance(value, ast.Lambda):
        for nested in ast.walk(value.body):
            if isinstance(nested, ast.Call):
                nested_chain = dotted(nested.func)
                if nested_chain:
                    rows.append((nested_chain[-1], tuple(arg.arg for arg in nested.keywords if arg.arg)))
    elif isinstance(value, ast.Call):
        fn_chain = dotted(value.func)
        if fn_chain and fn_chain[-1] == "partial" and value.args:
            target_chain = dotted(value.args[0])
            if target_chain:
                rows.append((target_chain[-1], tuple(arg.arg for arg in value.keywords if arg.arg)))
    return rows


def _call_fact(
    node: ast.Call,
    path: str,
    owner: str | None,
    *,
    unpack_target_arity: int | None = None,
    result_dereferenced: bool = False,
    enclosing_caught_exceptions: tuple[str, ...] = (),
    result_consumer: ast.AST | None = None,
    under_broad_except: bool = False,
    forwarded_params: frozenset[str] = frozenset(),
) -> CallFact | None:
    chain = dotted(node.func)
    constructed = None
    receiver_name = None
    receiver_chain: tuple[str, ...] = ()
    callee_name = ""

    if isinstance(node.func, ast.Attribute):
        callee_name = node.func.attr
        receiver = node.func.value
        if isinstance(receiver, ast.Name):
            receiver_name = receiver.id
            receiver_chain = (receiver.id,)
        elif isinstance(receiver, ast.Attribute):
            receiver_chain = dotted(receiver)
            if receiver_chain:
                receiver_name = receiver_chain[0]
        elif isinstance(receiver, ast.Call) and isinstance(receiver.func, ast.Name):
            constructed = receiver.func.id
            if not chain:
                chain = (constructed, callee_name)
    elif chain:
        callee_name = chain[-1]

    if not chain and not (constructed and callee_name):
        return None
    if not callee_name:
        callee_name = chain[-1]

    vals: list[str] = []
    has_varargs = False
    has_kwargs = False
    callback_wrapped_keywords: list[tuple[str, tuple[str, ...]]] = []
    for arg in node.args:
        if isinstance(arg, ast.Starred):
            has_varargs = True
            vals.extend(_value_names(arg.value))
        else:
            vals.extend(_value_names(arg))
            callback_wrapped_keywords.extend(_adapter_keywords(arg))
    for kw in node.keywords:
        if kw.arg is None:
            has_kwargs = True
        vals.extend(_value_names(kw.value))
        callback_wrapped_keywords.extend(_adapter_keywords(kw.value))
    pos_count = sum(1 for arg in node.args if not isinstance(arg, ast.Starred))
    return CallFact(
        path,
        node.lineno,
        owner,
        callee_name,
        chain,
        receiver_name,
        constructed,
        pos_count,
        tuple(kw.arg for kw in node.keywords if kw.arg),
        tuple(dict.fromkeys(vals)),
        tuple(callback_wrapped_keywords),
        has_varargs,
        has_kwargs,
        receiver_chain,
        unpack_target_arity,
        result_dereferenced,
        enclosing_caught_exceptions,
        node,
        result_consumer,
        under_broad_except,
        forwarded_params,
    )


def _getattr_literal_name(node: ast.Call) -> str | None:
    if (
        isinstance(node.func, ast.Name)
        and node.func.id in {"getattr", "hasattr"}
        and len(node.args) >= 2
        and isinstance(node.args[1], ast.Constant)
        and isinstance(node.args[1].value, str)
    ):
        return node.args[1].value
    return None


def _setattr_external_literal_name(node: ast.Call) -> str | None:
    if (
        isinstance(node.func, ast.Name)
        and node.func.id == "setattr"
        and len(node.args) >= 2
        and not (isinstance(node.args[0], ast.Name) and node.args[0].id in {"self", "cls"})
        and isinstance(node.args[1], ast.Constant)
        and isinstance(node.args[1].value, str)
    ):
        return node.args[1].value
    return None


def _collect_attr_loads(nodes: Iterable[ast.AST]) -> set[str]:
    names: set[str] = set()
    for root in nodes:
        for child in ast.walk(root):
            if isinstance(child, ast.Attribute) and isinstance(child.ctx, ast.Load):
                names.add(child.attr)
            elif isinstance(child, ast.Call):
                attr_name = _getattr_literal_name(child)
                if attr_name:
                    names.add(attr_name)
    return names


class _CallContextScanner(ast.NodeVisitor):
    def __init__(self) -> None:
        self._result_consumers: dict[int, ast.AST] = {}

    def visit_Await(self, node: ast.Await) -> None:
        if isinstance(node.value, ast.Call):
            self._result_consumers[id(node.value)] = node
        self.generic_visit(node)

    def visit_AsyncFor(self, node: ast.AsyncFor) -> None:
        if isinstance(node.iter, ast.Call):
            self._result_consumers[id(node.iter)] = node
        self.generic_visit(node)

    def visit_For(self, node: ast.For) -> None:
        if isinstance(node.iter, ast.Call):
            self._result_consumers[id(node.iter)] = node
        self.generic_visit(node)

    def visit_comprehension(self, node: ast.comprehension) -> None:
        # Recorded for both kinds. Readers check `is_async` to tell them apart.
        if isinstance(node.iter, ast.Call):
            self._result_consumers[id(node.iter)] = node
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        for arg in node.args:
            if isinstance(arg, ast.Call):
                self._result_consumers[id(arg)] = node
        for keyword in node.keywords:
            if isinstance(keyword.value, ast.Call):
                self._result_consumers[id(keyword.value)] = node
        self.generic_visit(node)


class _FunctionScanner(_CallContextScanner):
    """Single-pass intra-function fact collector (eliminating secondary ast.parse passes)."""

    def __init__(self) -> None:
        super().__init__()
        self.reads: set[str] = set()
        self.writes: set[str] = set()
        self.calls: list[ast.Call] = []
        self.local_name_reads: set[str] = set()
        self.local_name_stores: set[str] = set()
        self.non_self_store_reads: set[str] = set()
        self.attr_loads: set[str] = set()
        self.external_attr_stores: set[str] = set()
        self._self_store_rhs_nodes: set[int] = set()
        self.self_param_attr_stores: list[tuple[str, str]] = []
        self.direct_self_param_store_stmts: set[int] = set()
        self.bare_truthy_checks: list[tuple[str, int]] = []
        self.self_attr_annotations: list[tuple[str, str]] = []
        self.nested_declarations: list[ast.AST] = []
        self.return_tuple_arities: set[int] = set()
        self.has_non_tuple_return: bool = False
        self.has_non_none_return: bool = False
        self.has_explicit_none_return: bool = False
        self.raised_exceptions: set[str] = set()
        self.guarded_raises: list[tuple[str, tuple[str, ...]]] = []
        self._guard_names: list[frozenset[str]] = []
        self.call_unpack_arity: dict[int, int] = {}
        self.assigned_call_vars: dict[str, int] = {}
        self.dereferenced_calls: set[int] = set()
        self.dereferenced_vars: set[str] = set()
        self.guarded_vars: set[str] = set()
        self.call_caught_exceptions: dict[int, tuple[str, ...]] = {}
        self.calls_under_broad_except: set[int] = set()
        self._try_caught_stack: list[tuple[str, ...]] = []

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self.nested_declarations.append(node)
        for child in ast.walk(node):
            if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Load):
                self.local_name_reads.add(child.id)
                self.non_self_store_reads.add(child.id)
            elif isinstance(child, ast.Attribute) and isinstance(child.ctx, ast.Load):
                self.attr_loads.add(child.attr)
            elif (
                isinstance(child, ast.Attribute)
                and isinstance(child.ctx, ast.Store)
                and not (isinstance(child.value, ast.Name) and child.value.id in {"self", "cls"})
            ):
                self.external_attr_stores.add(child.attr)
            elif isinstance(child, ast.Call):
                attr_name = _getattr_literal_name(child)
                if attr_name:
                    self.attr_loads.add(attr_name)
                if ext_store := _setattr_external_literal_name(child):
                    self.external_attr_stores.add(ext_store)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.nested_declarations.append(node)

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Load):
            self.local_name_reads.add(node.id)
            if id(node) not in self._self_store_rhs_nodes:
                self.non_self_store_reads.add(node.id)
        else:
            self.local_name_stores.add(node.id)

    def visit_If(self, node: ast.If) -> None:
        if isinstance(node.test, ast.Name):
            self.bare_truthy_checks.append((node.test.id, node.test.lineno))
        tested = frozenset(child.id for child in ast.walk(node.test) if isinstance(child, ast.Name))
        self.guarded_vars.update(tested)
        self._guard_names.append(tested)
        self.generic_visit(node)
        self._guard_names.pop()

    def visit_IfExp(self, node: ast.IfExp) -> None:
        for child in ast.walk(node.test):
            if isinstance(child, ast.Name):
                self.guarded_vars.add(child.id)
        self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign) -> None:
        if len(node.targets) == 1:
            target = node.targets[0]
            if (
                isinstance(target, ast.Attribute)
                and isinstance(target.value, ast.Name)
                and target.value.id == "self"
                and isinstance(node.value, ast.Name)
                and not node.value.id.startswith("_")
                and target.attr in {node.value.id, f"_{node.value.id}"}
            ):
                self._self_store_rhs_nodes.add(id(node.value))
                self.self_param_attr_stores.append((node.value.id, target.attr))
                self.direct_self_param_store_stmts.add(id(node))
            elif isinstance(node.value, ast.Call):
                if isinstance(target, (ast.Tuple, ast.List)) and not any(isinstance(e, ast.Starred) for e in target.elts):
                    self.call_unpack_arity[id(node.value)] = len(target.elts)
                elif isinstance(target, ast.Name):
                    self.assigned_call_vars[target.id] = id(node.value)
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if (
            isinstance(node.target, ast.Attribute)
            and isinstance(node.target.value, ast.Name)
            and node.target.value.id == "self"
        ):
            ann = _annotation_head(node.annotation)
            if ann:
                self.self_attr_annotations.append((node.target.attr, ann))
            if (
                isinstance(node.value, ast.Name)
                and not node.value.id.startswith("_")
                and node.target.attr in {node.value.id, f"_{node.value.id}"}
            ):
                self._self_store_rhs_nodes.add(id(node.value))
                self.self_param_attr_stores.append((node.value.id, node.target.attr))
                self.direct_self_param_store_stmts.add(id(node))
        elif isinstance(node.target, ast.Name) and isinstance(node.value, ast.Call):
            self.assigned_call_vars[node.target.id] = id(node.value)
        self.generic_visit(node)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if isinstance(node.ctx, ast.Load):
            self.attr_loads.add(node.attr)
        elif (
            isinstance(node.ctx, ast.Store)
            and not (isinstance(node.value, ast.Name) and node.value.id in {"self", "cls"})
        ):
            self.external_attr_stores.add(node.attr)
        if isinstance(node.value, ast.Name) and node.value.id == "self":
            if isinstance(node.ctx, (ast.Store, ast.Del)):
                self.writes.add(node.attr)
            else:
                self.reads.add(node.attr)
        elif isinstance(node.value, ast.Call):
            self.dereferenced_calls.add(id(node.value))
        elif isinstance(node.value, ast.Name) and isinstance(node.ctx, ast.Load):
            self.dereferenced_vars.add(node.value.id)
        self.generic_visit(node)

    def visit_Subscript(self, node: ast.Subscript) -> None:
        target = node.value
        if (
            isinstance(node.ctx, (ast.Store, ast.Del))
            and isinstance(target, ast.Attribute)
            and isinstance(target.value, ast.Name)
            and target.value.id == "self"
        ):
            self.writes.add(target.attr)
        elif isinstance(target, ast.Call) and isinstance(node.ctx, ast.Load):
            self.dereferenced_calls.add(id(target))
        elif isinstance(target, ast.Name) and isinstance(node.ctx, ast.Load):
            self.dereferenced_vars.add(target.id)
        self.generic_visit(node)

    def visit_Return(self, node: ast.Return) -> None:
        if node.value is None or (isinstance(node.value, ast.Constant) and node.value.value is None):
            self.has_explicit_none_return = True
        else:
            self.has_non_none_return = True
            if isinstance(node.value, ast.Tuple) and not any(isinstance(e, ast.Starred) for e in node.value.elts):
                self.return_tuple_arities.add(len(node.value.elts))
            else:
                self.has_non_tuple_return = True
        self.generic_visit(node)

    def visit_Raise(self, node: ast.Raise) -> None:
        name = None
        if node.exc is not None:
            if isinstance(node.exc, ast.Call):
                chain = dotted(node.exc.func)
                # `raise self.make_error(...)` raises whatever the factory returns.
                if chain and chain[-1][:1].isupper():
                    name = chain[-1]
            elif isinstance(node.exc, (ast.Name, ast.Attribute)):
                chain = dotted(node.exc)
                if chain and chain[-1][:1].isupper():
                    name = chain[-1]
        if name is not None:
            self.raised_exceptions.add(name)
            # Names tested by the enclosing if statements that lead to this raise.
            guards = sorted(frozenset().union(*self._guard_names)) if self._guard_names else []
            self.guarded_raises.append((name, tuple(guards)))
        self.generic_visit(node)

    def visit_Try(self, node: ast.Try) -> None:
        caught = _extract_narrow_caught_exceptions(node.handlers)
        push_frame = caught is None or bool(caught)
        if push_frame:
            self._try_caught_stack.append(caught)
        for stmt in node.body:
            self.visit(stmt)
        if push_frame:
            self._try_caught_stack.pop()
        for handler in node.handlers:
            self.visit(handler)
        for stmt in node.orelse:
            self.visit(stmt)
        for stmt in node.finalbody:
            self.visit(stmt)

    visit_TryStar = visit_Try

    def visit_Call(self, node: ast.Call) -> None:
        if (
            isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Attribute)
            and isinstance(node.func.value.value, ast.Name)
            and node.func.value.value.id == "self"
            and node.func.attr in {"append", "extend", "add", "update", "insert", "remove", "discard", "clear"}
        ):
            self.writes.add(node.func.value.attr)
        if None in self._try_caught_stack:
            self.calls_under_broad_except.add(id(node))
        elif self._try_caught_stack:
            merged: set[str] = set()
            for c in self._try_caught_stack:
                if c:
                    merged.update(c)
            if merged:
                self.call_caught_exceptions[id(node)] = tuple(sorted(merged))
        if merged := _getattr_literal_name(node):
            self.attr_loads.add(merged)
        if ext_store := _setattr_external_literal_name(node):
            self.external_attr_stores.add(ext_store)
        self.calls.append(node)
        super().visit_Call(node)


_PRAGMA_RE = re.compile(
    r"\bmip-delta\s*:\s*(?:intentional-sink|ignore)\s*\(([^)]*)\)",
    re.IGNORECASE,
)
_LOGGING_RECEIVERS = frozenset({
    "log", "logger", "_log", "_logger", "logging", "structlog", "console", "stderr", "stdout",
})
_LOGGING_METHODS = frozenset({
    "debug", "info", "warning", "warn", "error", "exception", "critical", "fatal", "log", "trace", "write", "print",
})
_LOGGING_BUILTINS = frozenset({"print", "pprint", "pformat", "breakpoint"})
_VALIDATION_PREFIXES = (
    "validate", "check", "verify", "ensure", "assert", "sanitize", "guard", "require",
)
_PURE_VALUE_BUILTINS = frozenset({
    "abs", "all", "any", "ascii", "bin", "bool", "bytes", "callable", "chr",
    "dict", "dir", "divmod", "enumerate", "filter", "float", "format", "frozenset",
    "getattr", "hasattr", "hash", "hex", "id", "int", "isinstance", "issubclass",
    "iter", "len", "list", "map", "max", "min", "oct", "ord", "pow", "range",
    "repr", "reversed", "round", "set", "slice", "sorted", "str", "sum", "tuple",
    "type", "zip",
})
_MUTATING_METHODS = frozenset({"append", "extend", "update", "setdefault", "add", "insert"})


def _extract_pragma_comments(text: str) -> dict[int, tuple[str, ...]]:
    """Parse `# mip-delta: intentional-sink(...)` and `# mip-delta: ignore(...)` comments via tokenize."""
    if "mip-delta" not in text.lower():
        return {}
    by_line: dict[int, list[str]] = {}
    try:
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type != tokenize.COMMENT:
                continue
            for match in _PRAGMA_RE.finditer(tok.string):
                names = [part.strip() for part in match.group(1).split(",") if part.strip()]
                if names:
                    by_line.setdefault(tok.start[0], []).extend(names)
    except (tokenize.TokenError, IndentationError):
        pass
    return {line: tuple(dict.fromkeys(names)) for line, names in by_line.items()}


def _is_logging_call(node: ast.Call) -> bool:
    chain = dotted(node.func)
    if len(chain) == 1 and chain[0] in _LOGGING_BUILTINS:
        return True
    if isinstance(node.func, ast.Attribute):
        method = node.func.attr.lower()
        if chain == ("warnings", "warn"):
            return True
        if len(chain) >= 2:
            recv = chain[-2].lower()
            if (recv in _LOGGING_RECEIVERS or recv.endswith(("_log", "_logger"))) and method in _LOGGING_METHODS:
                return True
            if recv == "traceback" and method.startswith("print"):
                return True
            if recv in {"self", "cls"} and method in {"log", "debug"}:
                return True
        elif isinstance(node.func.value, ast.Call):
            inner = dotted(node.func.value.func)
            if inner and inner[-1].lower() in {"getlogger", "get_logger"} and method in _LOGGING_METHODS:
                return True
    return False


def _is_validation_call(node: ast.Call) -> bool:
    chain = dotted(node.func)
    if not chain:
        return False
    leaf = chain[-1].lstrip("_").lower()
    return leaf.startswith(_VALIDATION_PREFIXES)


def _target_names(target: ast.AST, *, include_ignored: bool = False) -> list[str]:
    names: list[str] = []
    pending = [target]
    while pending:
        cur = pending.pop()
        if isinstance(cur, ast.Name):
            if include_ignored or cur.id not in {"self", "cls", "_"}:
                names.append(cur.id)
        elif isinstance(cur, (ast.Tuple, ast.List)):
            pending.extend(cur.elts)
        elif isinstance(cur, ast.Starred):
            pending.append(cur.value)
        elif not include_ignored and isinstance(cur, (ast.Subscript, ast.Attribute)):
            if isinstance(cur.value, ast.Name) and cur.value.id not in {"self", "cls", "_"}:
                names.append(cur.value.id)
    return names


def _is_self_attr_target(target: ast.AST) -> bool:
    pending = [target]
    while pending:
        cur = pending.pop()
        if isinstance(cur, (ast.Tuple, ast.List)):
            pending.extend(cur.elts)
        elif isinstance(cur, ast.Starred):
            pending.append(cur.value)
        elif isinstance(cur, ast.Attribute) and isinstance(cur.value, ast.Name) and cur.value.id == "self":
            return True
        elif isinstance(cur, ast.Subscript) and isinstance(cur.value, ast.Attribute):
            if isinstance(cur.value.value, ast.Name) and cur.value.value.id == "self":
                return True
    return False


def _expr_load_names(node: ast.AST, bound: frozenset[str] = frozenset()) -> set[str]:
    found: set[str] = set()

    def visit(cur: ast.AST, cur_bound: frozenset[str]) -> None:
        if isinstance(cur, ast.Name):
            if isinstance(cur.ctx, ast.Load) and cur.id not in cur_bound:
                found.add(cur.id)
            return
        if isinstance(cur, ast.Lambda):
            lbound = set(cur_bound)
            for arg in (*cur.args.posonlyargs, *cur.args.args, *cur.args.kwonlyargs):
                lbound.add(arg.arg)
            if cur.args.vararg:
                lbound.add(cur.args.vararg.arg)
            if cur.args.kwarg:
                lbound.add(cur.args.kwarg.arg)
            visit(cur.body, frozenset(lbound))
            return
        if isinstance(cur, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            cbound = set(cur_bound)
            for gen in cur.generators:
                visit(gen.iter, frozenset(cbound))
                cbound.update(_target_names(gen.target, include_ignored=True))
                frozen = frozenset(cbound)
                for cond in gen.ifs:
                    visit(cond, frozen)
            frozen = frozenset(cbound)
            if isinstance(cur, ast.DictComp):
                visit(cur.key, frozen)
                visit(cur.value, frozen)
            else:
                visit(cur.elt, frozen)
            return
        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return
        for child in ast.iter_child_nodes(cur):
            visit(child, cur_bound)

    visit(node, bound)
    return found


def _has_non_trivial_call(expr: ast.AST) -> bool:
    pending = [expr]
    while pending:
        cur = pending.pop()
        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        if isinstance(cur, ast.Await):
            return True
        if isinstance(cur, ast.Call):
            if not _is_logging_call(cur) and not _is_validation_call(cur):
                chain = dotted(cur.func)
                if not (len(chain) == 1 and chain[0] in _PURE_VALUE_BUILTINS):
                    return True
        pending.extend(ast.iter_child_nodes(cur))
    return False


def _stmts_always_exit(stmts: list[ast.stmt]) -> bool:
    return bool(stmts) and isinstance(stmts[-1], (ast.Return, ast.Raise, ast.Break, ast.Continue))


def _analyze_defuse(
    body: list[ast.stmt],
    calls: list[ast.Call],
    param_names: set[str],
    *,
    direct_self_store_stmts: frozenset[int] = frozenset(),
) -> tuple[dict[int, frozenset[str]], frozenset[str], frozenset[str]]:
    """Propagate parameter dependencies forward in control-flow order and classify behavioral sinks."""
    if not param_names:
        return {}, frozenset(), frozenset()

    init_env: dict[str, frozenset[str]] = {p: frozenset({p}) for p in param_names}
    call_forwarded: dict[int, set[str]] = {}
    sunk: set[str] = set()
    non_self_sunk: set[str] = set()
    closure_reads: set[str] = set()
    max_loop_iters = max(2, len(param_names) + 1)

    def join_envs(
        a: dict[str, frozenset[str]], b: dict[str, frozenset[str]]
    ) -> dict[str, frozenset[str]]:
        out = dict(a)
        for name, vals in b.items():
            out[name] = out.get(name, frozenset()) | vals
        return out

    def params_in(expr: ast.AST, env: dict[str, frozenset[str]]) -> frozenset[str]:
        out: set[str] = set()
        for name in _expr_load_names(expr):
            if name in env:
                out.update(env[name])
        return frozenset(out)

    def apply_target(
        tgt: ast.AST,
        rhs: frozenset[str],
        env: dict[str, frozenset[str]],
        ctrl: frozenset[str],
    ) -> None:
        if isinstance(tgt, ast.Name):
            if tgt.id not in {"self", "cls", "_"}:
                if rhs:
                    env[tgt.id] = rhs
                else:
                    env.pop(tgt.id, None)
        elif isinstance(tgt, (ast.Tuple, ast.List)):
            for elt in tgt.elts:
                apply_target(elt, rhs, env, ctrl)
        elif isinstance(tgt, ast.Starred):
            apply_target(tgt.value, rhs, env, ctrl)
        elif isinstance(tgt, ast.Subscript):
            eval_expr(tgt.slice, env, ctrl)
            sub_rhs = rhs | params_in(tgt.slice, env)
            if sub_rhs:
                for n in _target_names(tgt.value):
                    env[n] = env.get(n, frozenset()) | sub_rhs
        elif isinstance(tgt, ast.Attribute):
            if rhs:
                for n in _target_names(tgt.value):
                    env[n] = env.get(n, frozenset()) | rhs

    def eval_expr(
        node: ast.AST,
        env: dict[str, frozenset[str]],
        ctrl: frozenset[str],
    ) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return
        if isinstance(node, ast.Lambda):
            lbound: set[str] = {
                a.arg for a in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)
            }
            if node.args.vararg:
                lbound.add(node.args.vararg.arg)
            if node.args.kwarg:
                lbound.add(node.args.kwarg.arg)
            lam_env = {k: v for k, v in env.items() if k not in lbound}
            eval_expr(node.body, lam_env, ctrl)
            return
        if isinstance(node, ast.NamedExpr):
            eval_expr(node.value, env, ctrl)
            apply_target(node.target, params_in(node.value, env) | ctrl, env, ctrl)
            return
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            comp_env = dict(env)
            for gen in node.generators:
                eval_expr(gen.iter, comp_env, ctrl)
                apply_target(gen.target, params_in(gen.iter, comp_env) | ctrl, comp_env, ctrl)
                for cond in gen.ifs:
                    eval_expr(cond, comp_env, ctrl)
            if isinstance(node, ast.DictComp):
                eval_expr(node.key, comp_env, ctrl)
                eval_expr(node.value, comp_env, ctrl)
            else:
                eval_expr(node.elt, comp_env, ctrl)
            return
        if isinstance(node, ast.Call):
            eval_expr(node.func, env, ctrl)
            fwd: set[str] = set()
            for arg in node.args:
                eval_expr(arg, env, ctrl)
                fwd.update(params_in(arg, env))
            for kw in node.keywords:
                eval_expr(kw.value, env, ctrl)
                fwd.update(params_in(kw.value, env))
            if fwd:
                call_forwarded.setdefault(id(node), set()).update(fwd)
            if (
                isinstance(node.func, ast.Attribute)
                and node.func.attr in _MUTATING_METHODS
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id not in {"self", "cls", "_"}
            ):
                var = node.func.value.id
                mut_rhs = frozenset(fwd) | ctrl
                if mut_rhs:
                    env[var] = env.get(var, frozenset()) | mut_rhs
            return
        for child in ast.iter_child_nodes(node):
            eval_expr(child, env, ctrl)

    def record_rhs_call_sink(expr: ast.AST, env: dict[str, frozenset[str]]) -> bool:
        if not _has_non_trivial_call(expr):
            return False
        val = expr.value if isinstance(expr, ast.Await) else expr
        if isinstance(val, ast.Call) and not _is_logging_call(val) and not _is_validation_call(val):
            fn_p = params_in(val.func, env)
            sunk.update(fn_p)
            non_self_sunk.update(fn_p)
        return True

    def exec_stmts(
        stmts: list[ast.stmt],
        env: dict[str, frozenset[str]],
        ctrl: frozenset[str],
        guard_params: frozenset[str],
    ) -> tuple[dict[str, frozenset[str]], bool, bool]:
        has_effect = False
        has_non_self_effect = False
        for stmt in stmts:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                inner_bound: set[str] = {
                    a.arg for a in (*stmt.args.posonlyargs, *stmt.args.args, *stmt.args.kwonlyargs)
                }
                if stmt.args.vararg:
                    inner_bound.add(stmt.args.vararg.arg)
                if stmt.args.kwarg:
                    inner_bound.add(stmt.args.kwarg.arg)
                free_loads = {
                    child.id
                    for child in ast.walk(stmt)
                    if isinstance(child, ast.Name)
                    and isinstance(child.ctx, ast.Load)
                    and child.id not in inner_bound
                    and child.id not in {"self", "cls", "_"}
                }
                closure_reads.update(free_loads)
                captured: set[str] = set()
                for fname in free_loads:
                    if fname in env:
                        captured.update(env[fname])
                sunk.update(captured)
                non_self_sunk.update(captured)
                bound = frozenset(captured) | ctrl
                if bound:
                    env[stmt.name] = bound
                else:
                    env.pop(stmt.name, None)
            elif isinstance(stmt, (ast.ClassDef, ast.Pass)):
                continue
            elif isinstance(stmt, ast.Return):
                if stmt.value is not None:
                    eval_expr(stmt.value, env, ctrl)
                    ret_p = params_in(stmt.value, env)
                    sunk.update(ret_p)
                    non_self_sunk.update(ret_p)
                has_effect = True
                has_non_self_effect = True
            elif isinstance(stmt, (ast.Break, ast.Continue)):
                has_effect = True
                has_non_self_effect = True
            elif isinstance(stmt, ast.Raise):
                if stmt.exc is not None:
                    eval_expr(stmt.exc, env, ctrl)
                    exc_params = params_in(stmt.exc, env)
                    raised_p = exc_params - guard_params if guard_params else exc_params
                    sunk.update(raised_p)
                    non_self_sunk.update(raised_p)
                if stmt.cause is not None:
                    eval_expr(stmt.cause, env, ctrl)
                    cause_p = params_in(stmt.cause, env)
                    sunk.update(cause_p)
                    non_self_sunk.update(cause_p)
            elif isinstance(stmt, ast.Assert):
                eval_expr(stmt.test, env, ctrl)
                if stmt.msg is not None:
                    eval_expr(stmt.msg, env, ctrl)
            elif isinstance(stmt, ast.Expr):
                eval_expr(stmt.value, env, ctrl)
                val = stmt.value.value if isinstance(stmt.value, ast.Await) else stmt.value
                if isinstance(val, ast.Yield):
                    if val.value is not None:
                        yp = params_in(val.value, env)
                        sunk.update(yp)
                        non_self_sunk.update(yp)
                    has_effect = True
                    has_non_self_effect = True
                elif isinstance(val, ast.YieldFrom):
                    yfp = params_in(val.value, env)
                    sunk.update(yfp)
                    non_self_sunk.update(yfp)
                    has_effect = True
                    has_non_self_effect = True
                elif isinstance(val, ast.Call):
                    if not _is_logging_call(val) and not _is_validation_call(val):
                        cp = call_forwarded.get(id(val), ())
                        fp = params_in(val.func, env)
                        sunk.update(cp)
                        sunk.update(fp)
                        non_self_sunk.update(cp)
                        non_self_sunk.update(fp)
                        has_effect = True
                        has_non_self_effect = True
            elif isinstance(stmt, ast.Assign):
                eval_expr(stmt.value, env, ctrl)
                val_p = params_in(stmt.value, env)
                rhs = val_p | ctrl
                is_direct_self_store = id(stmt) in direct_self_store_stmts
                if any(_is_self_attr_target(t) for t in stmt.targets):
                    sunk.update(val_p)
                    has_effect = True
                    if not is_direct_self_store:
                        non_self_sunk.update(val_p)
                        has_non_self_effect = True
                elif all(isinstance(t, ast.Name) and t.id == "_" for t in stmt.targets):
                    val = stmt.value.value if isinstance(stmt.value, ast.Await) else stmt.value
                    if isinstance(val, ast.Call) and not _is_logging_call(val) and not _is_validation_call(val):
                        sunk.update(val_p)
                        non_self_sunk.update(val_p)
                        has_effect = True
                        has_non_self_effect = True
                elif record_rhs_call_sink(stmt.value, env):
                    has_effect = True
                    has_non_self_effect = True
                for tgt in stmt.targets:
                    apply_target(tgt, rhs, env, ctrl)
            elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
                eval_expr(stmt.value, env, ctrl)
                val_p = params_in(stmt.value, env)
                rhs = val_p | ctrl
                is_direct_self_store = id(stmt) in direct_self_store_stmts
                if _is_self_attr_target(stmt.target):
                    sunk.update(val_p)
                    has_effect = True
                    if not is_direct_self_store:
                        non_self_sunk.update(val_p)
                        has_non_self_effect = True
                elif record_rhs_call_sink(stmt.value, env):
                    has_effect = True
                    has_non_self_effect = True
                apply_target(stmt.target, rhs, env, ctrl)
            elif isinstance(stmt, ast.AugAssign):
                eval_expr(stmt.value, env, ctrl)
                val_p = params_in(stmt.value, env)
                rhs = val_p | ctrl
                if isinstance(stmt.target, ast.Subscript):
                    eval_expr(stmt.target.slice, env, ctrl)
                    rhs = rhs | params_in(stmt.target.slice, env)
                if _is_self_attr_target(stmt.target):
                    sunk.update(val_p)
                    non_self_sunk.update(val_p)
                    has_effect = True
                    has_non_self_effect = True
                elif record_rhs_call_sink(stmt.value, env):
                    has_effect = True
                    has_non_self_effect = True
                if rhs:
                    for tname in _target_names(stmt.target):
                        env[tname] = env.get(tname, frozenset()) | rhs
            elif isinstance(stmt, ast.If):
                eval_expr(stmt.test, env, ctrl)
                test_params = params_in(stmt.test, env)
                if_ctrl = ctrl | test_params
                sub_guard = guard_params | test_params
                env_b, b_eff, b_ns_eff = exec_stmts(stmt.body, dict(env), if_ctrl, sub_guard)
                env_e, e_eff, e_ns_eff = exec_stmts(stmt.orelse, dict(env), if_ctrl, sub_guard)
                if b_eff or e_eff:
                    sunk.update(test_params)
                    has_effect = True
                if b_ns_eff or e_ns_eff:
                    non_self_sunk.update(test_params)
                    has_non_self_effect = True
                body_exits = _stmts_always_exit(stmt.body)
                else_exits = _stmts_always_exit(stmt.orelse)
                if body_exits and not else_exits:
                    env = env_e
                elif else_exits and not body_exits:
                    env = env_b
                else:
                    env = join_envs(env_b, env_e)
            elif isinstance(stmt, ast.While):
                eval_expr(stmt.test, env, ctrl)
                test_params = params_in(stmt.test, env)
                sunk.update(test_params)
                non_self_sunk.update(test_params)
                env_loop = dict(env)
                for _ in range(max_loop_iters):
                    loop_test_p = params_in(stmt.test, env_loop)
                    sunk.update(loop_test_p)
                    non_self_sunk.update(loop_test_p)
                    while_ctrl = ctrl | loop_test_p
                    env_after, _, _ = exec_stmts(stmt.body, dict(env_loop), while_ctrl, guard_params | loop_test_p)
                    eval_expr(stmt.test, env_after, ctrl)
                    merged = join_envs(env_loop, env_after)
                    if merged == env_loop:
                        break
                    env_loop = merged
                env_else, _, _ = exec_stmts(stmt.orelse, dict(env_loop), ctrl, guard_params)
                env = join_envs(env_loop, env_else)
                has_effect = True
                has_non_self_effect = True
            elif isinstance(stmt, (ast.For, ast.AsyncFor)):
                eval_expr(stmt.iter, env, ctrl)
                iter_params = params_in(stmt.iter, env)
                loop_ctrl = ctrl | iter_params
                env_loop = dict(env)
                b_eff = False
                b_ns_eff = False
                for _ in range(max_loop_iters):
                    env_iter = dict(env_loop)
                    apply_target(stmt.target, iter_params | ctrl, env_iter, ctrl)
                    env_after, step_eff, step_ns_eff = exec_stmts(stmt.body, env_iter, loop_ctrl, guard_params)
                    b_eff = b_eff or step_eff
                    b_ns_eff = b_ns_eff or step_ns_eff
                    merged = join_envs(env_loop, env_after)
                    if merged == env_loop:
                        break
                    env_loop = merged
                env_else, e_eff, e_ns_eff = exec_stmts(stmt.orelse, dict(env_loop), ctrl, guard_params)
                if b_eff or e_eff:
                    sunk.update(iter_params)
                    has_effect = True
                if b_ns_eff or e_ns_eff:
                    non_self_sunk.update(iter_params)
                    has_non_self_effect = True
                env = join_envs(env_loop, env_else)
            elif isinstance(stmt, (ast.With, ast.AsyncWith)):
                for item in stmt.items:
                    eval_expr(item.context_expr, env, ctrl)
                    ctx_params = params_in(item.context_expr, env)
                    sunk.update(ctx_params)
                    non_self_sunk.update(ctx_params)
                    if item.optional_vars is not None:
                        apply_target(item.optional_vars, ctx_params | ctrl, env, ctrl)
                env, b_eff, b_ns_eff = exec_stmts(stmt.body, env, ctrl, guard_params)
                has_effect = True if b_eff or stmt.items else has_effect
                has_non_self_effect = True if b_ns_eff or stmt.items else has_non_self_effect
            elif isinstance(stmt, (ast.Try, getattr(ast, "TryStar", ast.Try))):
                env_try, t_eff, t_ns_eff = exec_stmts(stmt.body, dict(env), ctrl, guard_params)
                handler_base = join_envs(env, env_try)
                live_post: list[dict[str, frozenset[str]]] = []
                env_else = dict(env_try)
                if not _stmts_always_exit(stmt.body):
                    env_else, o_eff, o_ns_eff = exec_stmts(stmt.orelse, dict(env_try), ctrl, guard_params)
                    t_eff = t_eff or o_eff
                    t_ns_eff = t_ns_eff or o_ns_eff
                    if not _stmts_always_exit(stmt.orelse):
                        live_post.append(env_else)
                for handler in stmt.handlers:
                    h_in = dict(handler_base)
                    if handler.name:
                        h_in.pop(handler.name, None)
                    env_h, h_eff, h_ns_eff = exec_stmts(handler.body, h_in, ctrl, guard_params)
                    t_eff = t_eff or h_eff
                    t_ns_eff = t_ns_eff or h_ns_eff
                    if not _stmts_always_exit(handler.body):
                        live_post.append(env_h)
                pre_final = live_post[0] if live_post else env_else
                for extra_env in live_post[1:]:
                    pre_final = join_envs(pre_final, extra_env)
                env, f_eff, f_ns_eff = exec_stmts(stmt.finalbody, dict(pre_final), ctrl, guard_params)
                has_effect = has_effect or t_eff or f_eff
                has_non_self_effect = has_non_self_effect or t_ns_eff or f_ns_eff
            elif hasattr(ast, "Match") and isinstance(stmt, ast.Match):
                eval_expr(stmt.subject, env, ctrl)
                subj_params = params_in(stmt.subject, env)
                match_ctrl = ctrl | subj_params
                live_cases: list[dict[str, frozenset[str]]] = [dict(env)]
                m_eff = False
                m_ns_eff = False
                for case in stmt.cases:
                    case_in = dict(env)
                    case_ctrl = match_ctrl
                    if case.guard is not None:
                        eval_expr(case.guard, case_in, ctrl)
                        case_ctrl = match_ctrl | params_in(case.guard, case_in)
                    env_c, c_eff, c_ns_eff = exec_stmts(case.body, case_in, case_ctrl, guard_params | subj_params)
                    m_eff = m_eff or c_eff
                    m_ns_eff = m_ns_eff or c_ns_eff
                    if not _stmts_always_exit(case.body):
                        live_cases.append(env_c)
                if m_eff:
                    sunk.update(subj_params)
                    has_effect = True
                if m_ns_eff:
                    non_self_sunk.update(subj_params)
                    has_non_self_effect = True
                merged_cases = live_cases[0]
                for extra_case in live_cases[1:]:
                    merged_cases = join_envs(merged_cases, extra_case)
                env = merged_cases
        return env, has_effect, has_non_self_effect

    final_env, _, _ = exec_stmts(body, init_env, frozenset(), frozenset())
    for name in closure_reads:
        if name in final_env:
            sunk.update(final_env[name])
            non_self_sunk.update(final_env[name])
    return {cid: frozenset(ps) for cid, ps in call_forwarded.items() if ps}, frozenset(sunk), frozenset(non_self_sunk)


def _shift_call(call: CallFact, line_delta: int) -> CallFact:
    return replace(call, line=call.line + line_delta)


class _ModuleScanner(_CallContextScanner):
    def __init__(
        self,
        path: str,
        source_lines: list[str] | None = None,
        prior_facts: FileFacts | None = None,
        pragma_comments: dict[int, tuple[str, ...]] | None = None,
    ) -> None:
        super().__init__()
        self.path = path.replace("\\", "/")
        self.module = module_name(path)
        self.source_lines = source_lines or []
        self.prior_facts = (
            prior_facts
            if (prior_facts is not None and prior_facts.parse_error is None and prior_facts.module == self.module)
            else None
        )
        self.pragma_comments = pragma_comments or {}
        self.functions: dict[str, FunctionFact] = {}
        self.classes: dict[str, ClassFact] = {}
        self.calls: list[CallFact] = []
        self.imports: dict[str, tuple[str, str | None]] = {}
        self.attr_loads: set[str] = set()
        self.external_attr_stores: set[str] = set()
        self.class_stack: list[str] = []
        self.function_stack: list[str] = []

    def visit_Import(self, node: ast.Import) -> None:
        for item in node.names:
            local = item.asname or item.name.split(".")[0]
            self.imports[local] = (item.name, None)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        base = "." * node.level
        if node.module:
            base += node.module
        for item in node.names:
            self.imports[item.asname or item.name] = (base, item.name)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if isinstance(node.ctx, ast.Load):
            self.attr_loads.add(node.attr)
        elif (
            isinstance(node.ctx, ast.Store)
            and not (isinstance(node.value, ast.Name) and node.value.id in {"self", "cls"})
        ):
            self.external_attr_stores.add(node.attr)
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        if gname := _getattr_literal_name(node):
            self.attr_loads.add(gname)
        if ext_store := _setattr_external_literal_name(node):
            self.external_attr_stores.add(ext_store)
        row = _call_fact(
            node,
            self.path,
            ".".join(self.function_stack) or None,
            result_consumer=self._result_consumers.get(id(node)),
        )
        if row:
            self.calls.append(row)
        super().visit_Call(node)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.attr_loads.update(_collect_attr_loads([*node.decorator_list, *node.bases, *node.keywords]))
        qual = ".".join([*self.class_stack, node.name])
        bases = tuple(".".join(dotted(base)) for base in node.bases if dotted(base))
        attr_annotations: dict[str, str] = {}
        descriptor_types: dict[str, str] = {}
        has_slots = False
        for stmt in node.body:
            if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                if stmt.target.id == "__slots__":
                    has_slots = True
                ann = _annotation_head(stmt.annotation)
                if ann:
                    attr_annotations[stmt.target.id] = ann
                if isinstance(stmt.value, ast.Call):
                    call_head = dotted(stmt.value.func)
                    if call_head:
                        descriptor_types[stmt.target.id] = call_head[-1]
            elif isinstance(stmt, ast.Assign):
                call_head = dotted(stmt.value.func) if isinstance(stmt.value, ast.Call) else ()
                for target in stmt.targets:
                    if isinstance(target, ast.Name):
                        if target.id == "__slots__":
                            has_slots = True
                        if call_head:
                            descriptor_types[target.id] = call_head[-1]
        assigned_names = callable_stores(node.body)
        for stmt in node.body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)) and stmt.args.args:
                assigned_names |= callable_stores(stmt.body, attribute_of=stmt.args.args[0].arg)
        class_decorators: list[str] = []
        for dec in node.decorator_list:
            dec_head = dotted(dec.func if isinstance(dec, ast.Call) else dec)
            if dec_head:
                class_decorators.append(dec_head[-1])
        row = ClassFact(
            self.path,
            self.module,
            qual,
            node.name,
            bases,
            node.lineno,
            {},
            attr_annotations,
            assigned_names,
            has_slots=has_slots,
            descriptor_types=descriptor_types,
            decorator_names=tuple(class_decorators),
            docstring=ast.get_docstring(node) or "",
        )
        self.classes[qual] = row
        self.class_stack.append(node.name)
        for child in node.body:
            self.visit(child)
        self.class_stack.pop()

    def _visit_function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        prefix = [*self.class_stack, *self.function_stack]
        qual = ".".join([*prefix, node.name])
        class_qual = ".".join(self.class_stack) if self.class_stack else None
        end_line = getattr(node, "end_lineno", node.lineno)
        start_idx = max(0, (node.decorator_list[0].lineno if node.decorator_list else node.lineno) - 1)
        src_slice = "\n".join(self.source_lines[start_idx:end_line]) if self.source_lines else ""

        prior_fn = self.prior_facts.functions.get(qual) if (self.prior_facts is not None and src_slice) else None
        if (
            prior_fn is not None
            and not prior_fn.has_nested_defs
            and prior_fn.class_qualname == class_qual
            and prior_fn.source_slice == src_slice
        ):
            line_delta = node.lineno - prior_fn.line
            if line_delta == 0:
                shifted_truthy = prior_fn.bare_truthy_checks
                shifted_calls = prior_fn.own_calls
            else:
                shifted_truthy = tuple((nm, ln + line_delta) for nm, ln in prior_fn.bare_truthy_checks)
                shifted_calls = tuple(_shift_call(c, line_delta) for c in prior_fn.own_calls)
            fact = FunctionFact(
                self.path,
                self.module,
                qual,
                node.name,
                class_qual,
                node.lineno,
                end_line,
                prior_fn.parameters,
                prior_fn._body_dump_cache,
                prior_fn.field_reads,
                prior_fn.field_writes,
                prior_fn.local_name_reads,
                shifted_truthy,
                prior_fn.param_annotations,
                prior_fn.self_attr_annotations,
                prior_fn.return_annotation,
                src_slice,
                shifted_calls,
                False,
                prior_fn.is_property,
                prior_fn.return_tuple_arities,
                prior_fn.has_non_none_return,
                prior_fn.has_explicit_none_return,
                prior_fn.return_allows_none,
                prior_fn.raised_exceptions,
                node,
                guarded_raises=prior_fn.guarded_raises,
                local_name_stores=prior_fn.local_name_stores,
                non_self_store_reads=prior_fn.non_self_store_reads,
                attr_loads=prior_fn.attr_loads,
                ignored_params=prior_fn.ignored_params,
                params_with_sink=prior_fn.params_with_sink,
                external_attr_stores=prior_fn.external_attr_stores,
                self_param_attr_stores=prior_fn.self_param_attr_stores,
                non_self_store_sunk_params=prior_fn.non_self_store_sunk_params,
            )
            self.attr_loads.update(prior_fn.attr_loads)
            self.external_attr_stores.update(prior_fn.external_attr_stores)
            self.functions[qual] = fact
            if class_qual and class_qual in self.classes:
                cls = self.classes[class_qual]
                cls.methods[node.name] = fact
                for attr, ann in fact.self_attr_annotations:
                    cls.attr_annotations.setdefault(attr, ann)
                if fact.is_property and fact.return_annotation:
                    cls.attr_annotations.setdefault(node.name, fact.return_annotation)
            self.calls.extend(shifted_calls)
            return

        local = _FunctionScanner()
        for child in node.body:
            local.visit(child)
        for var_name, call_id in local.assigned_call_vars.items():
            if var_name in local.dereferenced_vars and var_name not in local.guarded_vars:
                local.dereferenced_calls.add(call_id)
        params, param_anns = _parameters(node.args)
        active_params = {
            p.name for p in params if p.name not in {"self", "cls"} and p.name in local.local_name_reads
        }
        param_name_set = {p.name for p in params if p.name not in {"self", "cls"} and not p.name.startswith("_")}
        call_forwarded, params_with_sink, non_self_store_sunk = _analyze_defuse(
            node.body,
            local.calls,
            active_params,
            direct_self_store_stmts=frozenset(local.direct_self_param_store_stmts),
        )
        self_param_attr_stores = tuple(
            dict.fromkeys(pair for pair in local.self_param_attr_stores if pair[0] in param_name_set)
        )
        ignored: set[str] = set()
        if self.pragma_comments:
            fn_start = start_idx + 1
            nested_spans = [
                (
                    nested.decorator_list[0].lineno
                    if isinstance(nested, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                    and nested.decorator_list
                    else nested.lineno,
                    getattr(nested, "end_lineno", nested.lineno),
                )
                for nested in local.nested_declarations
            ]
            for line_no, names in self.pragma_comments.items():
                if fn_start <= line_no <= end_line and not any(
                    ns <= line_no <= ne for ns, ne in nested_spans
                ):
                    ignored.update(names)
        ret_ann = _annotation_head(node.returns)
        ret_allows_none = _return_allows_none(node.returns)
        is_prop = "property" in {dotted(d)[-1] for d in node.decorator_list if dotted(d)}
        own_calls_list: list[CallFact] = []
        for call_node in local.calls:
            cid = id(call_node)
            row = _call_fact(
                call_node,
                self.path,
                qual,
                unpack_target_arity=local.call_unpack_arity.get(cid),
                result_dereferenced=(cid in local.dereferenced_calls),
                enclosing_caught_exceptions=local.call_caught_exceptions.get(cid, ()),
                result_consumer=local._result_consumers.get(cid),
                under_broad_except=(cid in local.calls_under_broad_except),
                forwarded_params=call_forwarded.get(cid, frozenset()),
            )
            if row:
                own_calls_list.append(row)
        own_calls = tuple(own_calls_list)
        has_nested = bool(local.nested_declarations)
        tuple_arities = frozenset() if local.has_non_tuple_return else frozenset(local.return_tuple_arities)
        header_nodes: list[ast.AST] = [*node.decorator_list, *node.args.defaults]
        header_nodes.extend(d for d in node.args.kw_defaults if d is not None)
        fn_attr_loads = frozenset(local.attr_loads | (_collect_attr_loads(header_nodes) if header_nodes else set()))
        self.attr_loads.update(fn_attr_loads)
        fn_ext_attr_stores = frozenset(local.external_attr_stores)
        self.external_attr_stores.update(fn_ext_attr_stores)
        fact = FunctionFact(
            self.path,
            self.module,
            qual,
            node.name,
            class_qual,
            node.lineno,
            end_line,
            params,
            None,
            frozenset(local.reads),
            frozenset(local.writes),
            frozenset(local.local_name_reads),
            tuple(local.bare_truthy_checks),
            param_anns,
            tuple(local.self_attr_annotations),
            ret_ann,
            src_slice,
            own_calls,
            has_nested,
            is_prop,
            tuple_arities,
            local.has_non_none_return,
            local.has_explicit_none_return,
            ret_allows_none,
            frozenset(local.raised_exceptions),
            node,
            guarded_raises=tuple(local.guarded_raises),
            local_name_stores=frozenset(local.local_name_stores),
            non_self_store_reads=frozenset(local.non_self_store_reads),
            attr_loads=fn_attr_loads,
            ignored_params=frozenset(ignored),
            params_with_sink=params_with_sink,
            external_attr_stores=fn_ext_attr_stores,
            self_param_attr_stores=self_param_attr_stores,
            non_self_store_sunk_params=non_self_store_sunk,
        )
        self.functions[qual] = fact
        if class_qual and class_qual in self.classes:
            cls = self.classes[class_qual]
            cls.methods[node.name] = fact
            for attr, ann in local.self_attr_annotations:
                cls.attr_annotations.setdefault(attr, ann)
            if is_prop and ret_ann:
                cls.attr_annotations.setdefault(node.name, ret_ann)
        self.function_stack.append(node.name)
        for nested in local.nested_declarations:
            self.visit(nested)
        self.function_stack.pop()

        self.calls.extend(own_calls)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visit_function(node)


def _module_all_exports(tree: ast.Module) -> frozenset[str]:
    """Extract literal string names exported via module-level `__all__` assignments."""
    exports: set[str] = set()
    for stmt in tree.body:
        value: ast.expr | None = None
        if isinstance(stmt, ast.Assign):
            if any(isinstance(t, ast.Name) and t.id == "__all__" for t in stmt.targets):
                value = stmt.value
        elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name) and stmt.target.id == "__all__":
            value = stmt.value
        elif isinstance(stmt, ast.AugAssign) and isinstance(stmt.target, ast.Name) and stmt.target.id == "__all__":
            value = stmt.value
        if isinstance(value, (ast.List, ast.Tuple, ast.Set)):
            for elt in value.elts:
                if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                    exports.add(elt.value)
    return frozenset(exports)


def parse_file(path: str, text: str, *, prior_facts: FileFacts | None = None) -> FileFacts:
    normalized = path.replace("\\", "/")
    try:
        tree = ast.parse(text, filename=normalized)
    except SyntaxError as exc:
        return FileFacts(normalized, module_name(normalized), {}, {}, [], {}, f"{exc.msg} at line {exc.lineno}")
    pragmas = _extract_pragma_comments(text)
    scanner = _ModuleScanner(normalized, text.splitlines(), prior_facts=prior_facts, pragma_comments=pragmas)
    scanner.visit(tree)
    module_name_stores, constant_defaults = callable_stores(tree.body), _module_constants(tree)
    module_all = _module_all_exports(tree)
    return FileFacts(
        normalized,
        scanner.module,
        scanner.functions,
        scanner.classes,
        scanner.calls,
        scanner.imports,
        module_name_stores=module_name_stores,
        constant_defaults=constant_defaults,
        attr_loads=frozenset(scanner.attr_loads),
        external_attr_stores=frozenset(scanner.external_attr_stores),
        module_all=module_all,
    )
