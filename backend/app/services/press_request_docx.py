from pathlib import Path

from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_ROW_HEIGHT_RULE, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_COLOR_INDEX
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor

from app.services.channels import CHANNELS, PRESS_REQUEST
from app.services.press_requests import copy_paragraphs

LOGO = Path(__file__).parents[1] / "assets" / "press-request-logo.png"
SECTION_NOTES = {
    "lead": "도서 출간 소식과 전달할 핵심 내용을 적습니다.",
    "body": "기획 배경, 교재 구성과 특징, 학습 활용 방법을 설명합니다.",
    "closing": "확인된 책임자 발언, 판매 안내 또는 향후 계획을 적습니다.",
}


def _shade(cell, fill: str) -> None:
    shading = OxmlElement("w:shd")
    shading.set(qn("w:fill"), fill)
    cell._tc.get_or_add_tcPr().append(shading)


def _table_text(cell, text, *, center=False, bold=False, color=None, size=10):
    cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
    paragraph = cell.paragraphs[0]
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER if center else WD_ALIGN_PARAGRAPH.LEFT
    paragraph.paragraph_format.space_after = Pt(0)
    paragraph.paragraph_format.line_spacing = 1.0
    run = paragraph.add_run(text)
    run.bold = bold
    run.font.size = Pt(size)
    if color:
        run.font.color.rgb = RGBColor.from_string(color)


def _request_table(document, fields, labels):
    table = document.add_table(rows=4, cols=4)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    for column, width in zip(table.columns, (31.9, 57.5, 27.5, 45.1)):
        column.width = Mm(width)
        for cell in column.cells:
            cell.width = column.width
    for row, height in zip(table.rows, (16.25, 14.45, 14.45, 70.05)):
        row.height = Pt(height)
        row.height_rule = WD_ROW_HEIGHT_RULE.AT_LEAST
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        border = OxmlElement(f"w:{edge}")
        for attribute, value in (("val", "single"), ("sz", "4"), ("color", "95BBC5")):
            border.set(qn(f"w:{attribute}"), value)
        borders.append(border)
    table._tbl.tblPr.insert_element_before(borders, "w:shd", "w:tblLayout", "w:tblCellMar", "w:tblLook")

    title = table.cell(0, 0).merge(table.cell(0, 3))
    _shade(title, "4BACC6")
    _table_text(title, "언론 보도자료 요청서", center=True, bold=True, color="FFFFFF", size=11)
    for column, key in enumerate(("department", "contact")):
        label = table.cell(1, column * 2)
        value = table.cell(1, column * 2 + 1)
        _shade(label, "DAEEF3")
        _shade(value, "DAEEF3")
        _table_text(label, labels[key], center=True, bold=True)
        _table_text(value, fields[key], center=True)
    for row, key in ((2, "press_schedule"), (3, "attachments")):
        label = table.cell(row, 0)
        value = table.cell(row, 1).merge(table.cell(row, 3))
        _shade(label, "DAEEF3")
        _shade(value, "DAEEF3")
        name = "보도 희망일 및\n당부사항" if key == "press_schedule" else labels[key]
        _table_text(label, name, center=True, bold=True)
        _table_text(value, fields[key], color="C00000" if key == "press_schedule" else None)


def request_layout(document, fields: dict[str, str]) -> None:
    section = document.sections[0]
    section.top_margin = Mm(30)
    section.bottom_margin = section.left_margin = section.right_margin = Mm(25.4)
    section.header_distance, section.footer_distance = Mm(15), Mm(17.5)
    header = section.header.paragraphs[0]
    header.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    header.paragraph_format.space_after = Pt(0)
    header.add_run().add_picture(str(LOGO), width=Mm(37.4))

    normal = document.styles["Normal"]
    normal.paragraph_format.line_spacing = 1.15
    normal.paragraph_format.space_after = Pt(7)
    normal.paragraph_format.widow_control = True
    labels = CHANNELS[PRESS_REQUEST].fields
    _request_table(document, fields, labels)

    headline_label = document.add_paragraph()
    headline_label.alignment = WD_ALIGN_PARAGRAPH.CENTER
    headline_label.paragraph_format.space_before = Pt(12)
    headline_label.paragraph_format.space_after = Pt(10)
    headline_label.paragraph_format.keep_with_next = True
    headline_run = headline_label.add_run(f"[{labels['title']}]")
    headline_run.bold, headline_run.font.size = True, Pt(16)

    headline = document.add_paragraph()
    headline.alignment = WD_ALIGN_PARAGRAPH.CENTER
    headline.paragraph_format.keep_together = True
    title = headline.add_run(" ".join(copy_paragraphs(fields["title"])))
    title.bold, title.font.size = True, Pt(16)
    if fields["asset_note"].strip():
        note = document.add_paragraph()
        note.alignment = WD_ALIGN_PARAGRAPH.CENTER
        note.paragraph_format.keep_together = True
        run = note.add_run(fields["asset_note"].strip())
        run.bold = True
        run.font.color.rgb = RGBColor.from_string("FFFFFF")
        run.font.highlight_color = WD_COLOR_INDEX.DARK_BLUE

    for key, guide in SECTION_NOTES.items():
        heading = document.add_paragraph()
        heading.paragraph_format.space_before = Pt(9)
        heading.paragraph_format.space_after = Pt(5)
        paragraphs = copy_paragraphs(fields[key])
        heading.paragraph_format.keep_with_next = bool(paragraphs)
        label = heading.add_run(f"[{labels[key]}] ")
        instruction = heading.add_run(guide)
        instruction.underline = True
        for run in (label, instruction):
            run.bold = True
            run.font.color.rgb = RGBColor.from_string("31849B")
        for text in paragraphs:
            paragraph = document.add_paragraph(text)
            paragraph.paragraph_format.first_line_indent = Pt(10)
            paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
