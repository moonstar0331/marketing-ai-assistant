import re
from contextlib import closing
from datetime import date, datetime
from pathlib import Path

from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from app.book_metadata import LABELS

from .formats import MAX_SHEET_COLUMNS, MAX_SHEET_ROWS, text_content

CHUNK_SIZE = 750


def chunks(text: str):
    while len(text) > CHUNK_SIZE:
        split = text.rfind(" ", CHUNK_SIZE // 2, CHUNK_SIZE + 1)
        split = CHUNK_SIZE if split == -1 else split
        yield text[:split].strip()
        text = text[split:].strip()
    if text.strip():
        yield text.strip()


def read_text(path: Path, markdown: bool) -> list[dict]:
    with path.open("rb") as file:
        lines = text_content(file).splitlines()
    blocks = []
    heading = ""
    paragraph = []
    start = 1

    def submit(end: int):
        for value in chunks("\n".join(paragraph)):
            blocks.append({"text": value, "method": "text", "locator": {"kind": "lines", "start": start, "end": end, "heading": heading}})
        paragraph.clear()

    for line_number, line in enumerate(lines, 1):
        match = re.match(r"^\s{0,3}#{1,6}\s+(.+)$", line) if markdown else None
        if match:
            submit(line_number - 1)
            title = match[1].rstrip(" #")
            heading = title[:300]
            locator = {"kind": "heading", "start": line_number, "end": line_number, "heading": heading}
            blocks.extend({"text": value, "method": "text", "locator": locator} for value in chunks(title))
        elif not line.strip():
            submit(line_number - 1)
        else:
            if not paragraph:
                start = line_number
            paragraph.append(line.rstrip())
    submit(len(lines))
    return blocks


def read_docx(path: Path) -> list[dict]:
    document = Document(path)
    blocks = []
    headings: dict[int, str] = {}
    paragraph = table = 0
    for item in document.iter_inner_content():
        if isinstance(item, Paragraph):
            paragraph += 1
            style = item.style.name if item.style else ""
            text = item.text.strip()
            match = re.fullmatch(r"Heading ([1-9])", style)
            if match and text:
                level = int(match[1])
                headings = {key: value for key, value in headings.items() if key < level}
                headings[level] = text[:160]
            numbered = bool(item._p.xpath("./w:pPr/w:numPr")) or style.startswith("List")
            locator = {
                "kind": "docx_heading" if match else "docx_list" if numbered else "docx_paragraph",
                "paragraph": paragraph,
                "heading": " / ".join(headings.values())[:300],
            }
            blocks.extend({"text": value, "method": "docx", "locator": locator} for value in chunks(text))
        elif isinstance(item, Table):
            table += 1
            headers = [cell.text.strip() for cell in item.rows[0].cells] if item.rows else []
            has_header = bool(item.rows and item.rows[0]._tr.xpath("./w:trPr/w:tblHeader"))
            column_headers = has_header or len(headers) > 2 or (len(headers) == 2 and headers == ["항목", "값"])
            seen = set()
            for row_number, row in enumerate(item.rows, 1):
                for column, cell in enumerate(row.cells, 1):
                    if cell._tc in seen:
                        continue
                    seen.add(cell._tc)
                    if column_headers:
                        header = headers[column - 1] if row_number > 1 and column <= len(headers) else ""
                    else:
                        header = row.cells[0].text.strip() if column > 1 else ""
                    locator = {
                        "kind": "docx_cell", "table": table, "row": row_number, "column": column,
                        "heading": " / ".join(headings.values())[:300], "header": header[:160],
                    }
                    blocks.extend({"text": value, "method": "docx", "locator": locator} for value in chunks(cell.text))
    return blocks


def read_xlsx(path: Path, unit: int) -> list[dict]:
    # Originals are stored by hash without a filename extension.
    with path.open("rb") as stream, closing(load_workbook(stream, read_only=True, data_only=True, keep_links=False)) as book:
        sheet = book.worksheets[unit - 1]
        blocks = []
        value_column = None
        columns = {}
        for row, values in enumerate(sheet.iter_rows(max_row=min(sheet.max_row or MAX_SHEET_ROWS, MAX_SHEET_ROWS),
                                                      max_col=min(sheet.max_column or MAX_SHEET_COLUMNS, MAX_SHEET_COLUMNS),
                                                      values_only=True), 1):
            cells = {column: (value.date().isoformat() if isinstance(value, datetime) else value.isoformat() if isinstance(value, date)
                              else str(value).strip()) for column, value in enumerate(values, 1) if value is not None and str(value).strip()}
            if not cells:
                continue
            if "기입란" in cells.values():
                value_column = next(column for column, value in cells.items() if value == "기입란")
                continue
            if value_column is None:
                recognized = {column: value for column, value in cells.items()
                              if any(label.fullmatch(value) for label in LABELS.values())}
                if len(recognized) >= 2 and (len(recognized) == len(cells)
                                              or any(LABELS["book_title"].fullmatch(value) for value in recognized.values())):
                    columns = recognized
                    continue
                if columns:
                    for column, label in columns.items():
                        if column in cells:
                            locator = {"kind": "xlsx_cell", "sheet": sheet.title, "cell": f"{get_column_letter(column)}{row}",
                                       "header": label, "record": row}
                            blocks.extend({"text": part, "method": "xlsx", "locator": locator} for part in chunks(cells[column]))
                    # Keep additional columns (such as author and notes) available in the ordinary excerpt.
                    cells = {column: value for column, value in cells.items() if column not in columns}
                    if not cells:
                        continue
                elif len(cells) == 2 and len(recognized) == 1 and min(cells) in recognized:
                    label, value = cells.values()
                    locator = {"kind": "xlsx_cell", "sheet": sheet.title, "cell": f"{get_column_letter(max(cells))}{row}",
                               "header": label}
                    blocks.extend({"text": part, "method": "xlsx", "locator": locator} for part in chunks(value))
                    continue
            label = next((text for column, text in reversed(cells.items()) if value_column and column < value_column), "")
            keyed = value_column is not None and label and value_column in cells
            text = cells[value_column] if keyed else " / ".join(cells.values())
            first, last = (value_column, value_column) if keyed else (min(cells), max(cells))
            cell = f"{get_column_letter(first)}{row}"
            if first != last:
                cell += f":{get_column_letter(last)}{row}"
            locator = {"kind": "xlsx_cell", "sheet": sheet.title, "cell": cell, "header": label[:160] if keyed else ""}
            if columns and value_column is None:
                locator["record"] = row
            if keyed:
                paragraphs = re.split(r"\n\s*\n|\n(?=\s*[•●])", text)
            else:
                paragraphs = [text]
            blocks.extend({"text": part, "method": "xlsx", "locator": locator} for paragraph in paragraphs for part in chunks(paragraph))
        return blocks
