import json
import subprocess
import sys
from pathlib import Path

from .pages import image_blocks, pdf_blocks
from .text import read_docx, read_text, read_xlsx


def extract(path: Path, file_format: str, page: int) -> list[dict]:
    if file_format == "pdf":
        return pdf_blocks(path, page)
    if file_format in {"png", "jpeg"}:
        return image_blocks(path)
    if file_format == "docx":
        return read_docx(path)
    if file_format == "xlsx":
        return read_xlsx(path, page)
    return read_text(path, markdown=file_format == "markdown")


def main() -> None:
    path, file_format, unit = sys.argv[1:]
    try:
        result = {"blocks": extract(Path(path), file_format, int(unit))}
    except FileNotFoundError:
        result = {"error": "ocr_or_original_missing"}
    except subprocess.TimeoutExpired:
        result = {"error": "ocr_timeout"}
    except Exception:
        result = {"error": "extraction_failed"}
    print(json.dumps(result))


if __name__ == "__main__":
    main()
