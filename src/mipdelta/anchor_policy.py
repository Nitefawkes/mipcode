"""Evidence for a named Rust entry with reviewed module bindings.

The caller supplies the entry, policy, and (for a cross-module call) the
implementation file from its build. Compound policies never close owner equality.
"""
import re
from pathlib import PurePosixPath

from .anchor_auth import attributes, modules, parameters
from .auth_evidence import (
    AuthorizationEvidence,
    body_statements,
    compact,
    identifiers,
    line_of,
    name,
    named,
    node_text,
    syntax,
)


def spelling(node):
    if "comment" in node.type:
        return ""
    if not node.children:
        return node_text(node)
    return "".join(spelling(child) for child in node.children)


def function(scope, label):
    matches = [fn for fn in named(scope, "function_item") if name(fn) == label]
    if len(matches) != 1:
        raise ValueError("missing or ambiguous function " + label)
    return matches[0]


def fields(root, label):
    matches = [st for scope in modules(root) for st in named(scope, "struct_item") if name(st) == label]
    if len(matches) != 1:
        raise ValueError("missing or ambiguous struct " + label)
    return {name(f): f for f in named(matches[0].child_by_field_name("body"), "field_declaration")}


def check_anchor_policy(sources, *, path, entry, context, role, storage, policy, helper_path=None, account_path=None):
    proof = AuthorizationEvidence(path, entry, role, account=storage)
    def mark(node, filename, detail):
        return {"path": filename, "line": line_of(sources[filename], node), "detail": detail}

    try:
        identifiers(*entry.split("."), context, role, storage)
        root = syntax("anchor", sources[path])
        helper_path = helper_path or path
        helpers = root if helper_path == path else syntax("anchor", sources[helper_path])
        account_path = account_path or path
        declarations = root
        if account_path != path:
            sibling = PurePosixPath(account_path)
            imp = "usesuper::" + sibling.stem + "::" + context + ";"
            if sibling.parent != PurePosixPath(path).parent or imp not in {compact(u) for u in named(root, "use_declaration")}:
                raise ValueError("unbound sibling accounts declaration")
            declarations = syntax("anchor", sources[account_path])
        if root.has_error or helpers.has_error or declarations.has_error:
            raise ValueError("syntax errors in supplied source")
        structs = [s for module in modules(declarations) for s in named(module, "struct_item") if name(s) == context]
        if len(structs) != 1 or not any(re.fullmatch(r"#\[derive\((?:\w+,)*Accounts(?:,\w+)*,?\)\]", compact(a))
                                       for a in attributes(structs[0])):
            raise ValueError("account context requires an Accounts derive")
        account_fields = fields(declarations, context)
        signer = account_fields[role]
        signed = compact(signer.child_by_field_name("type")).startswith("Signer<") or (
            compact(signer.child_by_field_name("type")).startswith("UncheckedAccount<")
            and any(compact(a) == "#[account(signer)]" for a in attributes(signer)))
        if not signed:
            raise ValueError("mandatory signer missing")
        proof.signer_evidence.append(mark(signer, account_path, role))
        candidates = []
        for scope in modules(root):
            if "." in entry:
                receiver, label = entry.split(".")
                candidates.extend(f for impl in named(scope, "impl_item")
                                  if compact(impl.child_by_field_name("type")) == receiver and not impl.child_by_field_name("trait")
                                  for f in named(impl.child_by_field_name("body"), "function_item") if name(f) == label)
            else:
                candidates.extend(f for f in named(scope, "function_item") if name(f) == entry)
        if len(candidates) != 1:
            raise ValueError("entry missing or ambiguous")
        fn = candidates[0]
        if any(compact(a).startswith(("#[cfg(", "#[cfg_attr(")) for item in (structs[0], signer, fn)
               for a in attributes(item)):
            raise ValueError("conditional signer or entry declaration")
        proof.call_path.append(mark(fn, path, entry))
        context_type = r"Context<(?:'\w+,){0,4}" + context + r"(?:<'\w+>)?>"
        params = [p for p in parameters(fn) if re.fullmatch(context_type, compact(p.child_by_field_name("type")))]
        if len(params) != 1:
            raise ValueError("context parameter mismatch")
        ctx = compact(params[0].child_by_field_name("pattern"))
        guards = [a for a in attributes(fn) if compact(a).startswith("#[access_control(")]
        if policy == "token_owner_or_delegate":
            stmt = body_statements(fn)[0]
            call = re.fullmatch(r"(\w+)\(&" + ctx + r"\.accounts\." + storage + ",&" + ctx + r"\.accounts\." + role + r",?\)\?;", spelling(stmt))
            storage_type = compact(account_fields[storage].child_by_field_name("type"))
            imports = [compact(u) for u in named(declarations, "use_declaration")]
            aliases = [m[1] for imp in imports if (m := re.fullmatch(r"useanchor_spl::token_interface::TokenAccountas(\w+);", imp))]
            if any(re.fullmatch(r"useanchor_spl::token_interface::(?:TokenAccount|\{(?:\w+,)*TokenAccount(?:,\w+)*,?\});", imp)
                   for imp in imports):
                aliases.append("TokenAccount")
            legacy_token = "Account<" in storage_type and re.fullmatch(r"(?:Box<)?Account<'\w+,TokenAccount>>?", storage_type)
            interface_token = any(re.fullmatch(r"(?:Box<)?InterfaceAccount<'\w+," + a + ">>?", storage_type) for a in aliases)
            if not call or guards or not (legacy_token or interface_token):
                raise ValueError("token entry arguments or account type unresolved")
            helper = function(helpers, call[1])
            if helper_path != path and not re.search(r"\b" + call[1] + r"\b", " ".join(node_text(u) for u in named(root, "use_declaration"))):
                raise ValueError("helper absent from entry imports")
            proof.call_sites.append(mark(stmt, path, call[1]))
        else:
            if len(guards) != 1:
                raise ValueError("unique mandatory access_control attribute unavailable")
            call = re.fullmatch(r"#\[access_control\((\w+)\((.*)\)\)\]", compact(guards[0]))
            if not call:
                raise ValueError("unsupported access_control call")
            helper = function(helpers, call[1])
            proof.call_sites.append(mark(guards[0], path, call[1]))
        proof.call_path.append(mark(helper, helper_path, name(helper)))
        hp = parameters(helper)
        if len(hp) != 2:
            raise ValueError("unsupported helper signature")
        left, right = [compact(p.child_by_field_name("pattern")) for p in hp]
        statements = body_statements(helper)
        body = "".join(map(spelling, statements))
        if policy == "state_authority":
            if "." not in entry or storage != "self" or call[2] != "self,&" + ctx:
                raise ValueError("unbound state receiver")
            receiver_fields = fields(root, receiver)
            if (compact(receiver_fields[role].child_by_field_name("type")) != "Pubkey"
                    or compact(hp[0].child_by_field_name("type")) != "&" + receiver
                    or compact(hp[1].child_by_field_name("type")) != "&Context<" + context + ">"):
                raise ValueError("receiver or context type mismatch")
            pattern = f"if&{left}.{role}!={right}.accounts.{role}.key" + r"\{returnerr!\([\w:]+\);\}Ok\(\(\)\)"
            if not re.fullmatch(pattern.replace(".", r"\."), body):
                raise ValueError("missing mandatory stored-key equality")
            proof.relation_evidence.append(mark(statements[0], helper_path, "state receiver key equals signer key"))
            proof.classification = "authorized"
        elif policy == "token_owner_or_delegate":
            # Both match arms must reach the *same* key/signature validator.
            pattern = (rf"match{left}\.delegate\{{COption::Some\(ref(\w+)\)if{right}\.key==\1=>\{{"
                       rf"(\w+)\(\1,&{right}\.to_account_info\(\)\)\?;"
                       rf"if{left}\.delegated_amount!=1\{{returnErr\([\w:]+\.into\(\)\);\}}\}}"
                       rf"_=>\2\(&{left}\.owner,&{right}\.to_account_info\(\),?\)\?,\}};Ok\(\(\)\)")
            m = re.fullmatch(pattern, body)
            if not m:
                raise ValueError("owner and delegated branches incomplete")
            leaf = function(helpers, m[2])
            args = parameters(leaf)
            key, acct = [compact(p.child_by_field_name("pattern")) for p in args]
            if [compact(p.child_by_field_name("type")) for p in args] != ["&Pubkey", "&AccountInfo"]:
                raise ValueError("leaf argument types unresolved")
            leaf_body = "".join(map(spelling, body_statements(leaf)))
            if not re.fullmatch(rf"if{key}!={acct}\.key\|\|!{acct}\.is_signer\{{returnErr\([\w:]+\.into\(\)\);\}}Ok\(\(\)\)", leaf_body):
                raise ValueError("leaf lacks a mandatory key and signature check")
            proof.call_sites.append(mark(statements[0], helper_path, "both owner and delegate branches call " + m[2]))
            proof.call_path.append(mark(leaf, helper_path, m[2]))
            proof.relation_evidence.append(mark(body_statements(leaf)[0], helper_path, "bound key and signature required"))
            proof.alternative_evidence.append(mark(statements[0], helper_path, "owner or matching one-token delegate"))
            proof.classification = "alternate_barrier"
        elif policy == "individual_or_store_owner":
            binding = re.fullmatch(r"&" + ctx + r"\.accounts\.(\w+),&" + ctx + r"\.accounts\." + role, call[2])
            if not binding or not any(compact(a) == "#[account(address=" + storage + ".owner)]" for a in attributes(account_fields[binding[1]])):
                raise ValueError("store or individual account unbound")
            pattern = (rf"let(\w+):std::result::Result<AccountLoader<'\w+,(\w+)>,_>=try_from!\(AccountLoader<'\w+,\2>,{left}\);"
                       rf"let(\w+)=match\1\{{Ok\((\w+)\)=>\4\.load\(\)\?\.owner,Err\(\w+\)=>\*{left}\.key,\}};"
                       rf"require!\({right}\.key==&\3,[\w:]+\);Ok\(\(\)\)")
            if not re.fullmatch(pattern, body):
                raise ValueError("unrecognized effective-owner branches or comparison")
            proof.relation_evidence.append(mark(statements[2], helper_path, "authority signs for effective owner"))
            proof.alternative_evidence.append(mark(statements[1], helper_path, "decoded store owner or individual account key"))
            proof.classification = "alternate_barrier"
        else:
            raise ValueError("unknown policy")
    except (KeyError, IndexError, ValueError) as exc:
        return proof.unresolved(str(exc))
    return proof
