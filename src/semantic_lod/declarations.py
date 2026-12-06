"""A bounded inventory of source-level Cairo and Move function declarations."""
import re
from bisect import bisect_right

TOKEN = re.compile(r"""//[^\n]*|/\*|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[A-Za-z_][A-Za-z_0-9]*|[^\s]""", re.S)
COMMENT_BOUNDARY = re.compile(r"/\*|\*/")
IDENT = re.compile(r"[A-Za-z_][A-Za-z_0-9]*\Z")
MOVE_INVENTORY_VERSION = 2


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
    file_scoped_module = False
    grouping = 0
    for i, (value, position) in enumerate(tokens):
        if value in ("(", "["):
            grouping += 1
        elif value in (")", "]"):
            grouping -= 1
            if grouping < 0:
                return [], "Unbalanced declaration delimiters"
        elif not grouping:
            if value == "module" and not scopes and not file_scoped_module:
                module_header = True
            elif value == ";":
                if module_header and language == "move":
                    file_scoped_module = True
                module_header = False
            elif value == "{":
                scopes.append("module" if module_header else "block")
                module_header = False
            elif value == "}":
                if not scopes:
                    return [], "Unbalanced closing brace"
                scopes.pop()
            elif value == keyword and i + 2 < len(tokens):
                if language == "cairo" or file_scoped_module:
                    if scopes:
                        continue
                elif scopes != ["module"]:
                    continue
                name = tokens[i + 1][0]
                if IDENT.fullmatch(name) and tokens[i + 2][0] in ("(", "<"):
                    declarations.append({"name": name, "line": bisect_right(lines, position) + 1})
    return declarations, "Unbalanced declaration delimiters" if scopes or grouping else None
