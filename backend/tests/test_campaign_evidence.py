import asyncio
import io
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import pypdfium2
from docx import Document
from fastapi.testclient import TestClient
from PIL import Image

from app.api.sessions import Sessions
from app.config import Settings
from app.db.database import SCHEMA_VERSION, connection
from app.db.workspace import Workspace
from app.ingestion.text import read_docx
from app.ingestion.worker import extract
from app.main import create_app
from app.services.search import Search

ORIGIN = "http://127.0.0.1:8765"


async def sample_vectors(texts: list[str]) -> list[list[float]]:
    return [[1.0, 0.0] if "교육과정" in text or "학습 내용" in text else [0.0, 1.0] for text in texts]


class CampaignEvidenceTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.workspace = Workspace(directory / "data")
        self.fixture_dir = directory
        self.failing = set()

        async def extract_fixture(path, file_format, unit):
            if file_format == "pdf":
                if unit in self.failing:
                    return {"error": "test_error"}
                return {"blocks": [{"text": f"교재 {unit}쪽", "method": "pdf", "locator": {"kind": "page", "page": int(unit)}}]}
            return {"blocks": extract(path, file_format, int(unit))}

        settings = Settings(ORIGIN, self.workspace.directory, directory, "http://127.0.0.1:1", "gen", "old-model")
        app = create_app(settings, embedding_provider=sample_vectors, extractor=extract_fixture)
        self.client = self.enterContext(TestClient(app, base_url=ORIGIN))
        self.assertEqual(self.client.get("/api/campaigns").status_code, 401)
        ticket = Sessions(self.workspace.database).issue_ticket()
        session = self.client.post("/api/session", json={"ticket": ticket}, headers={"Origin": ORIGIN})
        self.headers = {"Origin": ORIGIN, "X-CSRF-Token": session.json()["csrfToken"]}

    def campaign(self, label, title):
        result = self.client.post("/api/campaigns", headers=self.headers, json={
            "book_title": "한걸음 수학", "edition": label, "title": title, "release_date": "2026-01-15",
            "notes": "편집부 확인", "deadline": "2026-02-01",
        })
        self.assertEqual(result.status_code, 201, result.text)
        return f"/api/campaigns/{result.json()['id']}"

    def wait_for_version(self, campaign, version_id, status="completed"):
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            versions = [v for entry in self.client.get(campaign + "/documents").json() for v in entry["versions"]]
            version = next(item for item in versions if item["id"] == version_id)
            if version["status"] == status:
                return version
            time.sleep(.06)
        self.fail(f"Expected {status} version, last state: {version['status']}")

    def put_text(self, campaign, text, document_id=None):
        response = self.client.post(campaign + "/documents/text", headers=self.headers, json={
            "title": "교재 소개", "text": text, "document_id": document_id,
        })
        self.assertEqual(response.status_code, 201, response.text)
        return self.wait_for_version(campaign, response.json()["version"]["id"])

    def search(self, campaign, text, **parameters):
        result = self.client.get(campaign + "/search", params={"q": text, "semantic": False, **parameters})
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()

    def approve(self, campaign, version, activate=False):
        result = self.client.patch(f"{campaign}/versions/{version['id']}", headers=self.headers, json={
            "approved": True, "activate": activate,
        })
        self.assertEqual(result.status_code, 200, result.text)

    def test_reference_upload_limits_apply_to_quick_and_campaign(self):
        campaign = self.campaign("초판", "자료 용량")
        image = io.BytesIO()
        Image.new("RGB", (12, 12), "white").save(image, format="PNG")
        files = {"files": ("교재 표지.png", image.getvalue())}

        for url in ("/api/quick", campaign + "/documents"):
            with self.subTest(url=url):
                with patch("app.main.MAX_REQUEST_BYTES", 1024 * 1024):
                    too_large = self.client.post(
                        url, headers={**self.headers, "Content-Length": str(1024 * 1024 + 1)}, content=b"",
                    )
                    self.assertEqual(too_large.status_code, 413)
                    self.assertIn("1MiB", too_large.json()["detail"])
                with patch("app.ingestion.formats.MAX_FILE_BYTES", len(image.getvalue()) - 1):
                    rejected = self.client.post(url, headers=self.headers, files=files)
                    self.assertEqual(rejected.status_code, 200, rejected.text)
                    reply = rejected.json()
                    outcome = reply["outcomes"][0] if isinstance(reply, dict) else reply[0]
                    self.assertIn("파일당 최대", outcome["error"])
                with patch("app.ingestion.formats.MAX_FILE_BYTES", len(image.getvalue())):
                    accepted = self.client.post(url, headers=self.headers, files=files)
                    self.assertEqual(accepted.status_code, 200, accepted.text)
                    reply = accepted.json()
                    outcome = reply["outcomes"][0] if isinstance(reply, dict) else reply[0]
                    self.assertIn("version", outcome)

    def test_campaign_and_approval_version_scope_and_original_revision(self):
        reference = self.campaign("2025년판", "구판")
        current = self.campaign("2026년판", "신판")
        denied = self.client.post(current + "/open", headers={"Origin": ORIGIN})
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(self.client.post(current + "/open", headers=self.headers).status_code, 204)
        self.assertEqual(self.client.get("/api/campaigns").json()[0]["title"], "신판")
        old = self.put_text(reference, "구판 수학의 교육과정은 100문항입니다.")
        first = self.put_text(current, "신판 수학의 교육과정은 120문항입니다.")
        self.assertFalse(self.search(current, "수학")["hits"])
        self.approve(reference, old)
        self.approve(current, first)
        self.assertEqual({hit["edition"] for hit in self.search(current, "수학")["hits"]}, {"2026년판"})
        self.assertEqual({hit["edition"] for hit in self.search(current, "수학", include_editions=True)["hits"]}, {"2025년판", "2026년판"})

        hit = self.search(current, "120")["hits"][0]
        history = f"{current}/versions/{first['id']}/blocks/{hit['block_id']}/revisions"
        correction = {"expected_revision_id": hit["revision_id"], "text": "신판 수학의 교육과정은 125문항입니다."}
        self.assertEqual(self.client.post(history, headers=self.headers, json=correction).status_code, 201)
        self.assertEqual(self.client.post(history, headers=self.headers, json=correction).status_code, 409)
        self.assertFalse(self.search(current, "120")["hits"])
        self.assertEqual(self.search(current, "125")["hits"][0]["revision"], 2)
        self.assertIn("120", self.client.get(history).json()[1]["text"])

        second = self.put_text(current, "수학 교육과정에 130문항을 수록합니다.", first["document_id"])
        self.approve(current, second, activate=True)
        self.assertEqual(self.search(current, "130")["hits"][0]["version"], 2)
        self.assertFalse(self.search(current, "125")["hits"])
        self.assertTrue(self.search(current, "125", version_id=first["id"])["hits"])
        self.assertIn("120", self.client.get(history).json()[1]["text"])
        original = f"{current}/versions/{first['id']}/original"
        self.assertIn("120", self.client.get(original).content.decode("utf-8"))
        self.assertEqual(self.client.get(f"{reference}/versions/{first['id']}/original").status_code, 404)

    def test_bulk_duplicate_partial_failure_and_retry(self):
        current = self.campaign("2026년판", "신간 캠페인")
        other = self.campaign("2026년판", "뉴스레터 캠페인")
        self.failing.add("2")
        with pypdfium2.PdfDocument.new() as pdf:
            pdf.new_page(240, 240)
            pdf.new_page(240, 240)
            buffer = io.BytesIO()
            pdf.save(buffer)
        valid = ("files", ("교재.pdf", buffer.getvalue(), "application/pdf"))
        invalid = ("files", ("다른파일.pdf", b"plain text", "application/pdf"))
        response = self.client.post(current + "/documents", headers=self.headers, files=[valid, invalid, valid])
        self.assertEqual(response.status_code, 200, response.text)
        first, rejected, duplicate = response.json()
        self.assertIn("error", rejected)
        self.assertTrue(duplicate["duplicate"])
        self.assertEqual(duplicate["version"]["id"], first["version"]["id"])
        version_id = first["version"]["id"]
        partial = self.wait_for_version(current, version_id, "partial")
        self.assertEqual(partial["failures"], {"test_error": 1})
        path = f"{current}/versions/{version_id}"
        first_page = self.client.get(path + "/units/1/blocks").json()
        self.assertEqual(len(first_page), 1)
        self.assertEqual(self.client.get(path + "/preview/1").headers["content-type"], "image/png")
        self.failing.clear()
        self.assertEqual(self.client.post(path + "/retry", headers=self.headers).status_code, 204)
        self.assertEqual(self.wait_for_version(current, version_id)["failures"], {})
        self.assertEqual(self.client.get(path + "/units/1/blocks").json(), first_page)
        self.assertEqual(len(self.client.get(path + "/units/2/blocks").json()), 1)
        response = self.client.post(other + "/documents", headers=self.headers, files=[valid])
        shared = response.json()[0]["version"]
        self.assertNotEqual(shared["id"], version_id)
        self.assertEqual(shared["original_sha"], first["version"]["original_sha"])
        self.assertEqual(len(list((self.workspace.directory / "originals").iterdir())), 1)

    def test_hybrid_and_keyword_fallback_during_new_model_index(self):
        current = self.campaign("2026년판", "신간 캠페인")
        first = self.put_text(current, "교과서 수학 교육과정에 평가 문항을 싣습니다.")
        self.approve(current, first)
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            if self.client.get(current + "/search/index").json()["embedded"]:
                break
            time.sleep(.07)
        results = self.search(current, "학습 내용", semantic=True)
        self.assertEqual(results["mode"], "hybrid")
        self.assertEqual(results["hits"][0]["matched_by"], ["semantic"])
        campaign_id = current.rsplit("/", 1)[-1]
        next_generation = Search(self.workspace.database, "new-model", sample_vectors)
        before = asyncio.run(next_generation.find(campaign_id, "교육과정", False, None, True))
        self.assertEqual(before["mode"], "keywords_fallback")
        self.assertTrue(before["hits"])
        self.assertTrue(asyncio.run(next_generation.index_next()))
        self.assertEqual(next_generation.index_status(campaign_id)["embedded"], 1)
        self.assertEqual(self.client.get(current + "/search/index").json()["embedded"], 1)
        self.client.patch(f"{current}/versions/{first['id']}", headers=self.headers, json={"approved": False})
        self.assertFalse(self.search(current, "학습 내용", semantic=True)["hits"])

    def test_docx_heading_table_and_list_follow_document_order(self):
        document = Document()
        document.add_heading("교재 정보", level=1)
        document.add_paragraph("자료를 먼저 확인합니다.")
        table = document.add_table(rows=1, cols=2)
        table.rows[0].cells[0].text = "항목"
        table.rows[0].cells[1].text = "값"
        row = table.add_row()
        row.cells[0].text = "문항 수"
        row.cells[1].text = "120"
        document.add_paragraph("말미 목록", style="List Bullet")
        path = self.fixture_dir / "book.docx"
        document.save(path)
        blocks = read_docx(path)
        self.assertEqual([item["text"] for item in blocks], ["교재 정보", "자료를 먼저 확인합니다.", "항목", "값", "문항 수", "120", "말미 목록"])
        self.assertEqual(blocks[5]["locator"], {"kind": "docx_cell", "table": 1, "row": 2, "column": 2, "heading": "교재 정보", "header": "값"})
        self.assertEqual(blocks[-1]["locator"]["kind"], "docx_list")

    def test_upgrade_keeps_version_one_jobs_and_sources(self):
        workspace = Workspace(self.fixture_dir / "previous-version")
        workspace.directory.mkdir()
        migration = Path(__file__).resolve().parents[1] / "app" / "db" / "migrations" / "001.sql"
        with connection(workspace.database) as db, db:
            db.executescript(migration.read_text(encoding="utf-8"))
            db.execute("PRAGMA user_version = 1")
        initial_job = workspace.create_job("fixture", ["1"])
        sha, _ = workspace.store_original(io.BytesIO(b"old original"))
        workspace.initialize()
        self.assertEqual(workspace.progress(initial_job)["status"], "queued")
        self.assertEqual(workspace.original_path(sha).read_bytes(), b"old original")
        with connection(workspace.database) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)
