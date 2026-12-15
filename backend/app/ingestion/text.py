import re
from pathlib import Path

from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph

from .formats import text_content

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
