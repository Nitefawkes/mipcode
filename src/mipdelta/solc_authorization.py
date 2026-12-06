"""Read a trusted solc standard-JSON build for a specified concrete contract."""
from hashlib import sha256

from .auth_evidence import AuthorizationEvidence


def check_compiled_authorization(build, sources, *, path, contract, symbol, role):
    """sources contains the exact UTF-8 input text submitted in this build."""
    proof = AuthorizationEvidence(path, f"{contract}.{symbol}", role)
    try:
        return _from_compiler(build, sources, path, contract, symbol, role, proof)
    except (AttributeError, KeyError, IndexError, TypeError, ValueError):
        return proof.unresolved("malformed or incomplete compiler context")


def _from_compiler(build, sources, path, contract, symbol, role, proof):
    if any(e.get("severity") == "error" for e in build.get("errors", [])):
        return proof.unresolved("compiler reported errors")
    units = build.get("sources", {})
    digests = build.get("input_sha256_by_path", {})
    if not units or any(p not in sources or sha256(sources[p].encode()).hexdigest() != digests.get(p) for p in units):
        return proof.unresolved("missing or mismatched compiler input digest")
    contracts = {}
    ids = {}
    paths = {}
    for filename, unit in units.items():
        if filename not in sources or "ast" not in unit:
            return proof.unresolved("incomplete compiler source context")
        paths[unit["id"]] = filename
        for c in unit["ast"]["nodes"]:
            if c["nodeType"] == "ContractDefinition":
                contracts[c["id"]] = c
                ids.update((n["id"], n) for n in c["nodes"])

    def site(n, label):
        start, _, index = map(int, n["src"].split(":"))
        filename = paths[index]
        line = sources[filename].encode()[:start].count(b"\n") + 1
        return {"path": filename, "line": line, "detail": label}

    leaves = [c for c in contracts.values() if c["name"] == contract and site(c, "")["path"] == path]
    if len(leaves) != 1 or leaves[0].get("abstract") or leaves[0]["contractKind"] != "contract":
        return proof.unresolved("unique concrete receiver unavailable")
    bases = leaves[0]["linearizedBaseContracts"]
    if any(b not in contracts for b in bases):
        return proof.unresolved("incomplete inheritance linearization")
    declarations = [n for b in bases for n in contracts[b]["nodes"]]
    by_id = {n["id"]: n for n in declarations}

    def effective(ref):
        # baseFunctions/baseModifiers are compiler links. Same-name private or
        # overloaded declarations never participate solely by name.
        overrides = {ref}
        for b in reversed(bases):
            for n in contracts[b]["nodes"]:
                parents = n.get("baseFunctions", []) + n.get("baseModifiers", [])
                if overrides.intersection(parents):
                    overrides.add(n["id"])
        return next((n for n in declarations if n["id"] in overrides), None)

    functions = [n for n in declarations if n["nodeType"] == "FunctionDefinition"
                 and n["name"] == symbol and n.get("visibility") in ("public", "external")]
    selectors = {n.get("functionSelector") for n in functions}
    states = [n for n in declarations if n.get("stateVariable") and n["name"] == role
              and n["typeDescriptions"]["typeString"] in ("address", "address payable")]
    if len(selectors) != 1 or len(states) != 1:
        return proof.unresolved("entry overloaded or named address storage unavailable")

    def statements(n):
        return (n.get("body") or {}).get("statements", [])

    def call_target(expression):
        if expression.get("nodeType") != "FunctionCall" or expression.get("arguments"):
            return None
        ident = expression.get("expression", {})
        if ident.get("nodeType") == "Identifier":
            return effective(ident.get("referencedDeclaration"))
        return None

    def operand(n, seen):
        if n.get("nodeType") == "Identifier" and n.get("referencedDeclaration") == states[0]["id"]:
            return "role"
        if (n.get("nodeType") == "MemberAccess" and n["memberName"] == "sender" and
                n["expression"].get("typeDescriptions", {}).get("typeIdentifier") == "t_magic_message"):
            return "caller"
        getter = call_target(n)
        if getter and getter["id"] not in seen and len(seen) < 4 and not getter.get("modifiers"):
            body = statements(getter)
            if len(body) == 1 and body[0]["nodeType"] == "Return":
                result = operand(body[0].get("expression") or {}, seen | {getter["id"]})
                if result:
                    proof.call_sites.append(site(getter, "accessor " + getter["name"]))
                return result
        return None

    fn = functions[0]
    for depth in range(4):
        proof.call_path.append(site(fn, fn["name"]))
        mods = fn.get("modifiers", [])
        if mods:
            if len(mods) != 1 or mods[0].get("arguments"):
                return proof.unresolved("complex modifier order or arguments")
            mod = effective(mods[0]["modifierName"].get("referencedDeclaration"))
            if not mod or mod["nodeType"] != "ModifierDefinition":
                return proof.unresolved("missing effective modifier")
            proof.call_sites.append(site(mods[0], "modifier " + mod["name"]))
            fn = mod
            continue
        body = statements(fn)
        if not body:
            return proof.unresolved("no executable guard body")
        first = body[0]
        if fn["nodeType"] == "ModifierDefinition" and (
            len(body) != 2 or body[1]["nodeType"] != "PlaceholderStatement"
        ):
            return proof.unresolved("unsupported modifier continuation")
        expr = first.get("expression", {})
        target = call_target(expr)
        if target and target["nodeType"] == "FunctionDefinition":
            proof.call_sites.append(site(first, "call " + target["name"]))
            fn = target
            continue
        predicate = None
        if first["nodeType"] == "IfStatement" and not first.get("falseBody"):
            reject = first["trueBody"]
            if reject["nodeType"] == "Block" and len(reject["statements"]) == 1:
                reject = reject["statements"][0]
            if reject["nodeType"] == "RevertStatement" and first["condition"].get("operator") == "!=":
                predicate = first["condition"]
        elif expr.get("nodeType") == "FunctionCall":
            callee = expr["expression"]
            if (callee.get("name") == "require" and callee.get("referencedDeclaration") not in ids
                    and callee["typeDescriptions"]["typeIdentifier"].startswith("t_function_require")
                    and expr["arguments"][0].get("operator") == "=="):
                predicate = expr["arguments"][0]
        if predicate and {operand(predicate[k], set()) for k in ("leftExpression", "rightExpression")} == {"role", "caller"}:
            proof.signer_evidence.append(site(first, "effective caller resolves to msg.sender"))
            proof.relation_evidence.append(site(first, f"caller equality with {role}"))
            proof.classification = "authorized"
            return proof
        return proof.unresolved("effective implementation lacks a recognized mandatory equality")
    return proof.unresolved("dispatch depth exceeded")
