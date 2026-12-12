"""archdesign docx renderer: one module model -> Word document bytes.

Presentation only, mirroring ``generators/markdown.py``: ``docgen.py`` has
already joined both caches into the module model — fathers in config order,
every guard-variant block, and the sons table rows with their conditions —
so this module only turns that model into a Word document.

The section shape matches the markdown document: one Heading 1 per module,
Heading 2 per father, Heading 3 per guard-variant body when a father has
more than one, the same header sentence, the ``输入参数`` bullets, and the
four-column sons table. The equivalence-class cells hold a real bulleted
list (a docx cell can), one paragraph per piece. An absent description
renders as the literal ``no description``; an absent ``declaration`` as
``（声明不可用）``.
"""

import io
from typing import Any

from docx import Document
from docx.document import Document as DocxDocument
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt

EXTENSION = ".docx"

_DECLARATION_UNAVAILABLE = "（声明不可用）"
_END_PUNCT = "。！？.!?"
_HEADER_SHADING = "D9E2F3"


def _sentence(text: str) -> str:
    """*text* with one closing period unless it already ends in punctuation."""
    return text if text and text[-1] in _END_PUNCT else f"{text}。"


def _guards_label(guards: list[str]) -> str:
    """The heading label of one guard-variant body."""
    return " && ".join(guards) if guards else "无条件"


def _create_document() -> DocxDocument:
    """A Word document with the same page setup and fonts as moduledesign's."""
    document = Document()

    section = document.sections[0]
    section.top_margin = Cm(2.54)
    section.bottom_margin = Cm(2.54)
    section.left_margin = Cm(3.17)
    section.right_margin = Cm(3.17)

    style = document.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10.5)
    style.element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")

    for level, size in [(1, 16), (2, 13), (3, 11)]:
        heading_style = document.styles[f"Heading {level}"]
        heading_style.font.size = Pt(size)
        heading_style.font.bold = True
        heading_style.font.name = "Calibri"
        heading_style.element.rPr.rFonts.set(qn("w:eastAsia"),
                                             "Microsoft YaHei")

    return document


def _set_cell_shading(cell: Any, color: str) -> None:
    shading = OxmlElement("w:shd")
    shading.set(qn("w:fill"), color)
    shading.set(qn("w:val"), "clear")
    cell._tc.get_or_add_tcPr().append(shading)


def _set_cell_text(cell: Any, text: str, bold: bool = False) -> None:
    cell.text = ""
    run = cell.paragraphs[0].add_run(str(text))
    run.font.size = Pt(9)
    run.font.name = "Calibri"
    run.bold = bold


def _set_cell_bullets(cell: Any, items: list[str]) -> None:
    """One paragraph per condition piece — a docx cell can hold a real list."""
    cell.text = ""
    for index, item in enumerate(items):
        paragraph = (cell.paragraphs[0] if index == 0
                     else cell.add_paragraph())
        run = paragraph.add_run(f"• {item}")
        run.font.size = Pt(9)
        run.font.name = "Calibri"


def _render_variant(document: DocxDocument, father: dict,
                    variant: dict) -> None:
    """The header sentence — description, declaration, callers/return, and
    ``无输入。`` when there is no input list — then the input bullets."""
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
    document.add_paragraph(header)
    if not inputs:
        return
    label = document.add_paragraph()
    label.add_run("输入参数").bold = True
    for inp in inputs:
        text = (f"{inp['name']}（{inp['direction']}）：{inp['description']}"
                if inp["direction"]
                else f"{inp['name']}：{inp['description']}")
        document.add_paragraph(text, style="List Bullet")


def _render_sons(document: DocxDocument, sons: list[dict]) -> None:
    """The depth-1 table; the two equivalence-class cells are precomputed
    by ``conditions.py`` — this renderer only prints them."""
    if not sons:
        document.add_paragraph("（无）")
        return
    table = document.add_table(rows=1, cols=4)
    table.style = "Table Grid"
    for index, title in enumerate(
            ("函数名称", "描述", "有效等价类", "无效等价类")):
        cell = table.rows[0].cells[index]
        _set_cell_text(cell, title, bold=True)
        _set_cell_shading(cell, _HEADER_SHADING)
    for son in sons:
        row = table.add_row()
        _set_cell_text(row.cells[0], son["name"])
        _set_cell_text(row.cells[1], son["description"])
        _set_cell_bullets(row.cells[2], son["valid"])
        _set_cell_bullets(row.cells[3], son["invalid"])


def render_module(doc: dict) -> bytes:
    """Render one module model (``docgen._module_document``) as .docx bytes."""
    document = _create_document()
    document.add_heading(doc["name"], level=1)
    for father in doc["fathers"]:
        document.add_heading(father["name"], level=2)
        variants = father["variants"]
        for variant in variants:
            if len(variants) > 1:
                document.add_heading(_guards_label(variant["guards"]),
                                     level=3)
            _render_variant(document, father, variant)
        _render_sons(document, father["sons"])
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()
