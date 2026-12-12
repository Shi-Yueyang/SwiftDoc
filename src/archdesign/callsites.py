"""archdesign stage 2 + 2.x: call-site analysis → ``fathers.json``.

For each entrance, the analysis re-parses its file **raw** — the stage-1
preprocessed text has had every directive stripped, and guards only exist in
the source — and walks all ``call_expression`` nodes inside **every**
definition bearing the entrance's name, so variant-duplicate bodies are all
analyzed and their rows follow raw byte order. Each row's ``condition``
holds two outermost-first lists, both keys on every row:

- ``guards`` — the enclosing preprocessor chains: ``#ifdef A`` → ``"A"``
  (``"!A"`` on the ``#else``, inverted for ``#ifndef``); ``#if`` / ``#elif``
  / ``#else`` → the arm's own condition text, non-first arms also recording
  the negation of every earlier arm of the chain — textual wrapping
  (``X`` → ``!X``), never evaluation;
- ``arms`` — the enclosing runtime constructs, one ``{kind, text}`` entry
  each: ``if`` → its test text in then-arm rows, ``!(text)`` in else-arm
  rows, nothing for a call in the test itself; ``while`` / ``for`` / ``do``
  → the statement's header verbatim, on every call in the statement (body,
  test, or ``for`` clause alike; a ``do``'s header is its trailing
  ``while (...)``); ``case`` → the switch's selector plus the labels
  attached to the reached body (a label-only ``case`` directly above stacks
  in), ``default`` → every case label in the switch body, a lexical sweep,
  stored positive (the ``kind`` tag tells docgen to read them as the
  labels to avoid). Negation applies only to bare expressions; loop
  headers and selectors are never negated.

Calls of the extraction baseline (``_IGNORED_CALLS``) produce no rows.

Each father record also carries ``callers`` — the unique in-tree function
names that call him, from a reverse pass over the raw trees (shared with the
forward walk). The document cites callers by name only, so this one field is
stored as a deduped name list, no conditions; see ``_find_callers``.

One row per textual call occurrence, source order (collapsing repeats is
docgen's job). Each son name is joined against the stage-1 functions cache
into ``(son, file)``: the father's own TU wins (statics), then a unique
tree definition; a name defined in several TUs — the per-platform
implementation pattern — yields **one row per file**, sorted, all sharing
the occurrence's condition, so no build's implementation is dropped and
every variant joins a description in stage 3. ``file: null`` marks a son
defined only outside the tree. Entrance
resolution already hard-failed in ``validate_entrances``: every name here
exists in exactly one file, so the loop has no error branches. The file
rewrites every run that misses the freshness gate (its header's
``code_stamp`` + ``entrances`` are the gate's stage-2 test; when both
match, the cached fathers go straight to stage 3) — the walk is
tree-sitter only, no AI cost, so guard and arm edits need no
invalidation machinery either way.
"""

import logging

from _version import VERSION
from archdesign.extract import _cache_path
from archdesign.guards import (
    _CHAIN_TYPES,
    _ancestor_path,
    _chain_guards,
    _function_defs,
    _negate,
    _text,
    load_raw_tree,
)
from shared.cache import write_json
from shared.parser.functions import _IGNORED_CALLS
from shared.utils import fail, find_identifier, iter_progress

logger = logging.getLogger(__name__)

_LOOP_TYPES = ("while_statement", "for_statement", "do_statement")


# ── stage 2.x: runtime arms ─────────────────────────────────────────


def _contains(ancestor, node) -> bool:
    """True if *node* sits within *ancestor*'s byte range."""
    return (ancestor.start_byte <= node.start_byte
            and node.end_byte <= ancestor.end_byte)


def _slice_text(node, start: int, end: int) -> str:
    """Verbatim source of *node*'s byte range [start, end), stripped."""
    off = node.start_byte
    return node.text[start - off:end - off].decode(errors="replace").strip()


def _expr_text(node) -> str:
    """Expression text, unwrapping the construct's parentheses."""
    n = node
    while n is not None and n.type == "parenthesized_expression":
        named = [c for c in n.children if c.is_named]
        n = named[0] if named else None
    return _text(n) if n is not None else ""


def _if_entry(node, child) -> dict | None:
    """The ``if_statement``'s arms entry for a path passing *child*."""
    condition = node.child_by_field_name("condition")
    if condition is None:
        return None
    text = _expr_text(condition)
    consequence = node.child_by_field_name("consequence")
    if consequence is not None and _contains(consequence, child):
        return {"kind": "if", "text": text}
    alternative = node.child_by_field_name("alternative")
    if alternative is not None and _contains(alternative, child):
        return {"kind": "if", "text": _negate(text)}
    return None  # a call in the test never gates itself


def _loop_header(node) -> str:
    """The loop's header verbatim: ``while (…)``, ``for (…)``, or a
    ``do``'s trailing ``while (…)``."""
    if node.type == "do_statement":
        condition = node.child_by_field_name("condition")
        end = condition.end_byte if condition is not None else node.end_byte
        start = end
        for child in node.children:
            if child.type == "while" and child.start_byte < end:
                start = child.start_byte
                break
        return _slice_text(node, start, end)
    body = node.child_by_field_name("body")
    if body is None:
        return _text(node)
    return _slice_text(node, node.start_byte, body.start_byte)


def _enclosing_switch(node):
    n = node.parent
    while n is not None and n.type != "switch_statement":
        n = n.parent
    return n


def _case_label(node) -> tuple[str | None, list[str], bool]:
    """``(kind, labels, has_code)`` for a case_statement: kind is
    ``case``/``default``/None (a goto label), labels are the verbatim case
    expressions, has_code is any statement after the colon."""
    kind: str | None = None
    labels: list[str] = []
    seen_colon = False
    code = False
    for child in node.children:
        if not seen_colon:
            if child.type in ("case", "default"):
                kind = child.type
            elif child.type == ":":
                seen_colon = True
            elif child.is_named and child.type != "comment" \
                    and kind == "case":
                labels.append(_text(child))
        elif child.is_named and child.type != "comment":
            code = True
    return kind, labels, code


def _switch_case_nodes(switch) -> list:
    """case_statement nodes in the switch body in source order, crossing
    preproc regions, stopping at nested switches."""
    found: list = []

    def rec(node):
        for child in node.children:
            if child.type == "switch_statement":
                continue
            if child.type == "case_statement":
                found.append(child)
            rec(child)

    body = switch.child_by_field_name("body")
    if body is not None:
        rec(body)
    found.sort(key=lambda n: n.start_byte)
    return found


def _case_entry(node) -> dict | None:
    """The case_statement's arms entry: selector plus label(s)."""
    kind, labels, _code = _case_label(node)
    if kind is None:
        return None
    switch = _enclosing_switch(node)
    if switch is None:
        return None
    condition = switch.child_by_field_name("condition")
    selector = _expr_text(condition) if condition is not None else "?"
    if kind == "default":
        arm: list[str] = []
        for other in _switch_case_nodes(switch):
            other_kind, other_labels, _c = _case_label(other)
            if other_kind == "case":
                arm.extend(other_labels)
    else:
        arm = list(labels)
        # stacked labels: label-only case nodes directly above merge in
        parent = node.parent
        if parent is not None:
            siblings = parent.children
            j = next((i for i, c in enumerate(siblings)
                      if c.start_byte == node.start_byte), 0) - 1
            while j >= 0:
                other = siblings[j]
                if other.type == "comment":
                    j -= 1
                    continue
                if other.type != "case_statement":
                    break
                other_kind, other_labels, other_code = _case_label(other)
                if other_kind != "case" or other_code:
                    break
                arm = other_labels + arm
                j -= 1
    return {"kind": kind, "switch": selector, "arm": arm}


def _condition_of_call(call) -> dict:
    """Enter condition for one call node: guards + runtime arms, both keys
    on every row; an ungated call holds two empty lists."""
    path = _ancestor_path(call)
    guards: list[str] = []
    arms: list[dict] = []
    for i in range(len(path) - 1, 0, -1):
        node = path[i]
        if node.type in _CHAIN_TYPES:
            guards.extend(_chain_guards(path, i))
        elif node.type == "if_statement":
            entry = _if_entry(node, path[i - 1])
            if entry is not None:
                arms.append(entry)
        elif node.type in _LOOP_TYPES:
            arms.append({"kind": "loop", "text": _loop_header(node)})
        elif node.type == "case_statement":
            entry = _case_entry(node)
            if entry is not None:
                arms.append(entry)
    return {"guards": guards, "arms": arms}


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


def _resolve_sons(name: str, father_file: str,
                  files_by_name: dict[str, set[str]]) -> list[str | None]:
    """The files a call to *name* binds to: the father's own TU wins (static
    functions), then the sole definition in the tree; a name defined in
    several TUs resolves to **every** file (sorted) — one row each, the
    platform-variant implementations of one call, none external; no
    definition in the tree → ``[None]`` (external)."""
    files = files_by_name.get(name)
    if not files:
        return [None]
    if father_file in files:
        return [father_file]
    if len(files) == 1:
        return [next(iter(files))]
    logger.debug('son "%s" has definitions in %d files, none in the '
                 "father's — one row per candidate file", name, len(files))
    return sorted(files)


def _def_name(func_node) -> str | None:
    """A function_definition's own name, or None when the tree has none."""
    declarator = func_node.child_by_field_name("declarator")
    ident = find_identifier(declarator) if declarator is not None else None
    return _text(ident) if ident is not None else None


def _find_callers(entrances: list[str], records: list[dict],
                  tree_for) -> dict[str, list[str]]:
    """Who calls each entrance, from a reverse pass over the raw trees.

    Deliberately thin: the document cites a father's callers by name, so the
    product is a deduped **name list** per entrance — no conditions, no
    per-occurrence rows (the single collapsed field of ``fathers.json``;
    the raw shape stays re-derivable from source). Order is first
    appearance over the sorted-file, byte-order walk. Shared trees: files
    the father walks already parsed are not re-parsed.
    """
    entrance_set = set(entrances)
    callers: dict[str, list[str]] = {name: [] for name in entrances}
    files = sorted({record["file"] for record in records})
    for _idx, _total, file in iter_progress(files, "Finding callers"):
        root = tree_for(file).root_node
        for func_node in _function_defs(root, None):
            caller = _def_name(func_node)
            if caller is None:
                continue
            for call in _call_nodes(func_node):
                son = _son_name(call)
                if son in entrance_set and caller not in callers[son]:
                    callers[son].append(caller)
    return callers


def run_callsites(root_dir: str, entrances: list[str], records: list[dict],
                  cache_dir: str, code_stamp: str) -> list[dict]:
    """Analyze depth-1 call sites for every entrance and write fathers.json.

    Returns the father records — the exact list persisted, per the data flow
    rule (caches are the cross-run contract; later stages in this run take
    this list, never a reload of the file). The header's ``code_stamp`` and
    ``entrances`` together are the freshness gate's stage-2 condition: a
    later run reuses this file only when both equal its own inputs.
    """
    files_by_name: dict[str, set[str]] = {}
    for record in records:
        files_by_name.setdefault(record["name"], set()).add(record["file"])

    trees: dict[str, object] = {}

    def tree_for(file: str):
        if file not in trees:
            trees[file] = load_raw_tree(file)
        return trees[file]

    fathers: list[dict] = []
    total_sites = 0
    # all resolve: validate_entrances hard-failed otherwise
    for _idx, _total, name in iter_progress(entrances, "Analyzing call sites"):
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
                condition = _condition_of_call(call)
                for son_file in _resolve_sons(son, file, files_by_name):
                    sites.append({
                        "son": son,
                        "file": son_file,
                        "condition": condition,
                    })
        total_sites += len(sites)
        fathers.append({"name": name, "file": file, "call_sites": sites})

    callers_by_name = _find_callers(entrances, records, tree_for)
    for father in fathers:
        father["callers"] = callers_by_name[father["name"]]

    cache_path = _cache_path(cache_dir, root_dir, "fathers")
    write_json(cache_path, {"version": VERSION, "code_stamp": code_stamp,
                            "entrances": entrances, "fathers": fathers})
    logger.debug("archdesign: %s fathers, %s call sites -> %s",
                 len(fathers), total_sites, cache_path)
    return fathers
