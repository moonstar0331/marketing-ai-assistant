import tempfile
import unittest
from pathlib import Path
import os
from unittest.mock import patch

from PIL import Image, ImageDraw

from app.ingestion.pages import image_blocks


class LongImageOCRTests(unittest.TestCase):
    def setUp(self):
        # These cases cover the Tesseract path; RapidOCR is exercised in test_rapid_ocr.
        patcher = patch.dict(os.environ, {"APP_OCR_ENGINE": "tesseract"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_overlapping_tiles_keep_original_width_and_source_positions(self):
        # The marks on either side of the overlap midpoint appear in two scans each.
        marks = (1128, 1150, 3950)
        width, height = 900, 4050
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "leaflet.png"
            image = Image.new("L", (width, height), color=200)
            draw = ImageDraw.Draw(image)
            for y in marks:
                draw.line((40, y, 199, y), fill=0)
            image.save(path)
            sizes = []

            def probe(tile_path, *_args, page_segmentation):
                with Image.open(tile_path) as tile:
                    self.assertEqual(page_segmentation, 11)
                    self.assertEqual(tile.getpixel((0, 0)), 200)
                    sizes.append(tile.size)
                    lines = [y for y in range(tile.height) if tile.getpixel((40, y)) == 0]
                return {"words": [{"line": [1, 1, y], "text": "교재 특징", "box": [40, y, 160, 1], "confidence": 96}
                                  for y in lines]}

            with patch("app.ingestion.pages.ocr_probe", side_effect=probe):
                blocks = image_blocks(path)

        self.assertEqual(sizes, [(900, 1200), (900, 1200), (900, 1200), (900, 810)])
        self.assertEqual([round(block["locator"]["box"][1] * height) for block in blocks], list(marks))
        self.assertEqual([round(block["locator"]["box"][0] * width) for block in blocks], [40] * len(marks))

    def test_regular_image_uses_existing_document_ocr_settings(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "scan.png"
            Image.new("L", (300, 400), color=200).save(path)

            def probe(prepared_path, *_args, page_segmentation):
                with Image.open(prepared_path) as prepared:
                    self.assertEqual(prepared.size, (300, 400))
                    self.assertEqual(prepared.getpixel((0, 0)), 255)
                self.assertEqual(page_segmentation, 6)
                return {"words": []}

            with patch("app.ingestion.pages.ocr_probe", side_effect=probe) as recognize:
                self.assertEqual(image_blocks(path), [])
            recognize.assert_called_once()
