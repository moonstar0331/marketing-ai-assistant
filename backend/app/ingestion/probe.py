import csv
import io
import subprocess
import tempfile
import time
from contextlib import closing
from pathlib import Path

import pdfplumber
import pypdfium2
from PIL import Image, ImageDraw, ImageOps


def pdf_alignment(path: Path, page_index: int, rectangle: list[float], output: Path) -> dict:
    """Compare a known PDF-space marker with pixels in the cropped, rotated preview."""
    with closing(pypdfium2.PdfDocument(path)) as doc, closing(doc[page_index]) as page:
        with closing(page.render(scale=2)) as bitmap:
            converter = bitmap.get_posconv(page)
            left, bottom, right, top = rectangle
            corners = [converter.to_bitmap(x, y) for x in (left, right) for y in (bottom, top)]
            x_coordinates, y_coordinates = zip(*corners)
            predicted = (min(x_coordinates), min(y_coordinates), max(x_coordinates), max(y_coordinates))
            image = bitmap.to_pil().convert("RGB")

    marker = Image.new("1", image.size)
    marker.putdata([255 if red > 170 and green < 80 and blue < 80 else 0 for red, green, blue in image.get_flattened_data()])
    actual = marker.getbbox()
    if actual is None:
        raise RuntimeError("Could not find the PDF reference marker")
    error = max(abs(found - expected) for found, expected in zip(actual, predicted))
    ImageDraw.Draw(image).rectangle(predicted, outline="blue", width=2)
    output.parent.mkdir(parents=True, exist_ok=True)
    image.save(output)
    with pdfplumber.open(path) as pdf:
        digital_text = pdf.pages[page_index].extract_text(layout=True)
    return {
        "page": page_index + 1,
        "max_alignment_error_px": error,
        "digital_text_present": bool(digital_text.strip()),
        "preview": str(output),
    }


def ocr_probe(image: Path, executable: str, tessdata_dir: Path | None = None, *, page_segmentation: int = 6) -> dict:
    command = [executable, str(image), "stdout", "-l", "kor+eng", "--psm", str(page_segmentation)]
    if tessdata_dir is not None:
        command.extend(("--tessdata-dir", str(tessdata_dir)))
    command.extend(("-c", "tessedit_create_tsv=1"))
    started = time.perf_counter()
    result = subprocess.run(command, capture_output=True, check=True, timeout=60)
    elapsed = round(time.perf_counter() - started, 3)
    rows = csv.DictReader(io.StringIO(result.stdout.decode("utf-8-sig")), delimiter="\t")
    if not rows.fieldnames or "text" not in rows.fieldnames:
        raise RuntimeError("Tesseract did not return TSV output")
    words = [row for row in rows if row["text"].strip()]
    return {
        "seconds": elapsed,
        "text": " ".join(word["text"] for word in words),
        "words": [
            {
                "text": word["text"],
                "box": [int(word[key]) for key in ("left", "top", "width", "height")],
                "confidence": float(word["conf"]),
                "line": [int(word[key]) for key in ("block_num", "par_num", "line_num")],
            }
            for word in words
        ],
    }


def scan_pdf_probe(pdf: Path, executable: str, tessdata_dir: Path | None = None) -> dict:
    with tempfile.TemporaryDirectory() as temporary, closing(pypdfium2.PdfDocument(pdf)) as document:
        path = Path(temporary) / "page.png"
        with closing(document[0]) as page, closing(page.render(scale=300 / 72)) as bitmap:
            grayscale = ImageOps.grayscale(bitmap.to_pil())
            grayscale.point(lambda pixel: 255 if pixel >= 180 else 0).save(path)
        return ocr_probe(path, executable, tessdata_dir)
