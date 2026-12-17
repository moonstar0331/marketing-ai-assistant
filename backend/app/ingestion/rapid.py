import os
import threading
from functools import lru_cache

from PIL import Image

from .text import chunks

_LOCK = threading.Lock()
# The detector shrinks its input to about 2,000px on the long side, which erases small text in tall promo images.
TILE_HEIGHT = 1200
TILE_OVERLAP = 120
SINGLE_PASS_LIMIT = 2000


@lru_cache(maxsize=1)
def _engine():
    """Korean PP-OCRv5 on onnxruntime. None when the optional `ocr` extra is not installed."""
    try:
        from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR
    except ImportError:
        return None
    return RapidOCR(params={"Rec.lang_type": LangRec.KOREAN, "Rec.ocr_version": OCRVersion.PPOCRV5,
                            "Rec.model_type": ModelType.MOBILE})


def available() -> bool:
    return os.environ.get("APP_OCR_ENGINE", "auto").lower() != "tesseract" and _engine() is not None


def _read(image: Image.Image, page: int, top: int, height: int) -> list[dict]:
    import numpy as np

    width = image.width
    with _LOCK:
        result = _engine()(np.asarray(image.convert("RGB")))
    if result.txts is None:
        return []
    blocks = []
    for points, value, score in zip(result.boxes, result.txts, result.scores):
        xs, ys = points[:, 0], points[:, 1] + top
        box = [max(0.0, float(xs.min()) / width), max(0.0, float(ys.min()) / height),
               min(1.0, float(xs.max()) / width), min(1.0, float(ys.max()) / height)]
        if box[2] <= box[0] or box[3] <= box[1]:
            continue
        confidence = float(score) * 100
        blocks.extend({
            "text": text, "method": "ocr", "locator": {"kind": "page", "page": page, "box": box},
            "confidence": confidence, "needs_review": confidence < 70,
        } for text in chunks(value))
    return blocks


def rapid_blocks(image: Image.Image, page: int) -> list[dict]:
    width, height = image.size
    if height <= SINGLE_PASS_LIMIT:
        blocks = _read(image, page, 0, height)
    else:
        blocks = []
        step = TILE_HEIGHT - TILE_OVERLAP
        for start in range(0, height - TILE_OVERLAP, step):
            end = min(height, start + TILE_HEIGHT)
            core_start = start + TILE_OVERLAP / 2 if start else 0
            core_end = end - TILE_OVERLAP / 2 if end < height else height
            for block in _read(image.crop((0, start, width, end)), page, start, height):
                _, top, _, bottom = block["locator"]["box"]
                if core_start <= (top + bottom) * height / 2 < core_end:
                    blocks.append(block)
    return sorted(blocks, key=lambda block: (block["locator"]["box"][1], block["locator"]["box"][0]))
