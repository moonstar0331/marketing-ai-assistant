"""Synthetic advertising files for the virtual-textbook demo. Mirrors scripts/generate-fixtures.py."""
import csv
import io

from openpyxl import Workbook

COLUMNS = ["날짜", "소재", "노출", "클릭", "광고비", "전환", "매출", "통화"]
ROWS = [
    ("2026-11-02", "BANNER-A", 1000, 50, 10000, 5, 30000, "KRW"),
    ("2026-11-03", "BANNER-A", 2000, 80, 20000, 8, 60000, "KRW"),
    ("2026-11-03", "BANNER-B", 0, 0, 0, 0, 0, "KRW"),
    ("2026-11-03", "BANNER-C", 500, 0, None, None, None, "KRW"),
]
REVISED = ("2026-11-03", "BANNER-A", 2000, 90, 22000, 9, 63000, "KRW")
SAMPLES = {
    "advertising.csv": "일별 CSV (UTF-8)",
    "advertising-cp949.csv": "일별 CSV (CP949) — 같은 성과, 다른 인코딩",
    "advertising-duplicate.csv": "일별 CSV 재등록 — 중복 확인용",
    "advertising-updated.csv": "일별 CSV 수정본 — 11-03 BANNER-A 수정",
    "advertising.xlsx": "XLSX (일자별·기간 집계 시트) — 겹침 확인용",
}


def _csv(values, encoding: str) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(COLUMNS)
    writer.writerows(values)
    return buffer.getvalue().encode(encoding)


def _xlsx() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "일자별"
    sheet.append(COLUMNS)
    for row in ROWS:
        sheet.append(row)
    period = workbook.create_sheet("기간 집계")
    period.append(["시작일", "종료일", *COLUMNS[1:]])
    period.append(["2026-11-02", "2026-11-03", "BANNER-A", 3000, 130, 30000, 13, 90000, "KRW"])
    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()


def sample_bytes(name: str) -> bytes:
    if name == "advertising.csv" or name == "advertising-duplicate.csv":
        return _csv(ROWS, "utf-8-sig")
    if name == "advertising-cp949.csv":
        return _csv(ROWS, "cp949")
    if name == "advertising-updated.csv":
        return _csv([ROWS[0], REVISED, *ROWS[2:]], "utf-8-sig")
    if name == "advertising.xlsx":
        return _xlsx()
    raise KeyError(name)
