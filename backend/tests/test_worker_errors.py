import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from app.ingestion import worker


def run_worker(path: Path) -> dict:
    output = io.StringIO()
    with patch("sys.argv", ["worker", str(path), "png", "1"]), redirect_stdout(output):
        worker.main()
    return json.loads(output.getvalue())


class WorkerErrorCodeTests(unittest.TestCase):
    def test_missing_ocr_program_is_not_reported_as_a_missing_original(self):
        with tempfile.TemporaryDirectory() as directory:
            original = Path(directory) / "scan.png"
            original.write_bytes(b"original")
            with patch.object(worker, "extract", side_effect=FileNotFoundError("tesseract")):
                self.assertEqual(run_worker(original), {"error": "ocr_engine_missing"})

    def test_missing_original_is_reported_as_such(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(worker, "extract", side_effect=FileNotFoundError("original")):
            self.assertEqual(run_worker(Path(directory) / "gone.png"), {"error": "original_missing"})

    def test_unstartable_tesseract_is_reported_without_mocking_extraction(self):
        from PIL import Image

        with tempfile.TemporaryDirectory() as directory:
            original = Path(directory) / "scan.png"
            Image.new("L", (40, 40), 255).save(original)
            settings = {"APP_OCR_ENGINE": "tesseract", "APP_TESSERACT": str(Path(directory) / "missing-tesseract.exe")}
            with patch.dict(os.environ, settings):
                self.assertEqual(run_worker(original), {"error": "ocr_engine_missing"})
