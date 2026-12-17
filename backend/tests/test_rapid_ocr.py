import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

from app.ingestion import rapid
from app.ingestion.pages import image_blocks
from PIL import Image


def _result(*items):
    """items: (text, score, (x0, y0, x1, y1)) in the coordinates of the image handed to the engine."""
    return SimpleNamespace(
        boxes=[[[x0, y0], [x1, y0], [x1, y1], [x0, y1]] for _, _, (x0, y0, x1, y1) in items],
        txts=tuple(text for text, _, _ in items), scores=tuple(score for _, score, _ in items))


class RapidOCRTests(unittest.TestCase):
    def setUp(self):
        rapid._engine.cache_clear()
        self.addCleanup(rapid._engine.cache_clear)
        environment = patch.dict(os.environ, {"APP_OCR_ENGINE": "auto"})
        environment.start()
        self.addCleanup(environment.stop)
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "cover.png"
        Image.new("RGB", (400, 200), "white").save(self.path)

    def test_blocks_use_normalised_boxes_and_percent_confidence(self):
        engine = lambda _image: _result(("하단 문구", 0.5, (40, 150, 200, 180)), ("교재명", 0.98, (20, 20, 220, 60)))
        with patch.object(rapid, "_engine", return_value=engine):
            blocks = image_blocks(self.path)

        self.assertEqual([block["text"] for block in blocks], ["교재명", "하단 문구"])
        self.assertEqual(blocks[0]["locator"], {"kind": "page", "page": 1, "box": [0.05, 0.1, 0.55, 0.3]})
        self.assertEqual([block["needs_review"] for block in blocks], [False, True])
        self.assertAlmostEqual(blocks[0]["confidence"], 98)

    def test_tall_image_is_tiled_and_each_line_in_an_overlap_is_kept_once(self):
        height = 2500  # tiles start at 0, 1080 and 2160; the first overlap is 1080-1200
        calls = []

        def engine(tile):
            calls.append(tile.size)
            return {
                1: _result(("겹침 문구", 0.99, (10, 50, 300, 70))),     # absolute 1130-1150
                0: _result(("겹침 문구", 0.99, (10, 1130, 300, 1150))),  # the same line, seen by the first tile
                2: _result(("마지막 문구", 0.99, (10, 100, 300, 120))),  # absolute 2260-2280
            }[len(calls) - 1]

        with patch.object(rapid, "_engine", return_value=engine):
            blocks = rapid.rapid_blocks(Image.new("RGB", (400, height), "white"), 1)

        self.assertEqual(calls, [(400, 1200), (400, 1200), (400, 340)])
        self.assertEqual([block["text"] for block in blocks], ["겹침 문구", "마지막 문구"])
        self.assertAlmostEqual(blocks[0]["locator"]["box"][1], 1130 / height)
        self.assertAlmostEqual(blocks[1]["locator"]["box"][1], 2260 / height)

    def test_very_tall_image_is_capped_at_sixteen_tiles(self):
        calls = []
        with patch.object(rapid, "_engine", return_value=lambda tile: calls.append(tile.size) or _result()):
            rapid.rapid_blocks(Image.new("L", (400, 40000), "white"), 1)
        self.assertEqual(len(calls), rapid.MAX_TILES)

    def test_missing_engine_or_engine_failure_falls_back_to_tesseract(self):
        calls = []
        with patch("app.ingestion.pages.ocr_probe", side_effect=lambda *a, **k: calls.append(1) or {"words": []}):
            with patch.object(rapid, "_engine", return_value=None):
                self.assertEqual(image_blocks(self.path), [])
            with patch.object(rapid, "_engine", return_value=lambda _image: 1 / 0):
                self.assertEqual(image_blocks(self.path), [])
        self.assertEqual(len(calls), 2)

    def test_engine_that_cannot_be_built_falls_back_to_tesseract(self):
        broken = ModuleType("rapidocr")
        broken.LangRec = broken.ModelType = broken.OCRVersion = SimpleNamespace(KOREAN=1, MOBILE=1, PPOCRV5=1)

        def refuse(**_kwargs):
            raise OSError("model download failed")

        broken.RapidOCR = refuse
        calls = []
        with patch.dict(sys.modules, {"rapidocr": broken}), \
                patch("app.ingestion.pages.ocr_probe", side_effect=lambda *a, **k: calls.append(1) or {"words": []}):
            self.assertIsNone(rapid._engine())
            self.assertEqual(image_blocks(self.path), [])
        self.assertEqual(len(calls), 1)

    def test_tesseract_can_be_forced(self):
        with patch.dict(os.environ, {"APP_OCR_ENGINE": "tesseract"}):
            self.assertFalse(rapid.available())
