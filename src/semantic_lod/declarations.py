"""A bounded inventory of source-level Cairo and Aptos Move declarations."""
import re
from bisect import bisect_right

TOKEN = re.compile(r"""//[^\n]*|/\*|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[A-Za-z_][A-Za-z_0-9]*|[^\s]""", re.S)
COMMENT_BOUNDARY = re.compile(r"/\*|\*/")
IDENT = re.compile(r"[A-Za-z_][A-Za-z_0-9]*\Z")


def _tokens(source, language):
    pos = 0
    while match := TOKEN.search(source, pos):
        value = match[0]
        pos = match.end()
        if value == "/*":
            if language == "cairo":
                raise ValueError("Block comments are unsupported in this Cairo declaration reader")
            depth = 1
            for boundary in COMMENT_BOUNDARY.finditer(source, pos):
                depth += 1 if boundary[0] == "/*" else -1
                if not depth:
                    pos = boundary.end()
                    break
            else:
                raise ValueError("Unterminated block comment")
        elif not value.startswith(("//", '"', "'")):
            yield value, match.start()


def braced_declarations(source, language):
    try:
        tokens = list(_tokens(source, language))
    except ValueError as exc:
        return [], str(exc)
    keyword = "fn" if language == "cairo" else "fun"
    lines = [i for i, c in enumerate(source) if c == "\n"]
    scopes, declarations = [], []
    module_header = False
    grouping = 0
    for i, (value, position) in enumerate(tokens):
        if value in ("(", "["):
            grouping += 1
        elif value in (")", "]"):
            grouping -= 1
            if grouping < 0:
                return [], "Unbalanced declaration delimiters"
        elif not grouping:
            if value == "module" and not scopes:
                module_header = True
            elif value == ";":
                module_header = False
            elif value == "{":
                scopes.append("module" if module_header else "block")
                module_header = False
            elif value == "}":
                if not scopes:
                    return [], "Unbalanced closing brace"
                scopes.pop()
            elif (value == keyword and (not scopes if language == "cairo" else scopes == ["module"])
                  and i + 2 < len(tokens)):
                name = tokens[i + 1][0]
                if IDENT.fullmatch(name) and tokens[i + 2][0] in ("(", "<"):
                    declarations.append({"name": name, "line": bisect_right(lines, position) + 1})
    return declarations, "Unbalanced declaration delimiters" if scopes or grouping else None
