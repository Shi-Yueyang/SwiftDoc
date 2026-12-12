"""The 有效等价类 / 无效等价类 translation seam for call-site conditions.

``docgen.py`` asks this module for the two table cells while it joins each
call-site row into the module model; ``generators/markdown.py`` only
prints the resulting strings. Keeping the translation here means a later
wording change touches stage 4 alone — the caches stay raw, no
re-extraction and no AI re-pay.

A condition is a conjunction of independently translated pieces, so each
piece becomes its own **bullet** in the table cell: under 有效等价类 the
bullets are all required, under 无效等价类 any one of them invalidates
(the De Morgan negation of that conjunction). A piece yields a
``(positive, negative)`` pair:

- guards — a bare identifier or ``!identifier`` reads as 定义了A /
  未定义A. ``#ifdef A`` and ``#if A`` are indistinguishable in the cache,
  so a bare identifier always reads as 定义了A — the accepted shorthand.
  Any other preprocessor expression (``defined()``, comparisons, compound
  text) is copied verbatim, with a mechanical ``!(…)`` on the invalid
  side — no interpretation, no cache change.
- ``if`` arms — the stored expression is parsed with the shared C parser
  and its operators are mapped to Chinese: ``==`` 等于, ``!=`` 不等于,
  ``>`` 大于, ``>=`` 大于等于, ``<`` 小于, ``<=`` 小于等于, ``&&`` 且,
  ``||`` 或. Operands stay verbatim (calls, casts, macros, string
  literals), parentheses are preserved, and ``!`` negates its operand.
  The negative side swaps the comparison operator or applies De Morgan,
  so an else arm stored as ``!(A == B)`` reads 不等于 on the valid side
  and 等于 on the invalid one.
- ``case`` / ``default`` arms — every label reads as
  ``{selector} 等于 {label}``; a ``case`` is a set of alternatives
  (positive side joined with 或, negative side with 且), a ``default`` is
  the complement of the switch body's labels (positive side 且, negative
  side 或). Labels stay verbatim; a GNU range label (``1 ... 5``) is not
  an equality and falls back with the rest of the row.
- ``loop`` arms — only the loop's condition is translated, with the same
  expression renderer as an ``if``: a ``for``'s initializer and update
  do not gate entry, and a ``do``'s trailing ``while`` arrives in the
  same header form. An empty condition (``for (;;)``) or a literal-true
  one (``while (1)``) gates nothing and contributes no bullet.

An ungated call — ``guards`` and ``arms`` both empty — is 任何条件均成立 /
无; a tautological ``default`` (a switch with no case labels) contributes
nothing, and a condition left with no pieces reads the same. Anything
unsupported falls back to the raw ``{guards, arms}`` JSON: an
unparseable ``if`` or loop expression, a switch arm with an unusable
label, or a malformed guard (non-text / empty). The fallback is
all-or-nothing — one unsupported piece leaves the whole row raw.
"""

import json
import re
from functools import lru_cache

from shared.parser.functions import parser

_IDENTIFIER = re.compile(r"[A-Za-z_]\w*\Z")

# Operator -> (positive word, negative word). The negative word is the
# phrasing used when the whole expression is negated: comparisons flip,
# logical operators apply De Morgan.
_COMPARISONS: dict[str, tuple[str, str]] = {
    "==": ("等于", "不等于"),
    "!=": ("不等于", "等于"),
    ">": ("大于", "小于等于"),
    ">=": ("大于等于", "小于"),
    "<": ("小于", "大于等于"),
    "<=": ("小于等于", "大于"),
}
_LOGICAL: dict[str, tuple[str, str]] = {
    "&&": ("且", "或"),
    "||": ("或", "且"),
}

# A condition fragment is parsed inside an ``if`` so tree-sitter sees a
# complete statement; the wrapper's own parentheses are unwrapped below.
_WRAPPER = "void __archdesign_probe(void) { if (%s) {} }"
# A loop header arrives as ``while (cond)`` / ``for (init; cond; update)``
# text; a body statement makes it a complete loop.
_LOOP_WRAPPER = "void __archdesign_probe(void) { %s ; }"
_LOOP_TYPES = ("while_statement", "for_statement")
_TRUE_LITERAL = re.compile(r"1[uUlL]*\Z")


def _ungated(condition: dict) -> bool:
    """No preprocessor guard and no runtime arm encloses the call."""
    return not condition.get("guards") and not condition.get("arms")


def _guard_phrase(guard: str) -> tuple[str, str] | None:
    """``(valid, invalid)`` for one guard, or None when malformed.

    A bare identifier or its negation reads as definedness —
    ``#ifdef A`` and ``#if A`` are stored as the same text, so both read
    as 定义了A. Any other preprocessor expression is copied **verbatim**;
    its negative side is the mechanical ``!(…)`` wrapper, never an
    interpretation, so no cache change and no operator guessing.
    """
    if not isinstance(guard, str) or not guard.strip():
        return None
    if _IDENTIFIER.match(guard):
        return f"定义了{guard}", f"未定义{guard}"
    if guard.startswith("!") and _IDENTIFIER.match(guard[1:]):
        name = guard[1:]
        return f"未定义{name}", f"定义了{name}"
    return guard, f"!({guard})"


# ── expression translation ───────────────────────────────────────────


def _text(node) -> str:
    return node.text.decode(errors="replace").strip()


def _first_named(node):
    """The first named child of *node*, or None."""
    for child in node.children:
        if child.is_named:
            return child
    return None


def _find(node, type_name: str):
    """The first descendant of *node* (source order) with *type_name*."""
    stack = [node]
    while stack:
        current = stack.pop()
        if current.type == type_name:
            return current
        stack.extend(reversed(current.children))
    return None


def _find_loop(node):
    """The first ``while``/``for`` statement (source order) in *node*."""
    stack = [node]
    while stack:
        current = stack.pop()
        if current.type in _LOOP_TYPES:
            return current
        stack.extend(reversed(current.children))
    return None


def _operator(node) -> str:
    """The operator token text of a binary/unary expression, else ``""``."""
    op = node.child_by_field_name("operator")
    return _text(op) if op is not None else ""


def _operand_text(node) -> str | None:
    """One comparison operand, in positive form.

    A translated binary nested inside another comparison is parenthesized;
    parentheses already in the source keep themselves.
    """
    text = _render(node, False)
    if text is None:
        return None
    op = _operator(node)
    if node.type == "binary_expression" and (
            op in _COMPARISONS or op in _LOGICAL):
        return f"({text})"
    return text


def _logical_child(node, negated: bool, parent_op: str) -> str | None:
    """One side of a 且/或 join; a differently-joined logical child keeps
    its grouping so the prose stays unambiguous."""
    text = _render(node, negated)
    if text is None:
        return None
    if (node.type == "binary_expression"
            and _operator(node) in _LOGICAL
            and _operator(node) != parent_op):
        return f"({text})"
    return text


def _render(node, negated: bool) -> str | None:
    """Chinese text for one expression node; *negated* renders its logical
    negation (the 无效等价类 side). None when the node cannot render."""
    if node.type == "parenthesized_expression":
        inner = _first_named(node)
        text = _render(inner, negated) if inner is not None else None
        return None if text is None else f"({text})"

    if node.type == "unary_expression" and _operator(node) == "!":
        argument = node.child_by_field_name("argument")
        if argument is None:
            return None
        if argument.type == "parenthesized_expression":
            inner = _first_named(argument)
            text = _render(inner, not negated) if inner is not None else None
            if text is None:
                return None
            # The parentheses existed to scope the ``!``; keep them only
            # when the negation spread into a 且/或 phrase.
            if (inner is not None and inner.type == "binary_expression"
                    and _operator(inner) in _LOGICAL):
                return f"({text})"
            return text
        return _render(argument, not negated)

    if node.type == "binary_expression":
        op = _operator(node)
        left = node.child_by_field_name("left")
        right = node.child_by_field_name("right")
        if left is not None and right is not None:
            if op in _COMPARISONS:
                left_text = _operand_text(left)
                right_text = _operand_text(right)
                if left_text is None or right_text is None:
                    return None
                word = _COMPARISONS[op][1 if negated else 0]
                return f"{left_text} {word} {right_text}"
            if op in _LOGICAL:
                left_text = _logical_child(left, negated, op)
                right_text = _logical_child(right, negated, op)
                if left_text is None or right_text is None:
                    return None
                word = _LOGICAL[op][1 if negated else 0]
                return f"{left_text} {word} {right_text}"

    # Everything else — calls, identifiers, literals, casts, arithmetic,
    # assignment, ternary — reads as written.
    text = _text(node)
    return f"非({text})" if negated else text


@lru_cache(maxsize=None)
def _expression_pair(text: str) -> tuple[str, str] | None:
    """``(positive, negative)`` Chinese text for one C expression fragment,
    or None when it does not parse."""
    fragment = text.strip()
    if not fragment:
        return None
    root = parser.parse(bytes(_WRAPPER % fragment, "utf-8")).root_node
    if root.has_error:
        return None
    statement = _find(root, "if_statement")
    node = (statement.child_by_field_name("condition")
            if statement is not None else None)
    while node is not None and node.type == "parenthesized_expression":
        node = _first_named(node)
    if node is None:
        return None
    positive = _render(node, False)
    negative = _render(node, True)
    if positive is None or negative is None:
        return None
    return positive, negative


# ── arm pairs ────────────────────────────────────────────────────────


def _if_pair(arm: dict) -> tuple[str, str] | None:
    text = arm.get("text")
    return _expression_pair(text) if isinstance(text, str) else None


def _switch_pair(arm: dict) -> tuple[str, str] | None:
    """``(positive, negative)`` for one ``case``/``default`` arm.

    A ``case`` is the set of labels that reach the body — alternatives on
    the valid side, their conjunction on the invalid side. A ``default``
    is the complement of the switch body's labels — the negations
    conjoined on the valid side, the equalities disjoined on the invalid
    side.
    """
    kind = arm.get("kind")
    selector = arm.get("switch")
    labels = arm.get("arm")
    if not isinstance(selector, str) or not selector.strip():
        return None
    if not isinstance(labels, list) or not labels:
        return None
    selector = selector.strip()
    equalities: list[str] = []
    inequalities: list[str] = []
    for label in labels:
        if not isinstance(label, str):
            return None
        label = label.strip()
        if not label or "..." in label:  # GNU range: not an equality
            return None
        equalities.append(f"{selector} 等于 {label}")
        inequalities.append(f"{selector} 不等于 {label}")
    if kind == "case":
        return " 或 ".join(equalities), " 且 ".join(inequalities)
    return " 且 ".join(inequalities), " 或 ".join(equalities)


def _literal_true(node) -> bool:
    """A condition that is trivially always true, so its loop gates
    nothing: the integer literal ``1`` (with any suffix) or ``true``."""
    text = _text(node)
    return text == "true" or bool(_TRUE_LITERAL.match(text))


@lru_cache(maxsize=None)
def _loop_pair_text(text: str) -> tuple[tuple[str, str], ...] | None:
    """Translate one loop header's condition.

    Only the condition matters: a ``for``'s initializer and update do not
    gate entry, and a ``do``'s trailing ``while`` arrives in the same
    header form as a plain ``while``. ``()`` is the tautology — an empty
    condition (``for (;;)``) or a literal-true one (``while (1)``) —
    which contributes no bullet; None means the header did not parse.
    """
    header = text.strip()
    if not header:
        return None
    root = parser.parse(bytes(_LOOP_WRAPPER % header, "utf-8")).root_node
    if root.has_error:
        return None
    loop = _find_loop(root)
    if loop is None:
        return None
    condition = loop.child_by_field_name("condition")
    while condition is not None and condition.type == "parenthesized_expression":
        condition = _first_named(condition)
    if condition is None or _literal_true(condition):
        return ()
    positive = _render(condition, False)
    negative = _render(condition, True)
    if positive is None or negative is None:
        return None
    return ((positive, negative),)


def _loop_pairs(arm: dict) -> list[tuple[str, str]] | None:
    text = arm.get("text")
    if not isinstance(text, str):
        return None
    pairs = _loop_pair_text(text)
    return None if pairs is None else list(pairs)


def _arm_pairs(arm: dict) -> list[tuple[str, str]] | None:
    """The pairs one arm contributes; [] for a tautological ``default``
    (a switch with no case labels) or loop (an empty / literal-true
    condition), None when unsupported."""
    kind = arm.get("kind")
    if kind == "if":
        pair = _if_pair(arm)
        return None if pair is None else [pair]
    if kind in ("case", "default"):
        if kind == "default" and not arm.get("arm"):
            return []
        pair = _switch_pair(arm)
        return None if pair is None else [pair]
    if kind == "loop":
        return _loop_pairs(arm)
    return None


def _condition_pairs(condition: dict) -> list[tuple[str, str]] | None:
    """Every piece's ``(positive, negative)`` pair, or None when any piece
    is unsupported — the strict all-or-nothing fallback."""
    pairs: list[tuple[str, str]] = []
    for guard in condition.get("guards") or []:
        pair = _guard_phrase(guard)
        if pair is None:
            return None
        pairs.append(pair)
    for arm in condition.get("arms") or []:
        arm_pairs = _arm_pairs(arm)
        if arm_pairs is None:
            return None
        pairs.extend(arm_pairs)
    return pairs


# ── table cells ──────────────────────────────────────────────────────


def valid_items(condition: dict) -> list[str]:
    """有效等价类 bullets: ungated → 任何条件均成立; otherwise one bullet
    per translated piece; unsupported → the raw condition JSON."""
    if _ungated(condition):
        return ["任何条件均成立"]
    pairs = _condition_pairs(condition)
    if pairs is None:
        return [json.dumps(condition, ensure_ascii=False)]
    if not pairs:
        return ["任何条件均成立"]
    return [positive for positive, _negative in pairs]


def invalid_items(condition: dict) -> list[str]:
    """无效等价类 bullets: ungated → 无; otherwise each piece's negation;
    unsupported → empty until a translation exists."""
    if _ungated(condition):
        return ["无"]
    pairs = _condition_pairs(condition)
    if pairs is None:
        return []
    if not pairs:
        return ["无"]
    return [negative for _positive, negative in pairs]
