import csv
import importlib.util
import io
import tempfile
import time
import unittest
from pathlib import Path
from zipfile import ZipFile

from docx import Document
from fastapi.testclient import TestClient

from app.api.sessions import Sessions
from app.config import Settings
from app.main import create_app
from test_external import ORIGIN, extract_here


class EditorialFollowthroughTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        settings = Settings(ORIGIN, root / "data", root / "web", "http://127.0.0.1:1", "unused", "unused")
        self.client = self.enterContext(TestClient(create_app(settings, extractor=extract_here), base_url=ORIGIN))
        session = self.client.post("/api/session", headers={"Origin": ORIGIN}, json={
            "ticket": Sessions(settings.data_dir / "workspace.sqlite3").issue_ticket(),
        })
        self.headers = {"Origin": ORIGIN, "X-CSRF-Token": session.json()["csrfToken"]}

    def write(self, method, path, data, code=200):
        response = self.client.request(method, path, headers=self.headers, json=data)
        self.assertEqual(response.status_code, code, response.text)
        return response.json()

    def wait_for_source(self, path, version_id):
        for _ in range(120):
            versions = self.client.get(path + "/documents").json()
            version = next((item for doc in versions for item in doc["versions"] if item["id"] == version_id), None)
            if version and version["status"] == "completed":
                return
            time.sleep(.05)
        self.fail("자료 텍스트 추출이 끝나지 않았습니다.")

    def confirm(self, path, field, value):
        fact = next(item for item in self.client.get(path + "/facts").json() if item["field"] == field)
        choice = next(item for item in fact["candidates"] if item["value"] == value)
        body = {"candidate_id": choice["id"], "scope": fact["scope"], "reviewer": "현업 검토자", "reason": "서지 원문 대조"}
        return self.write("POST", f"{path}/facts/{field}/confirm", body)["confirmed"]["source"]["revision_id"]

    def create_draft(self, path, channel, changes, citations=()):
        blank = self.write("POST", path + "/content", {"channel": channel}, 201)
        current = blank["revision"]
        return self.write("PUT", f"{path}/content/{blank['id']}", {
            "expected_revision_id": current["id"], "fields": current["fields"] | changes, "rules": current["rules"],
            "citations": list(citations), "reason": "초안 저장",
        })

    def test_file_version_shows_two_changed_facts_and_saves_only_selected_paragraphs(self):
        start = self.client.post("/api/quick", headers=self.headers, files={
            "files": ("서지.txt", "교재명: 실전 수학\n판본: 초판\n출간일: 2026-10-21\n문항 수: 120문항".encode()),
        }).json()
        path = f"/api/campaigns/{start['work']['id']}"
        version = start["outcomes"][0]["version"]
        self.wait_for_source(path, version["id"])
        old_number = self.confirm(path, "items", "120")
        old_date = self.confirm(path, "release", "2026-10-21")
        request = self.create_draft(path, "press_request", {
            "department": "출판팀", "contact": "담당자", "title": "실전 수학 출간", "lead": "실전 수학을 소개합니다.",
            "body": "실전 문제 120문항을 제공한다.\n교재는 10월 21일에 출간된다.\n해설을 바탕으로 오답을 정리한다.",
            "press_schedule": "언론 일정 협의", "attachments": "표지.jpg",
        }, [old_number, old_date])
        banner = self.create_draft(path, "banner15", {"copy": "120문항으로 대비"}, [old_number])
        new = self.write("POST", path + "/documents/text", {
            "title": "서지 개정", "document_id": version["document_id"],
            "text": "교재명: 실전 수학\n판본: 초판\n출간일: 2026-10-27\n문항 수: 125문항",
        }, 201)["version"]
        self.wait_for_source(path, new["id"])
        url = path + "/fact-changes"
        upcoming = self.client.get(url).json()
        self.assertEqual({item["field"] for item in upcoming["changes"]}, {"release", "items"})
        self.assertTrue(all(item["awaiting_activation"] for item in upcoming["changes"]))
        self.assertTrue(all(not impact["blocks"] for impact in upcoming["impacts"]))
        self.write("PATCH", f"{path}/versions/{new['id']}", {"activate": True})
        pending = self.client.get(url).json()
        self.assertEqual({item["field"] for item in pending["changes"]}, {"release", "items"})
        self.assertTrue(all(not item["confirmed"] for item in pending["changes"]))
        self.assertTrue(all(not impact["blocks"] for impact in pending["impacts"]))
        self.assertEqual({item["previous"]["source"]["version"] for item in pending["changes"]}, {1})
        self.assertEqual({item["candidates"][0]["source"]["version"] for item in pending["changes"]}, {2})
        self.confirm(path, "items", "125")
        self.confirm(path, "release", "2026-10-27")
        impacts = {item["draft_id"]: item for item in self.client.get(url).json()["impacts"]}
        self.assertEqual(impacts[banner["id"]]["blocks"][0]["after"], "125문항으로 대비")
        article = impacts[request["id"]]
        self.assertEqual(len(article["blocks"]), 2)
        first = self.write("POST", url + "/apply", {"key": article["key"], "blocks": [0]})
        draft_path = path + "/content/" + request["id"]
        latest = self.client.get(draft_path).json()["revision"]
        self.assertEqual(latest["id"], first["revision_id"])
        self.assertEqual(latest["fields"]["body"], "실전 문제 125문항을 제공한다.\n교재는 10월 21일에 출간된다.\n해설을 바탕으로 오답을 정리한다.")
        self.write("POST", url + "/apply", {"key": article["key"], "blocks": [0]}, 409)
        remaining = next(item for item in self.client.get(url).json()["impacts"] if item["draft_id"] == request["id"])
        second = self.write("POST", url + "/apply", {"key": remaining["key"], "blocks": [0]})
        latest = self.client.get(draft_path).json()["revision"]
        self.assertIn("10월 27일", latest["fields"]["body"])
        self.assertEqual(self.client.get(f"{draft_path}/revisions/{request['current_revision_id']}").json()["fields"]["body"],
                         request["revision"]["fields"]["body"])
        self.assertEqual(latest["fields"]["attachments"], "표지.jpg")
        expected = {"expected_revision_id": second["revision_id"]}
        self.write("POST", draft_path + "/review", {**expected, "state": "reviewed"})
        exported = self.client.post(draft_path + "/export", headers=self.headers, json={**expected, "format": "handoff"})
        self.assertEqual(exported.status_code, 200, exported.text if exported.status_code != 200 else "")
        with ZipFile(io.BytesIO(exported.content)) as archive:
            checklist = archive.read("검토 전달 목록.txt").decode("utf-8-sig")
            self.assertIn("표지.jpg", checklist)
            self.assertIn("확인이 남은 항목", checklist)
            word = Document(io.BytesIO(archive.read("보도자료 요청서.docx")))
            self.assertTrue(any("125문항" in paragraph.text for paragraph in word.paragraphs))

    def test_approved_series_reference_keeps_revision_and_protects_numbers_across_editions(self):
        campaign = self.write("POST", "/api/campaigns", {"title": "신간", "book_title": "실전 수학", "edition": "초판"}, 201)
        first = f"/api/campaigns/{campaign['id']}"
        target = self.write("POST", "/api/campaigns", {"title": "후속", "book_title": "실전 수학", "edition": "개정판"}, 201)
        second = f"/api/campaigns/{target['id']}"
        work = self.write("POST", "/api/campaigns", {"title": "다른 업무", "book_title": "다른 교재", "edition": "초판"}, 201)
        unrelated = f"/api/campaigns/{work['id']}"
        self.write("PUT", first + "/series", {"label": "실전 시리즈"})
        self.write("PUT", first + "/series/guidelines", {"channel": "banner15", "brand": "실전 수학",
                    "blocked": ["무조건 합격"], "preference": "학습 구성을 먼저 제시"})
        doc = self.write("POST", first + "/documents/text", {"title": "서지", "text": "문항 수: 120문항"}, 201)
        self.wait_for_source(first, doc["version"]["id"])
        number = self.confirm(first, "items", "120")
        clean = self.create_draft(first, "banner15", {"copy": "해설로 오답 정리"}, [number])
        numeric = self.create_draft(first, "banner15", {"copy": "120문항으로 대비"}, [number])
        for draft in (clean, numeric):
            path = f"{first}/content/{draft['id']}"
            revision = draft["current_revision_id"]
            data = {"revision_id": revision, "field": "copy"}
            self.write("POST", path + "/approved-copy", data, 409)
            self.write("POST", path + "/review", {"expected_revision_id": revision, "state": "reviewed"})
            self.write("POST", path + "/approved-copy", data)
        refs = self.write("PUT", second + "/series", {"label": "실전  시리즈"})
        self.assertEqual(refs["guidelines"][0]["brand"], "실전 수학")
        cards = {item["draft_id"]: item for item in refs["snippets"]}
        self.assertEqual(cards[clean["id"]]["text"], "해설로 오답 정리")
        self.assertEqual(cards[clean["id"]]["revision_id"], clean["current_revision_id"])
        self.assertEqual(cards[numeric["id"]]["text"], "")
        self.assertFalse(cards[numeric["id"]]["same_edition"])
        self.assertTrue(cards[numeric["id"]]["requires_fact_review"])
        self.assertEqual(self.client.get(unrelated + "/series").json()["snippets"], [])


class PilotMeasurementTests(unittest.TestCase):
    def test_optional_ad_data_and_paired_stage_summary(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        script = Path(__file__).resolve().parents[2] / "scripts" / "summarize-pilot.py"
        spec = importlib.util.spec_from_file_location("pilot_metrics", script)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        data = root / "pilot.csv"
        common = {name: 0 for name in module.MEASURES} | {
            "pair_id": "sample", "work_type": "신간", "channel": "요청서", "conditions": "가상", "source_reused": 0,
            "minutes_checking": 45, "minutes_drafting": 15, "reused_approved_copy": 0,
        }
        with data.open("w", encoding="utf-8", newline="") as output:
            writer = csv.DictWriter(output, fieldnames=[field for field in module.FIELDS if field != "ad_experiments"])
            writer.writeheader()
            writer.writerow(common | {"method": "baseline", "minutes_to_handoff": 100})
            writer.writerow(common | {"method": "app", "minutes_to_handoff": 75, "minutes_checking": 30, "reused_approved_copy": 1})
        report = module.summarize(module.read_pairs(data), synthetic=True)
        self.assertIn("100 → 75 (1쌍)", report)
        self.assertIn("0.0% → 100.0% (1쌍)", report)
        self.assertIn("중앙값이 가장 긴 단계는 자료·사실 확인", report)
        self.assertIn("가상 데이터", report)
