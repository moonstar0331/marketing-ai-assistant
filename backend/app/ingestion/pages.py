import logging
import os
import tempfile
from collections import defaultdict
from contextlib import closing
from pathlib import Path

import pdfplumber
import pypdfium2
from PIL import Image, ImageOps

from . import rapid
from .formats import PDF_LOCK, oriented_image, render_bitmap
from .probe import ocr_probe
from .text import chunks

LONG_IMAGE_TILE_HEIGHT = 1200
LONG_IMAGE_TILE_OVERLAP = 120
LONG_IMAGE_MAX_TILES = 16


def _image_box(points, width, height):
    xs, ys = zip(*points)
    box = [max(0.0, min(xs) / width), max(0.0, min(ys) / height), min(1.0, max(xs) / width), min(1.0, max(ys) / height)]
    return box if box[2] > box[0] and box[3] > box[1] else None


def _page_mapper(source, pdf_page, bitmap):
    left, bottom, right, top = pdf_page.get_mediabox()
    origin_x, origin_y = source.mediabox[:2]
    rotation = source.rotation % 360
    converter = bitmap.get_posconv(pdf_page)

    def coordinate(x, y):
        u, v = x - origin_x, y - origin_y
        if rotation == 90:
            return left + v, bottom + u
        if rotation == 180:
            return right - u, bottom + v
        if rotation == 270:
            return right - v, top - u
        return left + u, top - v

    def convert(rectangle):
        x0, y0, x1, y1 = rectangle
        points = [converter.to_bitmap(*coordinate(x, y)) for x in (x0, x1) for y in (y0, y1)]
        return _image_box(points, bitmap.width, bitmap.height)

    return convert


def _union(boxes):
    left, top, right, bottom = zip(*boxes)
    return [min(left), min(top), max(right), max(bottom)]


def _overlap(a, b):
    cross = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    area = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return cross / area if area else 0


def _ocr_blocks(image: Image.Image, page: int, region=None, angle=0, *, sparse=False) -> list[dict]:
    width, height = image.size
    region = region or [0, 0, 1, 1]
    left, top, right, bottom = (round(region[0] * width), round(region[1] * height), round(region[2] * width), round(region[3] * height))
    if right - left < 12 or bottom - top < 12:
        return []
    area = image.crop((left, top, right, bottom))
    grayscale = ImageOps.grayscale(area)
    prepared = grayscale if sparse else grayscale.point(lambda pixel: 255 if pixel >= 180 else 0)
    if angle:
        prepared = prepared.rotate(angle, expand=True)
    tessdata = os.environ.get("APP_TESSDATA_DIR")
    with tempfile.TemporaryDirectory() as temporary:
        path = Path(temporary) / "image.png"
        prepared.save(path)
        report = ocr_probe(path, os.environ.get("APP_TESSERACT", "tesseract"), Path(tessdata) if tessdata else None,
                           page_segmentation=11 if sparse else 6)
    lines = defaultdict(list)
    for word in report["words"]:
        lines[tuple(word["line"])].append(word)
    result = []

    def to_original(x, y):
        if angle == 90:
            return left + area.width - y, top + x
        if angle == 180:
            return left + area.width - x, top + area.height - y
        if angle == 270:
            return left + y, top + area.height - x
        return left + x, top + y

    for words in lines.values():
        points = [to_original(a, b) for x, y, w, h in (word["box"] for word in words) for a in (x, x + w) for b in (y, y + h)]
        box = _image_box(points, width, height)
        if box is None:
            continue
        confidence = min(word["confidence"] for word in words)
        result.extend({
            "text": value, "method": "ocr", "locator": {"kind": "page", "page": page, "box": box},
            "confidence": confidence, "needs_review": confidence < 70,
        } for value in chunks(" ".join(word["text"] for word in words)))
    return result


def _page_ocr(image, page, rotation, region=None):
    def score(blocks):
        count = sum(len(block["text"]) for block in blocks)
        return sum(block["confidence"] * len(block["text"]) for block in blocks) / max(count, 1)

    upright = _ocr_blocks(image, page, region)
    if rotation and score(upright) < 82:
        alternative = _ocr_blocks(image, page, region, angle=rotation)
        if score(alternative) > score(upright) + 5:
            return alternative
    return upright


def image_blocks(path: Path) -> list[dict]:
    image = oriented_image(path)
    if rapid.available():
        try:
            return rapid.rapid_blocks(image, 1)
        except Exception:
            logging.getLogger(__name__).warning("RapidOCR failed; using Tesseract", exc_info=True)
    if image.height > 3000 and image.height >= 4 * image.width and image.width >= 160:
        return _long_image_blocks(image)
    image.thumbnail((3000, 3000))
    return _ocr_blocks(image, 1)


def _long_image_blocks(image: Image.Image) -> list[dict]:
    step = LONG_IMAGE_TILE_HEIGHT - LONG_IMAGE_TILE_OVERLAP
    max_height = LONG_IMAGE_TILE_HEIGHT + (LONG_IMAGE_MAX_TILES - 1) * step
    image.thumbnail((3000, max_height))
    height = image.height
    result = []
    for start in range(0, height - LONG_IMAGE_TILE_OVERLAP, step):
        end = min(height, start + LONG_IMAGE_TILE_HEIGHT)
        core_start = start + LONG_IMAGE_TILE_OVERLAP / 2 if start else 0
        core_end = end - LONG_IMAGE_TILE_OVERLAP / 2 if end < height else height
        region = [0, start / height, 1, end / height]
        for block in _ocr_blocks(image, 1, region, sparse=True):
            _, top, _, bottom = block["locator"]["box"]
            center = (top + bottom) * height / 2
            if core_start <= center < core_end:
                result.append(block)
    return sorted(result, key=lambda block: (block["locator"]["box"][1], block["locator"]["box"][0]))


def _table_blocks(source, convert, page_number):
    result, regions = [], []
    for number, table in enumerate(source.find_tables(), 1):
        region = convert(table.bbox)
        if region is None:
            continue
        values = table.extract()
        if not values:
            continue
        regions.append(region)
        headers = [value.strip() if value else "" for value in values[0]]
        column_headers = len(headers) > 2 or headers == ["항목", "값"]
        for row_number, (row, geometry) in enumerate(zip(values, table.rows), 1):
            for column, (cell, rectangle) in enumerate(zip(row, geometry.cells), 1):
                box = convert(rectangle) if rectangle else None
                if not cell or box is None:
                    continue
                header = ""
                if column_headers:
                    if row_number > 1 and column <= len(headers):
                        header = headers[column - 1]
                elif column > 1 and row[0]:
                    header = row[0].strip()
                locator = {
                    "kind": "pdf_cell", "page": page_number, "box": box, "table": number, "row": row_number,
                    "column": column, "header": header[:160],
                }
                result.extend({
                    "text": value, "method": "pdf", "locator": locator, "needs_review": any(entry is None for entry in row),
                } for value in chunks(cell))
    return result, regions


def _paragraph_blocks(source, convert, page_number, tables):
    words = []
    for word in source.extract_words():
        box = convert((word["x0"], word["top"], word["x1"], word["bottom"]))
        if box is not None and not any(_overlap(box, table) > 0.8 for table in tables):
            words.append((word["text"], box))
    lines: list[list] = []
    for word in words:
        text_box = word[1]
        if not lines or (
            abs(text_box[1] - lines[-1][0][1][1]) > max(0.006, (text_box[3] - text_box[1]) / 2)
            or text_box[0] - lines[-1][-1][1][2] > 0.085
        ):
            lines.append([])
        lines[-1].append(word)

    paragraphs: list[list] = []
    for line in lines:
        box = _union(entry[1] for entry in line)
        if not paragraphs or (
            box[1] < paragraphs[-1][-1][1][1] or box[1] - paragraphs[-1][-1][1][3] > 0.018
            or abs(box[0] - paragraphs[-1][-1][1][0]) > 0.10
        ):
            paragraphs.append([])
        paragraphs[-1].append((" ".join(entry[0] for entry in line), box))
    return [
        {"text": value, "method": "pdf", "locator": {"kind": "page", "page": page_number, "box": _union(box for _, box in paragraph)}}
        for paragraph in paragraphs for value in chunks("\n".join(text for text, _ in paragraph))
    ]


def _distinct_ocr(candidate, digital) -> bool:
    text = "".join(candidate["text"].casefold().split())
    for native in digital:
        original = "".join(native["text"].casefold().split())
        if _overlap(candidate["locator"]["box"], native["locator"]["box"]) > 0.45 and (text in original or original in text):
            return False
    return True


def pdf_blocks(path: Path, page_number: int) -> list[dict]:
    with pdfplumber.open(path) as pdf, closing(pypdfium2.PdfDocument(path)) as document:
        source = pdf.pages[page_number - 1]
        with closing(document[page_number - 1]) as page, closing(render_bitmap(page, 300 / 72)) as bitmap:
            convert = _page_mapper(source, page, bitmap)
            tables, regions = _table_blocks(source, convert, page_number)
            digital = _paragraph_blocks(source, convert, page_number, regions) + tables
            text = " ".join(entry["text"] for entry in digital)
            reliable = any(char.isalnum() for char in text) and "(cid:" not in text and "\ufffd" not in text
            if not reliable:
                return _page_ocr(bitmap.to_pil(), page_number, source.rotation) if source.images or source.chars or source.curves else []
            images = []
            for figure in source.images:
                box = convert((figure["x0"], figure["top"], figure["x1"], figure["bottom"]))
                if box and (box[2] - box[0]) * (box[3] - box[1]) >= 0.018 and not any(_overlap(box, other) > 0.90 for other in images):
                    images.append(box)
            # Large figures in mixed pages may contain labels or an entire scanned passage.
            for box in images[:12]:
                digital.extend(block for block in _page_ocr(bitmap.to_pil(), page_number, source.rotation, box) if _distinct_ocr(block, digital))
            return sorted(digital, key=lambda block: (block["locator"]["box"][1], block["locator"]["box"][0]))


def preview_image(path: Path, file_format: str, page_number: int) -> Image.Image:
    if file_format == "pdf":
        with PDF_LOCK, closing(pypdfium2.PdfDocument(path)) as doc:
            if not 1 <= page_number <= len(doc):
                raise IndexError(page_number)
            with closing(doc[page_number - 1]) as page, closing(render_bitmap(page, 1.7)) as bitmap:
                return bitmap.to_pil().convert("RGB")
    if page_number != 1:
        raise IndexError(page_number)
    image = oriented_image(path)
    image.thumbnail((1800, 1800))
    return image
