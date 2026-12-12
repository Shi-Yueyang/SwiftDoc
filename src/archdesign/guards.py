"""archdesign raw-source tree helpers, shared by stages 1 and 2.

Guards live only in the raw source — the stage-1 cache text is
preprocessed — so both stages walk raw trees with the same primitives:

- ``load_raw_tree`` / ``_function_defs`` — every definition of a name in a
  file, byte order (``#ifdef``-variant bodies included);
- ``definition_guards`` — the preprocessor chain enclosing a definition,
  the same outermost-first, negate-earlier-arms rule as call-site guards;
- ``body_key`` — the record-matching key: the definition's own text through
  ``keep_all`` preprocessing, then the parser's body normalization verbatim.
  ``keep_all`` is a line-local state machine and no ``#if`` chain crosses a
  body boundary, so preprocessing one definition equals what the
  whole-file pass left in its place — the parser's ``normalized_body``
  reproduced exactly (test-enforced in ``tests/test_archdesign.py``). This
  is why pairing does not rely on any tree surgery: statement-position
  directives absorb into ``ERROR`` nodes in unpredictable shapes, but the
  line pass deletes precisely the lines the parser's text also lost.
"""

from shared.parser.functions import (
    clean_function_body,
    normalize_c_code,
    parser,
    preprocess_c_code,
)
from shared.utils import decode_file, find_identifier

_CHAIN_TYPES = ("preproc_if", "preproc_ifdef")


def _text(node) -> str:
    return node.text.decode(errors="replace").strip()


def _negate(cond: str) -> str:
    """Wrap a condition in negation as text only."""
    cond = cond.strip()
    if cond.startswith("!"):
        rest = cond[1:].strip()
        if rest.startswith("(") and rest.endswith(")"):
            rest = rest[1:-1].strip()
        return rest
    if cond.isidentifier():
        return f"!{cond}"
    return f"!({cond})"


def _chain_base_text(chain) -> str:
    """Condition text of a chain's first arm (#if expression, #ifdef/#ifndef name)."""
    if chain.type == "preproc_ifdef":
        keyword = _text(chain.children[0])
        name_node = chain.child_by_field_name("name")
        name = _text(name_node) if name_node is not None else "?"
        return name if keyword == "#ifdef" else _negate(name)
    condition = chain.child_by_field_name("condition")
    return _text(condition) if condition is not None else "?"


def _chain_guards(path: list, i: int) -> list[str]:
    """Guards contributed by the chain at ``path[i]`` for the branch holding
    the node.

    ``path`` runs node → root, so ``path[i - 1]`` is the chain's child on the
    ancestor path. Earlier arms of the chain are negated once the path passes
    them (mutual exclusion is the preprocessor's own structure).
    """
    chain = path[i]
    child = path[i - 1]
    base = _chain_base_text(chain)

    if child.type == "preproc_elif":
        guards = [_negate(base)]
        j = i - 1
        while True:
            arm = path[j]
            condition = arm.child_by_field_name("condition")
            own = _text(condition) if condition is not None else "?"
            nxt = path[j - 1]
            if nxt.type == "preproc_elif":
                guards.append(_negate(own))
                j -= 1
                continue
            if nxt.type == "preproc_else":
                guards.append(_negate(own))
            else:
                guards.append(own)
            return guards

    if child.type == "preproc_else":
        return [_negate(base)]
    return [base]


def _ancestor_path(node) -> list:
    path = [node]
    while path[-1].parent is not None:
        path.append(path[-1].parent)
    return path


def _function_defs(root, name: str | None) -> list:
    """Every function_definition node in the tree called *name*, byte
    order; ``None`` matches any definition."""
    found: list = []
    stack = [root]
    while stack:
        node = stack.pop()
        if node.type == "function_definition":
            declarator = node.child_by_field_name("declarator")
            ident = (find_identifier(declarator)
                     if declarator is not None else None)
            if ident is not None and (name is None or _text(ident) == name):
                found.append(node)
        for child in node.children:
            stack.append(child)
    found.sort(key=lambda n: n.start_byte)
    return found


def load_raw_tree(file: str):
    """Parse *file* raw (no preprocessing) with the shared C parser."""
    with open(file, "rb") as f:
        code = decode_file(f.read())
    return parser.parse(bytes(code, "utf-8"))


def definition_guards(func_node) -> list[str]:
    """Guards of the preprocessor chains enclosing a definition, outermost
    first — the exact call-site chain rule applied to a definition node."""
    path = _ancestor_path(func_node)
    guards: list[str] = []
    for i in range(len(path) - 1, 0, -1):
        if path[i].type in _CHAIN_TYPES:
            guards.extend(_chain_guards(path, i))
    return guards


def definition_declaration(func_node) -> str:
    """The definition's declaration text — everything from the node's first
    byte up to the body's opening ``{``, verbatim with outer whitespace
    stripped and line endings normalized to ``\\n``: storage class, return
    type, pointer stars, and the parameter list as written. An inline
    comment between signature and brace stays — it is part of the source
    text. The document shows this real declaration instead of
    reconstructing one from ``return_type`` + ``inputs``."""
    body = func_node.child_by_field_name("body")
    end = body.start_byte if body is not None else func_node.end_byte
    text = func_node.text[:end - func_node.start_byte].decode(
        errors="replace")
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()


def body_key(func_node) -> str:
    """The ``normalized_body`` equivalent of a raw definition.

    The definition's own text is run through the same ``keep_all``
    preprocessing the parser applied to the whole file — the state machine
    is line-local and no ``#if`` chain crosses a definition boundary, so the
    fragment preprocesses exactly as it did in context. The fragment's first
    body (a definition that swallowed the next one still starts inside it)
    is then normalized by the parser's verbatim steps.
    """
    pre = preprocess_c_code(
        func_node.text.decode(errors="replace"), mode="keep_all")
    root = parser.parse(bytes(pre, "utf-8")).root_node
    defs: list = []
    stack = [root]
    while stack:
        node = stack.pop()
        if node.type == "function_definition":
            defs.append(node)
        stack.extend(node.children)
    body = None
    for node in sorted(defs, key=lambda n: n.start_byte):
        body = node.child_by_field_name("body")
        if body is not None:
            break
    if body is None:
        return ""
    code = body.text.decode(errors="replace")
    if code.startswith("{") and code.endswith("}"):
        code = code[1:-1].strip()
    else:
        code = code.strip()
    return normalize_c_code(clean_function_body(code))
