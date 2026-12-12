"""archdesign markdown renderer: one module model -> UTF-8 markdown bytes.

Presentation only. ``docgen.py`` has already joined both caches into the
module model — fathers in config order, every guard-variant block, and the
sons table rows with their conditions — so this module emits the exact
markdown text and nothing else.

Each father block opens with one plain-text header line — description,
inline declaration (whitespace collapsed), callers/return, and ``无输入。``
when the input list is empty — then the input bullets, then the sons
table.

The two class cells arrive from ``conditions.py`` as lists — one
translated piece per bullet (or a single raw-JSON fallback item) — and
are printed as ``<br>``-separated ``•`` items inside the cell, since a
markdown table cell cannot hold a real list; docgen never interprets an
arm. An absent description renders as the literal
``no description``; an absent ``declaration`` as ``（声明不可用）``.
"""

EXTENSION = ".md"

_DECLARATION_UNAVAILABLE = "（声明不可用）"
_END_PUNCT = "。！？.!?"


def _sentence(text: str) -> str:
    """*text* with one closing period unless it already ends in punctuation."""
    return text if text and text[-1] in _END_PUNCT else f"{text}。"


def _cell(value: str) -> str:
    """A markdown table cell: pipes escaped, newlines folded to spaces."""
    return str(value).replace("|", "\\|").replace("\n", " ")




def _guards_label(guards: list[str]) -> str:
    """The heading label of one guard-variant body."""
    return " && ".join(guards) if guards else "无条件"


def _render_variant(father: dict, variant: dict, lines: list[str]) -> None:
    """The header is one plain text line — description, declaration,
    callers/return, and ``无输入。`` when there is no input list; the
    bullets, when any, follow beneath it."""
    declaration = variant["declaration"]
    declaration_text = (" ".join(declaration.split()) if declaration
                        else _DECLARATION_UNAVAILABLE)
    callers = father["callers"]
    caller_clause = (f"该函数由 {'、'.join(callers)} 调用"
                     if callers else "该函数无工程内调用者")
    return_type = variant["return_type"]
    return_clause = ("无返回值" if not return_type or return_type == "void"
                     else f"返回 {return_type}")
    header = (f"{_sentence(variant['description'])}函数：{declaration_text}"
              f"{caller_clause}，{return_clause}。")
    inputs = variant["inputs"]
    if not inputs:
        header += "无输入。"
    lines.extend([header, ""])
    if not inputs:
        return
    lines.append("输入参数")
    for inp in inputs:
        if inp["direction"]:
            lines.append(
                f"- {inp['name']}（{inp['direction']}）：{inp['description']}")
        else:
            lines.append(f"- {inp['name']}：{inp['description']}")
    lines.append("")


def _items_cell(items: list[str]) -> str:
    """One equivalence-class cell, one bullet per condition piece.

    A markdown table cell cannot hold a real list, so ``<br>`` separates
    the bullets; 有效 bullets are all required, 无效 bullets are
    alternatives (any one invalidates).
    """
    return "<br>".join(f"• {_cell(item)}" for item in items)


def _render_sons(sons: list[dict], lines: list[str]) -> None:
    """The depth-1 table; the two equivalence-class cells are precomputed
    by ``conditions.py`` — this renderer only prints them."""
    if not sons:
        lines.extend(["（无）", ""])
        return
    lines.append("| 函数名称 | 描述 | 有效等价类 | 无效等价类 |")
    lines.append("|---|---|---|---|")
    for son in sons:
        lines.append(
            f"| {_cell(son['name'])} | {_cell(son['description'])} "
            f"| {_items_cell(son['valid'])} "
            f"| {_items_cell(son['invalid'])} |")
    lines.append("")


def render_module(doc: dict) -> bytes:
    """Render one module model (``docgen._module_document``) as UTF-8 bytes."""
    lines: list[str] = [f"# {doc['name']}", ""]
    for father in doc["fathers"]:
        lines.extend([f"## {father['name']}", ""])
        variants = father["variants"]
        for variant in variants:
            if len(variants) > 1:
                lines.extend([f"### {_guards_label(variant['guards'])}", ""])
            _render_variant(father, variant, lines)
        _render_sons(father["sons"], lines)
    return ("\n".join(lines).rstrip("\n") + "\n").encode("utf-8")
