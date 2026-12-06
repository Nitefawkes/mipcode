"""Compare pinned IDL slots with the arguments a builder passes to getAccountMeta.

status summarizes input_role_status. name_order_status independently describes the
literal list. These source facts cover neither helper behavior nor deployed code.
The reader accepts a bounded, straight-line subset of generated TypeScript.
"""
from dataclasses import dataclass, field, replace
import re
from typing import Mapping, Sequence


@dataclass(frozen=True)
class ConsumerSource:
    """A consumer artifact plus the producer revision it was explicitly paired with."""
    producer_rev: str | None
    consumer_rev: str | None
    source: str


@dataclass(frozen=True)
class SlotVerificationRequest:
    """Source evidence for a separate verifier to replay at the stated revisions."""
    instruction: str
    producer_rev: str
    consumer_rev: str
    comparison: str
    expected: tuple[str, ...]
    observed: tuple[str, ...]
    execution_status: str = field(default="not_run", init=False)
    invariant_status: str = field(default="not_run", init=False)
    impact_status: str = field(default="unverified", init=False)

    def __post_init__(self):
        if not _pinned(self.producer_rev) or not _pinned(self.consumer_rev):
            raise ValueError("slot verification requires immutable producer and consumer revisions")


@dataclass(frozen=True)
class ConsumerCheck:
    instruction: str
    producer_rev: str | None
    consumer_rev: str | None
    expected: tuple[str, ...]
    observed: tuple[str, ...] = ()
    observed_inputs: tuple[str, ...] = ()
    name_order_status: str = "unknown"
    input_role_status: str = "unknown"
    reason: str = ""
    candidate_pairs: tuple[tuple[str | None, str | None], ...] = ()
    status: str = field(init=False)
    evidence_scope: str = field(default="source_account_slots", init=False)
    impact_status: str = field(default="unverified", init=False)

    def __post_init__(self):
        if "drift" in (self.name_order_status, self.input_role_status):
            if len(self.candidate_pairs) != 1 or not all(_pinned(rev) for rev in (self.producer_rev, self.consumer_rev)):
                raise ValueError("slot drift requires a unique pinned producer/consumer pair")
            producer, consumer = self.candidate_pairs[0]
            if (not _pinned(producer) or not _pinned(consumer) or
                    (producer.lower(), consumer.lower()) != (self.producer_rev.lower(), self.consumer_rev.lower())):
                raise ValueError("slot drift provenance differs from its bound candidate")
        object.__setattr__(self, "status", self.input_role_status)

    def verification_request(self) -> SlotVerificationRequest | None:
        if self.input_role_status == "drift":
            comparison, observed = "input_role", self.observed_inputs
        elif self.input_role_status == "unknown" and self.name_order_status == "drift":
            comparison, observed = "name_order", self.observed
        else:
            return None
        return SlotVerificationRequest(self.instruction, self.producer_rev, self.consumer_rev,
                                       comparison, self.expected, observed)


class Unsupported(ValueError):
    """The source uses syntax outside the supported builder grammar."""


IDENT = r"[A-Za-z_$][A-Za-z0-9_$]*"
TOKEN = re.compile(
    r"""(?P<skip>\s+|//[^\r\n]*|/\*[\s\S]*?\*/)|"""
    r"""(?P<string>'(?:\\.|[^'\\\r\n])*'|"(?:\\.|[^"\\\r\n])*")|"""
    + IDENT + r"|\?\?|\?\.|\.\.\.|[^\s]"
)
CLOSE = {"(": ")", "[": "]", "{": "}"}


def _tokens(source):
    """Keep strings atomic, discard comments, and validate grouping before reading slots."""
    tokens = []
    stack = []
    for match in TOKEN.finditer(source):
        token = match[0]
        if match.lastgroup == "skip":
            if tokens and tokens[-1] == "return" and ("\n" in token or "\r" in token):
                tokens[-1] = "return-with-newline"
            continue
        if token in ("/", "`", "'", '"'):
            raise Unsupported("unsupported literal or unterminated comment")
        if token in CLOSE:
            stack.append(CLOSE[token])
        elif token in CLOSE.values() and (not stack or stack.pop() != token):
            raise Unsupported("unbalanced source delimiters")
        tokens.append(token)
    if stack:
        raise Unsupported("unbalanced source delimiters")
    return tokens


def _end(tokens, start):
    """Index after a balanced group. Input has already passed delimiter validation."""
    depth = 0
    for i in range(start, len(tokens)):
        if tokens[i] in CLOSE:
            depth += 1
        elif tokens[i] in CLOSE.values():
            depth -= 1
            if depth == 0:
                return i + 1
    raise Unsupported("incomplete group")


def _split(tokens, separator):
    parts = []
    start = i = 0
    while i < len(tokens):
        if tokens[i] in CLOSE:
            i = _end(tokens, i)
        else:
            if tokens[i] == separator:
                parts.append(tokens[start:i])
                start = i + 1
            i += 1
    if start < len(tokens):
        parts.append(tokens[start:])
    return parts


def _fields(tokens):
    if not tokens or tokens[0] != "{" or _end(tokens, 0) != len(tokens):
        raise Unsupported("expected literal object")
    fields = {}
    for part in _split(tokens[1:-1], ","):
        if (not part or not re.fullmatch(IDENT, part[0])
                or (len(part) > 1 and (len(part) < 3 or part[1] != ":"))):
            raise Unsupported("unsupported object member")
        if part[0] in fields:
            raise Unsupported("duplicate object key")
        fields[part[0]] = part if len(part) == 1 else part[2:]
    return fields


def _slots(tokens):
    declarations = [i for i, token in enumerate(tokens)
                    if token in {"const", "let", "var"} and tokens[i+1:i+2] == ["instruction"]]
    if len(declarations) != 1:
        raise Unsupported("missing or ambiguous instruction builder")
    start, = declarations
    if tokens[start:start+4] != ["const", "instruction", "=", "{"]:
        raise Unsupported("unsupported instruction initializer")
    end = _end(tokens, start + 3)
    fields = _fields(tokens[start+3:end])
    slots = fields.get("accounts", [])
    if not slots or slots[0] != "[" or _end(slots, 0) != len(slots):
        raise Unsupported("missing or dynamic account list")
    names = []
    for part in _split(slots[1:-1], ","):
        if (len(part) != 6 or part[:4] != ["getAccountMeta", "(", "accounts", "."]
                or not re.fullmatch(IDENT, part[4]) or part[5] != ")"):
            raise Unsupported("dynamic or sparse account list")
        names.append(part[4])
    return start, end, fields, tuple(names)


def _input_map(tokens, wrapped):
    roles = {}
    for name, value in _fields(tokens).items():
        if wrapped:
            wrapper = _fields(value)
            if set(wrapper) != {"value", "isWritable"} or wrapper["isWritable"] not in (["true"], ["false"]):
                raise Unsupported("unsupported SDK account wrapper")
            value = wrapper["value"]
        expected_root = "input" if wrapped else "inputs"
        if (value[:2] != [expected_root, "."] or len(value) < 3 or not re.fullmatch(IDENT, value[2])
                or value[3:] != (["??", "null"] if wrapped else [])):
            raise Unsupported("dynamic input binding")
        roles[name] = value[2]
    return roles


def _roles(tokens, start, end, fields, names, instruction):
    # Only inspect the single function body that directly owns the literal.
    enclosing = []
    for i, token in enumerate(tokens[:start]):
        if token in CLOSE:
            enclosing.append(i)
        elif token in CLOSE.values():
            enclosing.pop()
    if not enclosing or tokens[enclosing[-1]] != "{":
        raise Unsupported("missing enclosing builder function")
    body = enclosing[-1]
    function = next((i for i in range(body - 1, -1, -1) if tokens[i] == "function"), None)
    if function is None:
        raise Unsupported("missing enclosing builder function")
    header = " ".join(tokens[function:body])
    tail = " ".join(tokens[end:_end(tokens, body)-1])
    declarations = {}
    for part in _split(tokens[body+1:start], ";"):
        if len(part) < 4 or part[0] != "const" or part[2] != "=" or part[1] in declarations:
            raise Unsupported("nonconstant or non-straight-line builder body")
        declarations[part[1]] = part[3:]
    order = tuple(declarations)
    if order == ("accounts",):
        if not re.fullmatch(r"function " + IDENT + r" \( inputs(?: , getAccountMeta)? \)", header):
            raise Unsupported("unsupported builder function parameters")
        if tuple(fields) != ("accounts",) or tail not in ("; return instruction ;", "; return instruction"):
            raise Unsupported("unsupported instruction initializer or return path")
        roles = _input_map(declarations["accounts"], wrapped=False)
    elif order == ("programAddress", "originalAccounts", "accounts", "getAccountMeta"):
        sdk_name = re.escape(instruction)
        # Restrict generic declarations and casts to plain type tokens.
        generic = r"< [A-Za-z0-9_$ ,=]+ >"
        signature = (rf"function get{sdk_name}Instruction {generic} \( input : {sdk_name}Input {generic} , "
                     rf"config \? : \{{ programAddress \? : TProgramAddress \}} \) : {sdk_name}Instruction {generic}")
        if not re.fullmatch(signature, header):
            raise Unsupported("SDK function signature differs from paired instruction")
        if (tuple(fields) != ("accounts", "programAddress", "data")
                or fields["programAddress"] != ["programAddress"]
                or fields["data"] != [f"get{instruction}InstructionDataEncoder", "(", ")", ".", "encode", "(", "{", "}", ")"]
                or not re.fullmatch(rf"as {sdk_name}Instruction {generic} ; return instruction ;", tail)):
            raise Unsupported("unsupported SDK instruction initializer or return path")
        if (not re.fullmatch(r"config \?\. programAddress \?\? [A-Z_][A-Z_0-9]*", " ".join(declarations["programAddress"]))
                or declarations["accounts"] != "originalAccounts as Record < keyof typeof originalAccounts , ResolvedAccount >".split()
                or " ".join(declarations["getAccountMeta"]) not in (
                    "getAccountMetaFactory ( programAddress , 'programId' )",
                    'getAccountMetaFactory ( programAddress , "programId" )')):
            raise Unsupported("unsupported SDK initialization")
        roles = _input_map(declarations["originalAccounts"], wrapped=True)
    else:
        raise Unsupported("unsupported input binding, defaults or control flow")
    if any(name not in roles for name in names):
        raise Unsupported("slot references an unbound account")
    return tuple(roles[name] for name in names)



def _pinned(rev):
    return isinstance(rev, str) and re.fullmatch(r"(?:[a-fA-F0-9]{40}|[a-fA-F0-9]{64})", rev) is not None


def _check(instruction, producer_rev, candidates):
    accounts = instruction.get("accounts")
    valid = isinstance(accounts, list) and all(
        isinstance(a, Mapping) and isinstance(a.get("name"), str) and a["name"] and "accounts" not in a
        for a in accounts)
    expected = tuple(a["name"] for a in accounts) if valid else ()
    pairs = tuple((c.producer_rev, c.consumer_rev) for c in candidates)
    check = ConsumerCheck(instruction["name"], producer_rev, pairs[0][1] if len(pairs) == 1 else None,
                          expected, candidate_pairs=pairs)
    if not _pinned(producer_rev):
        return replace(check, reason="missing or unpinned producer revision")
    if len(candidates) != 1:
        return replace(check, reason="ambiguous consumer pairing" if candidates else "missing consumer pairing")
    bound, = candidates
    if not _pinned(bound.consumer_rev) or not _pinned(bound.producer_rev):
        return replace(check, reason="missing or unpinned consumer pairing revision")
    if bound.producer_rev.lower() != producer_rev.lower():
        return replace(check, reason="consumer pairing references a different producer revision")
    if not valid or len(set(expected)) != len(expected):
        return replace(check, reason="missing, nested or ambiguous IDL account list")
    try:
        tokens = _tokens(bound.source)
        start, end, fields, names = _slots(tokens)
        check = replace(check, observed=names, name_order_status="matches" if names == expected else "drift")
        if any(a.get(flag) is not False for a in accounts for flag in ("optional", "isOptional") if flag in a):
            raise Unsupported("optional account presence or sentinel behavior unverified")
        inputs = _roles(tokens, start, end, fields, names, instruction["name"])
    except Unsupported as exc:
        return replace(check, reason=str(exc))
    return replace(check, observed_inputs=inputs, input_role_status="matches" if inputs == expected else "drift",
                   reason="compared input properties in literal account-slot order")


def compare_idl_consumers(
    idl: Mapping, sources: Mapping[str, ConsumerSource | Sequence[ConsumerSource] | str], *,
    producer_rev: str | None = None,
) -> list[ConsumerCheck]:
    """Exact Git IDs or content digests identify caller-supplied artifacts.

    Multiple candidates are ambiguous. Legacy source strings lack revision evidence.
    Artifact retrieval and authentication belong to the caller.
    """
    checks = []
    for instruction in idl.get("instructions", []):
        value = sources.get(instruction["name"], ())
        if isinstance(value, str):
            value = ConsumerSource(None, None, value)
        candidates = (value,) if isinstance(value, ConsumerSource) else value
        checks.append(_check(instruction, producer_rev, candidates))
    return checks
