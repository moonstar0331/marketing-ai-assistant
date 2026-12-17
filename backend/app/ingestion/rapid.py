import logging
import os
from functools import lru_cache

from PIL import Image

from .text import chunks

LOGGER = logging.getLogger(__name__)
# The detector shrinks its input to about 2,000px on the long side, which erases small text in tall promo images.
TILE_HEIGHT = 1200
TILE_OVERLAP = 120
TILE_STEP = TILE_HEIGHT - TILE_OVERLAP
MAX_TILES = 16
MAX_WIDTH = 3000
SINGLE_PASS_LIMIT = 2000


@lru_cache(maxsize=1)
def _engine():
    """Korean PP-OCRv5 on onnxruntime, called with a PIL image. None when unavailable.

    The optional `ocr` extra may be missing, or the models may be impossible to load
    (first use downloads them), so every failure here must leave Tesseract usable.
    """
    if os.environ.get("APP_OCR_ENGINE", "auto").lower() == "tesseract":
        return None
    try:
        import numpy as np
        from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR

        engine = RapidOCR(params={"Rec.lang_type": LangRec.KOREAN, "Rec.ocr_version": OCRVersion.PPOCRV5,
                                  "Rec.model_type": ModelType.MOBILE})
    except Exception:
        LOGGER.warning("RapidOCR is unavailable; image OCR uses Tesseract", exc_info=True)
        return None
    return lambda image: engine(np.asarray(image.convert("RGB")))


def available() -> bool:
    return os.environ.get("APP_OCR_ENGINE", "auto").lower() != "tesseract" and _engine() is not None


def _read(image: Image.Image, page: int, top: int, height: int) -> list[dict]:
    width = image.width
    result = _engine()(image)
    if result.txts is None:
        return []
    blocks = []
    for points, value, score in zip(result.boxes, result.txts, result.scores):
        xs, ys = [point[0] for point in points], [point[1] + top for point in points]
        box = [max(0.0, float(min(xs)) / width), max(0.0, float(min(ys)) / height),
               min(1.0, float(max(xs)) / width), min(1.0, float(max(ys)) / height)]
        if box[2] <= box[0] or box[3] <= box[1]:
            continue
        confidence = float(score) * 100
        blocks.extend({
            "text": text, "method": "ocr", "locator": {"kind": "page", "page": page, "box": box},
            "confidence": confidence, "needs_review": confidence < 70,
        } for text in chunks(value))
    return blocks


def rapid_blocks(image: Image.Image, page: int) -> list[dict]:
    max_height = TILE_HEIGHT + (MAX_TILES - 1) * TILE_STEP
    if image.width > MAX_WIDTH or image.height > max_height:
        image = image.copy()
        image.thumbnail((MAX_WIDTH, max_height))
    width, height = image.size
    if height <= SINGLE_PASS_LIMIT:
        blocks = _read(image, page, 0, height)
    else:
        blocks = []
        for start in range(0, height - TILE_OVERLAP, TILE_STEP):
            end = min(height, start + TILE_HEIGHT)
            core_start = start + TILE_OVERLAP / 2 if start else 0
            core_end = end - TILE_OVERLAP / 2 if end < height else height
            for block in _read(image.crop((0, start, width, end)), page, start, height):
                _, top, _, bottom = block["locator"]["box"]
                if core_start <= (top + bottom) * height / 2 < core_end:
                    blocks.append(block)
    return sorted(blocks, key=lambda block: (block["locator"]["box"][1], block["locator"]["box"][0]))
