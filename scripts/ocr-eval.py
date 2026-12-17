"""Repeatable OCR check against the app's own pipeline.

Run from the repo root with the backend dependencies installed:
    python scripts/ocr-eval.py

Tesseract comes from APP_TESSERACT / APP_TESSDATA_DIR, defaulting to tmp/runtime.
Two measures:
  * long promo images: how many known phrases appear (phrase hits)
  * PDF pages that carry a text layer: OCR of the rendered page vs. that text (similarity, 0-1)
Add cases to PHRASES to extend the set.
"""
import difflib
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("APP_TESSERACT", str(ROOT / "tmp/runtime/tesseract/tesseract.exe"))
os.environ.setdefault("APP_TESSDATA_DIR", str(ROOT / "tmp/runtime/tessdata"))

import pdfplumber
import pypdfium2
from app.ingestion.pages import _page_ocr, image_blocks

# Phrases read by eye from each image, keyed by file name.
PHRASES = {
    "본수능N제 통합과학(w700)": ["실전 모의고사 20회", "2028 첫 통합형 수능 대비", "실전 17회 고난도 3회", "통합과학", "500제", "수능 탐구영역"],
    "워마 중등BASIC": ["워드마스터", "중등 BASIC", "2022 개정 주요 중등 교과서", "중등 기본 어휘 1,000개", "25단어 40일"],
    "필국어-중등심화_940": ["내신부터 수능까지", "필 국어 어휘", "중등 심화", "75종 완벽 분석", "중3 고1 교과서"],
}


def compact(value: str) -> str:
    return re.sub(r"[^\w]", "", value.casefold())


def similarity(a: str, b: str) -> float:
    a, b = compact(a), compact(b)
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() if a and b else 0.0


def evaluate_images() -> None:
    total = found = 0
    for path in sorted((ROOT / "sample").glob("**/*.jpg")):
        phrases = next((v for k, v in PHRASES.items() if compact(k) in compact(path.stem)), None)
        if phrases is None:
            continue
        started = time.perf_counter()
        text = compact(" ".join(block["text"] for block in image_blocks(path)))
        hits = sum(compact(phrase) in text for phrase in phrases)
        total, found = total + len(phrases), found + hits
        print(f"image  {path.name:40s} {hits}/{len(phrases)}  {time.perf_counter() - started:5.1f}s")
    print(f"image  total {found}/{total}")


def evaluate_pdfs() -> None:
    scores = []
    paths = sorted((ROOT / "sample").glob("**/*.pdf")) + sorted((ROOT / "fixtures/generated").glob("*-reference.pdf"))
    for path in paths:
        with pdfplumber.open(path) as pdf:
            texts = [(page.extract_text() or "") for page in pdf.pages[:2]]
        for index, truth in enumerate(texts):
            if len(compact(truth)) <= 80:
                continue
            document = pypdfium2.PdfDocument(path)
            try:
                image = document[index].render(scale=300 / 72).to_pil()
            finally:
                document.close()
            started = time.perf_counter()
            text = " ".join(block["text"] for block in _page_ocr(image, index + 1, 0))
            scores.append(similarity(text, truth))
            print(f"pdf    {path.name[:40]:40s} p{index + 1} {scores[-1]:.3f}  {time.perf_counter() - started:5.1f}s")
    if scores:
        print(f"pdf    mean {sum(scores) / len(scores):.3f} over {len(scores)} pages")


if __name__ == "__main__":
    evaluate_images()
    evaluate_pdfs()
