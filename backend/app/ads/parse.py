"""Parse advertising files (CSV or XLSX) and normalise rows. No database access."""
import csv
import io
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

MAX_ROWS = 50_000
MAX_CELL = 500
MAX_COLUMNS = 200
ENCODINGS = ("utf-8-sig", "cp949")
DELIMITERS = {",": "쉼표", ";": "세미콜론", "\t": "탭", "|": "세로선"}
METRICS = ("impressions", "clicks", "cost", "conversions", "revenue")
FIELDS = ("date", "start", "end", "creative", "channel", "account", "currency", "row_id", *METRICS)
SYNONYMS = {
    "date": ("날짜", "일자", "보고일", "date", "day", "reportingdate"),
    "start": ("시작일", "시작", "기간시작", "startdate", "start"),
    "end": ("종료일", "종료", "기간종료", "enddate", "end"),
    "creative": ("소재", "소재명", "광고소재", "creative", "creativename", "ad", "adname"),
    "channel": ("채널", "매체", "channel", "media", "source"),
    "account": ("광고계정", "광고계정ID", "adaccount", "adaccountid", "accountid"),
    "currency": ("통화", "currency"),
    # A media row ID is never guessed: export columns such as "Ad ID" name the ad, repeat every day and would merge days.
    "impressions": ("노출", "노출수", "impressions", "impr"),
    "clicks": ("클릭", "클릭수", "clicks"),
    "cost": ("광고비", "비용", "지출", "cost", "spend"),
    "conversions": ("전환", "전환수", "conversions", "conv"),
    "revenue": ("매출", "전환매출", "revenue", "sales"),
}
DATE_PATTERNS = (re.compile(r"^(\d{4})[-./](\d{1,2})[-./](\d{1,2})\.?$"), re.compile(r"^(\d{4})(\d{2})(\d{2})$"),
                 re.compile(r"^(\d{4})년\s*(\d{1,2})월\s*(\d{1,2})일$"))


class FileProblem(ValueError):
    """The file cannot be read with the chosen options."""


@dataclass
class Table:
    format: str
    encoding: str | None
    delimiter: str | None
    sheets: list[str]
    sheet: str | None
    header: list[str]
    rows: list[tuple[int, list[str]]]  # (1-based source row incl. header, cells)
    truncated: bool = False


@dataclass
class Parsed:
    source_row: int
    raw: dict[str, str]
    values: dict = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)


def _label(text: str) -> str:
    return re.sub(r"[\s_\-()]+", "", unicodedata.normalize("NFKC", text)).casefold()


def guess_mapping(header: list[str]) -> dict[str, int | None]:
    labels = [_label(name) for name in header]
    mapping: dict[str, int | None] = dict.fromkeys(FIELDS)
    for key, names in SYNONYMS.items():
        for name in names:
            if _label(name) in labels:
                mapping[key] = labels.index(_label(name))
                break
    if mapping["start"] is not None and mapping["end"] is not None:
        mapping["date"] = None
    return mapping


def _cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat() if value.time() == datetime.min.time() else value.isoformat(sep=" ")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()[:MAX_CELL]


def detect_encoding(data: bytes) -> str:
    for encoding in ENCODINGS:
        try:
            data.decode(encoding)
            return encoding
        except UnicodeDecodeError:
            continue
    raise FileProblem("UTF-8 또는 CP949로 읽을 수 없는 파일입니다. 파일을 CSV(UTF-8)로 다시 저장해 주세요.")


def detect_delimiter(text: str) -> str:
    sample = "\n".join(text.splitlines()[:20])
    try:
        return csv.Sniffer().sniff(sample, delimiters="".join(DELIMITERS)).delimiter
    except csv.Error:
        header = text.splitlines()[0] if text.strip() else ""
        return max(DELIMITERS, key=header.count) if any(char in header for char in DELIMITERS) else ","


def read_table(path: Path, filename: str, *, sheet: str | None = None, encoding: str | None = None, delimiter: str | None = None) -> Table:
    suffix = Path(filename).suffix.lower()
    if suffix == ".xlsx":
        return _read_xlsx(path, sheet)
    if suffix not in {".csv", ".txt", ".tsv"}:
        raise FileProblem("CSV 또는 XLSX 파일만 가져올 수 있습니다.")
    return _read_csv(path, encoding, delimiter)


def _read_csv(path: Path, encoding: str | None, delimiter: str | None) -> Table:
    data = path.read_bytes()
    if encoding is not None and encoding not in ENCODINGS:
        raise FileProblem("지원하지 않는 인코딩입니다.")
    encoding = encoding or detect_encoding(data)
    if delimiter is not None and delimiter not in DELIMITERS:
        raise FileProblem("지원하지 않는 구분자입니다.")
    try:
        text = data.decode(encoding)
    except UnicodeDecodeError as error:
        raise FileProblem(f"{encoding}로 읽을 수 없습니다. 다른 인코딩을 선택해 주세요.") from error
    delimiter = delimiter or detect_delimiter(text)
    records: list[tuple[int, list[str]]] = []
    truncated = False
    try:
        for number, record in enumerate(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter), 1):
            if any(cell.strip() for cell in record):
                if len(records) > MAX_ROWS:
                    truncated = True
                    break
                records.append((number, [cell.strip()[:MAX_CELL] for cell in record[:MAX_COLUMNS]]))
    except csv.Error as error:
        raise FileProblem("CSV 형식을 해석하지 못했습니다. 구분자를 확인해 주세요.") from error
    return _table("csv", encoding, delimiter, [], None, records, truncated)


def _read_xlsx(path: Path, sheet: str | None) -> Table:
    from openpyxl import load_workbook

    try:
        # Stored originals are named by hash, so open a file object: openpyxl rejects paths without an .xlsx suffix.
        source = path.open("rb")
    except OSError as error:
        raise FileProblem("광고 파일을 읽을 수 없습니다.") from error
    try:
        workbook = load_workbook(source, read_only=True, data_only=True)
    except Exception as error:  # zipfile.BadZipFile, InvalidFileException and malformed XML raise assorted types
        source.close()
        raise FileProblem("XLSX 파일을 열 수 없습니다. 파일이 손상되었거나 암호가 걸려 있는지 확인해 주세요.") from error
    try:
        names = [item.title for item in workbook.worksheets]
        if not names:
            raise FileProblem("시트가 없는 XLSX 파일입니다.")
        chosen = sheet or names[0]
        if chosen not in names:
            raise FileProblem("선택한 시트를 찾을 수 없습니다.")
        records: list[tuple[int, list[str]]] = []
        truncated = False
        for number, row in enumerate(workbook[chosen].iter_rows(values_only=True, max_col=MAX_COLUMNS), 1):
            cells = [_cell(value) for value in row]
            if any(cells):
                if len(records) > MAX_ROWS:
                    truncated = True
                    break
                records.append((number, cells))
        return _table("xlsx", None, None, names, chosen, records, truncated)
    finally:
        workbook.close()
        source.close()


def _table(kind, encoding, delimiter, sheets, sheet, records, truncated) -> Table:
    if not records:
        raise FileProblem("읽을 수 있는 행이 없습니다.")
    (_, header), rows = records[0], records[1:]
    width = len(header)
    while width and not header[width - 1]:
        width -= 1
    header = [name or f"열 {index + 1}" for index, name in enumerate(header[:width])]
    seen: dict[str, int] = {}
    for index, name in enumerate(header):  # duplicate names would collapse in the raw-row record
        seen[name] = seen.get(name, 0) + 1
        if seen[name] > 1:
            header[index] = f"{name} ({seen[name]})"
    return Table(kind, encoding, delimiter, sheets, sheet, header, [(n, cells[:width] + [""] * (width - len(cells))) for n, cells in rows], truncated)


def parse_date(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).strip()
    for pattern in DATE_PATTERNS:
        match = pattern.match(text)
        if match:
            try:
                return date(*(int(part) for part in match.groups())).isoformat()
            except ValueError:
                break
    if re.match(r"^\d{4}-\d{2}-\d{2}[ T]00:00:00$", text):
        return text[:10]
    raise ValueError(f"날짜 형식을 읽을 수 없습니다 — {text[:30]}")


def parse_number(text: str, label: str, *, integer: bool = False) -> Decimal | None:
    cleaned = re.sub(r"[,\s원₩$]", "", unicodedata.normalize("NFKC", text))
    if cleaned in {"", "-", "N/A", "n/a", "NA", "null", "None"}:
        return None
    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        raise ValueError(f"{label} 값이 숫자가 아닙니다 — {text[:30]}") from None
    if not value.is_finite() or value < 0:
        raise ValueError(f"{label} 값은 0 이상의 숫자여야 합니다 — {text[:30]}")
    if integer and value != value.to_integral_value():
        raise ValueError(f"{label} 값은 정수여야 합니다 — {text[:30]}")
    return value


LABELS = {"impressions": "노출", "clicks": "클릭", "cost": "광고비", "conversions": "전환", "revenue": "매출"}


def normalise(table: Table, mapping: dict[str, int | None], profile: dict) -> list[Parsed]:
    """Convert raw rows to typed values. Row-level problems are recorded, never raised."""
    grain = profile["grain"]
    parsed = []
    for number, cells in table.rows:
        item = Parsed(number, {name: cells[index] for index, name in enumerate(table.header)})

        def pick(key: str) -> str:
            index = mapping.get(key)
            return cells[index] if index is not None and index < len(cells) else ""

        values = item.values
        try:
            if grain == "daily":
                values["start"] = values["end"] = parse_date(pick("date"))
            else:
                values["start"], values["end"] = parse_date(pick("start")), parse_date(pick("end"))
                if values["start"] > values["end"]:
                    item.errors.append("시작일이 종료일보다 늦습니다.")
        except ValueError as error:
            item.errors.append(str(error))
        creative = unicodedata.normalize("NFKC", pick("creative") or profile.get("creative") or "").strip()
        if not creative:
            item.errors.append("소재가 비어 있습니다.")
        values["creative"] = creative
        values["channel"] = unicodedata.normalize("NFKC", pick("channel") or profile.get("channel") or "").strip()
        values["account"] = unicodedata.normalize("NFKC", pick("account") or profile.get("account") or "").strip()
        currency = (pick("currency") or profile.get("currency") or "").strip().upper()
        if not re.fullmatch(r"[A-Z]{3}", currency):
            item.errors.append(f"통화 코드를 확인해 주세요 — {currency[:10] or '비어 있음'}")
        values["currency"] = currency
        values["row_id"] = pick("row_id").strip()[:200] or None
        for key in METRICS:
            try:
                values[key] = parse_number(pick(key), LABELS[key], integer=key in {"impressions", "clicks"})
            except ValueError as error:
                values[key] = None
                item.errors.append(str(error))
        if not item.errors and values["clicks"] is not None and values["impressions"] is not None and values["clicks"] > values["impressions"]:
            item.errors.append("클릭이 노출보다 많습니다.")
        parsed.append(item)
    return parsed
