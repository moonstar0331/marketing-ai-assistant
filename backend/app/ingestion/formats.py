import math
import re
import threading
from contextlib import closing
from pathlib import Path
from typing import BinaryIO
from zipfile import BadZipFile, ZipFile

import pypdfium2
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from PIL import Image, ImageOps, UnidentifiedImageError

MAX_FILE_BYTES = 128 * 1024 * 1024
MAX_PDF_BYTES = 300 * 1024 * 1024
MAX_REQUEST_BYTES = 400 * 1024 * 1024
MAX_TEXT_BYTES = 2 * 1024 * 1024
MAX_OFFICE_UNCOMPRESSED_BYTES = 192 * 1024 * 1024
MAX_PAGES = 200
MAX_IMAGE_PIXELS = 20_000_000
MAX_RENDER_PIXELS = 12_000_000
PDF_LOCK = threading.Lock()
MAX_SHEETS = 30
MAX_SHEET_ROWS = 1000
MAX_SHEET_COLUMNS = 40
EXTENSIONS = {".pdf": "pdf", ".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg", ".docx": "docx", ".xlsx": "xlsx", ".md": "markdown", ".txt": "text"}


def filename_of(name: str) -> str:
    return re.sub(r"[\x00-\x1f\x7f]", "", name.replace("\\", "/").rsplit("/", 1)[-1]).strip()[:240]


def file_size_limit(file_format: str) -> int:
    if file_format == "pdf":
        return MAX_PDF_BYTES
    if file_format in {"text", "markdown"}:
        return MAX_TEXT_BYTES
    return MAX_FILE_BYTES


def text_content(stream: BinaryIO) -> str:
    content = stream.read(MAX_TEXT_BYTES + 1)
    if len(content) > MAX_TEXT_BYTES:
        raise ValueError("텍스트는 2MB까지 등록할 수 있습니다.")
    encoding = "utf-16" if content.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    try:
        text = content.decode(encoding)
    except UnicodeDecodeError as error:
        if encoding != "utf-8-sig":
            raise ValueError("텍스트 인코딩을 읽을 수 없습니다.") from error
        try:
            text = content.decode("cp949")
        except UnicodeDecodeError as fallback:
            raise ValueError("UTF-8, UTF-16 또는 CP949 텍스트를 등록해 주세요.") from fallback
    if not text.strip() or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", text):
        raise ValueError("비어 있거나 텍스트 형식이 아닌 자료입니다.")
    return text


def inspect(stream: BinaryIO, filename: str) -> tuple[str, int]:
    expected = EXTENSIONS.get(Path(filename).suffix.lower())
    if expected is None:
        raise ValueError("PDF, PNG, JPEG, DOCX, XLSX, Markdown 또는 TXT 파일을 선택해 주세요.")
    stream.seek(0, 2)
    size = stream.tell()
    stream.seek(0)
    limit = file_size_limit(expected)
    if size == 0:
        raise ValueError("빈 파일은 등록할 수 없습니다.")
    if size > limit:
        raise ValueError(f"파일당 최대 {limit // (1024 * 1024)}MiB까지 등록할 수 있습니다.")
    try:
        if expected == "pdf":
            if not stream.read(1024).lstrip().startswith(b"%PDF-"):
                raise ValueError("PDF 헤더를 읽을 수 없습니다.")
            stream.seek(0)
            with PDF_LOCK, closing(pypdfium2.PdfDocument(stream)) as document:
                count = len(document)
                if not 0 < count <= MAX_PAGES:
                    raise ValueError("PDF는 1~200페이지까지 등록할 수 있습니다.")
            return expected, count
        if expected in {"png", "jpeg"}:
            with Image.open(stream) as image:
                if image.format.lower() != expected or image.width * image.height > MAX_IMAGE_PIXELS:
                    raise ValueError("이미지 형식이 확장자와 다르거나 해상도 제한을 초과했습니다.")
                image.verify()
        elif expected in {"docx", "xlsx"}:
            with ZipFile(stream) as archive:
                entries = archive.infolist()
                names = {entry.filename for entry in entries}
                document = "word/document.xml" if expected == "docx" else "xl/workbook.xml"
                if not {"[Content_Types].xml", document} <= names or any(entry.flag_bits & 1 for entry in entries):
                    raise ValueError(f"읽을 수 있는 {expected.upper()} 파일을 선택해 주세요.")
                if len(entries) > 3000:
                    raise ValueError(f"{expected.upper()}의 내부 파일이 너무 많습니다.")
                if sum(entry.file_size for entry in entries) > MAX_OFFICE_UNCOMPRESSED_BYTES:
                    raise ValueError(f"{expected.upper()}의 압축 해제 크기는 최대 {MAX_OFFICE_UNCOMPRESSED_BYTES // (1024 * 1024)}MiB입니다.")
            if expected == "xlsx":
                stream.seek(0)
                with closing(load_workbook(stream, read_only=True, data_only=True, keep_links=False)) as book:
                    sheets = book.worksheets
                    if not 0 < len(sheets) <= MAX_SHEETS:
                        raise ValueError("XLSX는 1~30개 시트를 등록할 수 있습니다.")
                    if any((sheet.max_row or 0) > MAX_SHEET_ROWS or (sheet.max_column or 0) > MAX_SHEET_COLUMNS for sheet in sheets):
                        raise ValueError("XLSX의 각 시트는 1,000행, 40열까지 등록할 수 있습니다.")
                    return expected, len(sheets)
        else:
            text_content(stream)
    except (pypdfium2.PdfiumError, BadZipFile, InvalidFileException, KeyError, UnidentifiedImageError, Image.DecompressionBombError, OSError) as error:
        raise ValueError("파일을 열 수 없거나 암호가 걸려 있습니다.") from error
    finally:
        if not stream.closed:
            stream.seek(0)
    return expected, 1


def render_bitmap(page, scale: float):
    width, height = page.get_size()
    if not all(math.isfinite(value) and value > 0 for value in (width, height)):
        raise ValueError("PDF 페이지 크기가 올바르지 않습니다.")
    limit = min(math.sqrt(MAX_RENDER_PIXELS / (width * height)), 4096 / max(width, height))
    return page.render(scale=min(scale, limit))


def oriented_image(path: Path) -> Image.Image:
    with Image.open(path) as original:
        return ImageOps.exif_transpose(original).convert("RGB")
