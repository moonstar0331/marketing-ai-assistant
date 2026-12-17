import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from app.ingestion import rapid
from app.ingestion.pages import image_blocks
from PIL import Image


def _result(*items):
    return SimpleNamespace(
        boxes=np.array([[[x0, y0], [x1, y0], [x1, y1], [x0, y1]] for _, _, (x0, y0, x1, y1) in items], dtype=float),
        txts=tuple(text for text, _, _ in items), scores=tuple(score for _, score, _ in items))


class RapidOCRTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "cover.png"
        Image.new("RGB", (400, 200), "white").save(self.path)

    def test_blocks_use_normalised_boxes_and_percent_confidence(self):
        engine = lambda _array: _result(("하단 문구", 0.5, (40, 150, 200, 180)), ("교재명", 0.98, (20, 20, 220, 60)))
        with patch.dict(os.environ, {"APP_OCR_ENGINE": "auto"}), patch.object(rapid, "_engine", return_value=engine):
            blocks = image_blocks(self.path)

        self.assertEqual([block["text"] for block in blocks], ["교재명", "하단 문구"])
        self.assertEqual(blocks[0]["locator"], {"kind": "page", "page": 1, "box": [0.05, 0.1, 0.55, 0.3]})
        self.assertEqual([block["needs_review"] for block in blocks], [False, True])
        self.assertAlmostEqual(blocks[0]["confidence"], 98)

    def test_missing_extra_or_engine_failure_falls_back_to_tesseract(self):
        calls = []
        with patch.dict(os.environ, {"APP_OCR_ENGINE": "auto"}), \
                patch("app.ingestion.pages.ocr_probe", side_effect=lambda *a, **k: calls.append(1) or {"words": []}):
            with patch.object(rapid, "_engine", return_value=None):
                self.assertEqual(image_blocks(self.path), [])
            with patch.object(rapid, "_engine", return_value=lambda _array: 1 / 0):
                self.assertEqual(image_blocks(self.path), [])
        self.assertEqual(len(calls), 2)

    def test_tesseract_can_be_forced(self):
        with patch.dict(os.environ, {"APP_OCR_ENGINE": "tesseract"}), patch.object(rapid, "_engine") as engine:
            self.assertFalse(rapid.available())
        engine.assert_not_called()
