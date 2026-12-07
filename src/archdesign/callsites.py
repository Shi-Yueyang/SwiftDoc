"""archdesign stage 2: call-site guard analysis → ``fathers.json``.

For each entrance, the analysis re-parses its file **raw** — the stage-1
preprocessed text has had every directive stripped, and guards only exist in
the source — and walks all ``call_expression`` nodes inside **every**
definition bearing the entrance's name, so variant-duplicate bodies are all
analyzed and their rows follow raw byte order. The enter condition comes from
the enclosing preprocessor chains, outermost nesting first:

- ``#ifdef A`` → ``"A"``, and ``"!A"`` for its ``#else`` (inverted for
  ``#ifndef``);
- ``#if`` / ``#elif`` / ``#else`` → the arm's own condition text; non-first
  arms also record the negation of every earlier arm of the chain — textual
  wrapping (``X`` → ``!X``), never evaluation — so a row's guards are exactly
  the condition that must hold for that call;
- calls of the extraction baseline (``_IGNORED_CALLS``) produce no rows.

One row per textual call occurrence, source order (collapsing repeats is
docgen's job). Each son name is joined against the stage-1 functions cache
into ``(son, file)`` — ``file: null`` marks an external son. Entrance
resolution already hard-failed in ``validate_entrances``: every name here
exists in exactly one file, so the loop has no error branches. The file
rewrites every run: the walk is tree-sitter only, no AI cost, so guard
edits need no invalidation machinery.
"""

import logging
import os

from _version import VERSION
from shared.cache import write_json
from shared.parser.functions import _IGNORED_CALLS, parser
from shared.utils import build_cache_name, decode_file, fail, find_identifier

logger = logging.getLogger(__name__)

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
    the call.

    ``path`` runs call → root, so ``path[i - 1]`` is the chain's child on the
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


def _condition_of_call(call) -> dict:
    """Enter condition for one call node: {} guards or {"always": true}."""
    path = _ancestor_path(call)
    guards: list[str] = []
    for i in range(len(path) - 1, 0, -1):
        if path[i].type in _CHAIN_TYPES:
            guards.extend(_chain_guards(path, i))
    return {"guards": guards} if guards else {"always": True}


def _function_defs(root, name: str) -> list:
    """Every function_definition node in the tree called *name*, byte order."""
    found: list = []
    stack = [root]
    while stack:
        node = stack.pop()
        if node.type == "function_definition":
            declarator = node.child_by_field_name("declarator")
            ident = (find_identifier(declarator)
                     if declarator is not None else None)
            if ident is not None and _text(ident) == name:
                found.append(node)
        for child in node.children:
            stack.append(child)
    found.sort(key=lambda n: n.start_byte)
    return found


def _call_nodes(func_node) -> list:
    """Every call_expression under the function, raw byte order."""
    out: list = []
    stack = [func_node]
    while stack:
        node = stack.pop()
        if node.type == "call_expression":
            out.append(node)
        for child in node.children:
            stack.append(child)
    out.sort(key=lambda n: n.start_byte)
    return out


def _son_name(call) -> str | None:
    """Plain named calls only (the analyzed codebase has no pointer calls):
    the identifier in the callee position, else None."""
    function = call.child_by_field_name("function")
    if function is None or function.type != "identifier":
        return None
    name = _text(function)
    return None if name == "defined" else name


def _resolve_son(name: str, father_file: str,
                 files_by_name: dict[str, set[str]]) -> str | None:
    """The son's file: his own TU's definition wins (static functions), then
    the sole definition in the tree; none → ``None`` (external)."""
    files = files_by_name.get(name)
    if not files:
        return None
    if father_file in files:
        return father_file
    if len(files) == 1:
        return next(iter(files))
    logger.warning('son "%s" has definitions in %d files, none in the '
                   "father's — recording him as external", name, len(files))
    return None


def run_callsites(root_dir: str, entrances: list[str], records: list[dict],
                  cache_dir: str) -> list[dict]:
    """Analyze depth-1 call sites for every entrance and write fathers.json.

    Returns the father records — the exact list persisted, per the data flow
    rule (caches are the cross-run contract; later stages in this run take
    this list, never a reload of the file).
    """
    files_by_name: dict[str, set[str]] = {}
    for record in records:
        files_by_name.setdefault(record["name"], set()).add(record["file"])

    trees: dict[str, object] = {}

    def tree_for(file: str):
        if file not in trees:
            with open(file, "rb") as f:
                code = decode_file(f.read())
            trees[file] = parser.parse(bytes(code, "utf8"))
        return trees[file]

    fathers: list[dict] = []
    total_sites = 0
    for name in entrances:  # all resolve: validate_entrances hard-failed otherwise
        file = sorted(files_by_name[name])[0]
        sites: list[dict] = []
        try:
            root = tree_for(file).root_node
        except OSError as exc:
            fail(f"entrance {name}: cannot read source file {file}: {exc}")
        for func_node in _function_defs(root, name):
            for call in _call_nodes(func_node):
                son = _son_name(call)
                if son is None or son in _IGNORED_CALLS:
                    continue
                sites.append({
                    "son": son,
                    "file": _resolve_son(son, file, files_by_name),
                    "condition": _condition_of_call(call),
                })
        total_sites += len(sites)
        fathers.append({"name": name, "file": file, "call_sites": sites})

    cache_path = os.path.join(
        cache_dir, f"{build_cache_name(root_dir, 'archdesign')}_fathers.json")
    write_json(cache_path, {"version": VERSION, "fathers": fathers})
    logger.info("archdesign: %s fathers, %s call sites -> %s",
                len(fathers), total_sites, cache_path)
    return fathers
