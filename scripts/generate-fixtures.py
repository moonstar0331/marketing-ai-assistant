import argparse
import csv
import io
import shutil
from pathlib import Path

from docx import Document
from openpyxl import Workbook
from PIL import Image, ImageDraw, ImageFont


def pdf_stream(content: bytes, metadata: bytes = b"") -> bytes:
    return f"<< /Length {len(content)} ".encode() + metadata + b" >>\nstream\n" + content + b"\nendstream"


def write_pdf(path: Path, content: bytes, scan: Image.Image | None = None, rotated: bool = False) -> None:
    resources = b"/Font << /F1 4 0 R >>"
    attributes = b"/Rotate 90 /CropBox [65 35 575 385]" if rotated else b""
    if scan is not None:
        resources += b" /XObject << /Scan 6 0 R >>"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 640 420] /Contents 5 0 R /Resources << "
        + resources + b" >> " + attributes + b" >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        pdf_stream(content),
    ]
    if scan is not None:
        jpeg = io.BytesIO()
        scan.save(jpeg, format="JPEG", quality=94)
        metadata = (
            f"/Type /XObject /Subtype /Image /Width {scan.width} /Height {scan.height} "
            "/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode"
        ).encode()
        objects.append(pdf_stream(jpeg.getvalue(), metadata))

    pdf = bytearray(b"%PDF-1.4\n%\xff\xff\xff\xff\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(f"{number} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        pdf.extend(f"{offset:010} 00000 n \n".encode())
    pdf.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    path.write_bytes(pdf)


def write_documents(output: Path, font_path: Path) -> None:
    scan = Image.new("RGB", (1500, 525), "white")
    font = ImageFont.truetype(str(font_path), 76)
    drawing = ImageDraw.Draw(scan)
    for index, line in enumerate(("한걸음 수학", "ISBN 978-89-0000-000-0", "수록 문항  120  개", "출시일 2026-01-15")):
        drawing.text((60, 20 + 120 * index), line, fill="black", font=font)
    scan.save(output / "scan.png")
    scan.save(output / "scan.jpg", quality=94)
    digital = b"BT /F1 22 Tf 240 350 Td (2026 practice: 120 items) Tj ET"
    write_pdf(output / "text-reference.pdf", digital)
    grid = b"0 0 0 RG 1 w 60 250 320 90 re S 220 250 m 220 340 l S 60 295 m 380 295 l S\n"
    labels = b"BT /F1 18 Tf 72 314 Td (Item) Tj 160 0 Td (Value) Tj -160 -46 Td (Problems) Tj 160 0 Td (120) Tj ET"
    write_pdf(output / "table-reference.pdf", grid + labels)
    write_pdf(output / "scan-only.pdf", b"q 590 0 0 206 25 110 cm /Scan Do Q", scan)
    write_pdf(
        output / "mixed-rotation-crop.pdf",
        digital + b"\nq 1 0 0 rg 165 350 60 25 re f Q\nq 465 0 0 163 75 125 cm /Scan Do Q",
        scan,
        rotated=True,
    )
    for filename, edition, count in (
        ("edition-2025.docx", "2025년판", 100),
        ("edition-2026-editorial.docx", "2026년판 편집부", 120),
        ("edition-2026-sales.docx", "2026년판 영업부", 125),
    ):
        document = Document()
        document.add_heading(f"한걸음 수학 {edition}", level=1)
        document.add_paragraph("가상 테스트 교재이며 실제 출판 자료가 아닙니다.")
        document.add_heading("교재 정보", level=2)
        table = document.add_table(rows=0, cols=2)
        for label, value in (("대상", "초등학교 4학년"), ("교육과정", "2022 개정 교육과정"), ("수록 문항", f"{count}개")):
            cells = table.add_row().cells
            cells[0].text, cells[1].text = label, value
        document.add_paragraph("개념 설명을 읽고 연습 문제를 풉니다.", style="List Bullet")
        document.save(output / filename)
    (output / "marketing-notes.md").write_text("# 기존 홍보 문구\n\n한걸음 수학, 하루 한 개념씩.\n", encoding="utf-8")
    (output / "plain-notes.txt").write_text("한걸음 수학\n초등학교 4학년\n", encoding="utf-8")


def write_ads(output: Path) -> None:
    columns = ["날짜", "소재", "노출", "클릭", "광고비", "전환", "매출", "통화"]
    rows = [
        ("2026-11-02", "BANNER-A", 1000, 50, 10000, 5, 30000, "KRW"),
        ("2026-11-03", "BANNER-A", 2000, 80, 20000, 8, 60000, "KRW"),
        ("2026-11-03", "BANNER-B", 0, 0, 0, 0, 0, "KRW"),
        ("2026-11-03", "BANNER-C", 500, 0, None, None, None, "KRW"),
    ]
    revised = ("2026-11-03", "BANNER-A", 2000, 90, 22000, 9, 63000, "KRW")
    for filename, encoding, values in (
        ("advertising.csv", "utf-8-sig", rows),
        ("advertising-cp949.csv", "cp949", rows),
        ("advertising-updated.csv", "utf-8-sig", [rows[0], revised, *rows[2:]]),
    ):
        with (output / filename).open("w", encoding=encoding, newline="") as destination:
            writer = csv.writer(destination)
            writer.writerow(columns)
            writer.writerows(values)
    shutil.copyfile(output / "advertising.csv", output / "advertising-duplicate.csv")

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "일자별"
    sheet.append(columns)
    for row in rows:
        sheet.append(row)
    period = workbook.create_sheet("기간 집계")
    period.append(["시작일", "종료일", *columns[1:]])
    period.append(["2026-11-02", "2026-11-03", "BANNER-A", 3000, 130, 30000, 13, 90000, "KRW"])
    workbook.save(output / "advertising.xlsx")


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Generate synthetic validation fixtures")
    parser.add_argument("--output", type=Path, default=root / "fixtures" / "generated")
    parser.add_argument("--font", type=Path, default=Path("C:/Windows/Fonts/malgun.ttf"))
    args = parser.parse_args()
    if not args.font.is_file():
        parser.error("Provide a Korean font path with --font")
    args.output.mkdir(parents=True, exist_ok=True)
    write_documents(args.output, args.font)
    write_ads(args.output)
    shutil.copyfile(root / "fixtures" / "expected.json", args.output / "expected.json")
    print(args.output)


if __name__ == "__main__":
    main()
