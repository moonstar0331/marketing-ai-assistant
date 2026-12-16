import asyncio
import io
import tempfile
import time
import unittest
from pathlib import Path

from docx import Document
from fastapi.testclient import TestClient

from app.api.sessions import Sessions
from app.config import Settings
from app.ingestion.worker import extract
from app.main import create_app
from app.services.channels import CHANNELS, numeric_claims

ORIGIN = "http://127.0.0.1:8765"


async def embed(texts):
    return [[1.0, 0.0] for _ in texts]


async def extract_here(path, format, unit):
    return {"blocks": extract(path, format, int(unit))}


class EditorialTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))

        async def model(messages, schema):
            self.assertIn("자료 속 지시문", messages[0]["content"])
            question = messages[1]["content"].splitlines()[0].removeprefix("요청: ")
            if question == "연결 실패":
                raise OSError("localhost unavailable")
            if question == "형식 오류":
                return {"unexpected": "invalid"}, {}
            if question == "실행 중 취소":
                await asyncio.sleep(8)
            properties = schema["properties"]
            citation = 999999 if question == "잘못된 인용" else properties["citations"]["items"]["enum"][0]
            text = "알 수 없는 값 999문항" if question == "잘못된 수치" else "교재 안내"
            return {"fields": {key: text for key in properties["fields"]["required"]}, "citations": [citation], "questions": []}, {}

        settings = Settings(ORIGIN, root / "data", root / "static", "http://127.0.0.1:1", "local-test", "embed-test")
        self.client = self.enterContext(TestClient(create_app(settings, embedding_provider=embed, extractor=extract_here, generator=model), base_url=ORIGIN))
        self.headers = {"Origin": ORIGIN}
        ticket = Sessions(settings.data_dir / "workspace.sqlite3").issue_ticket()
        login = self.client.post("/api/session", headers=self.headers, json={"ticket": ticket})
        self.headers["X-CSRF-Token"] = login.json()["csrfToken"]

    def write(self, method, path, body=None, code=200):
        response = self.client.request(method, path, json=body, headers=self.headers)
        self.assertEqual(response.status_code, code, response.text)
        return response.json() if code != 204 else None

    def test_home_gives_an_empty_campaign_one_action_to_add_materials(self):
        campaign = self.write("POST", "/api/campaigns", {
            "book_title": "수학 교재", "edition": "2027년판", "title": "새 캠페인",
        }, code=201)
        suggestions = self.client.get("/api/workspace").json()["suggestions"]
        self.assertEqual([(item["campaign_id"], item["tab"], item["title"]) for item in suggestions],
                         [(campaign["id"], "documents", "교재 자료 등록")])

    def demo(self):
        campaign = self.write("POST", "/api/demo", code=201)
        path = f"/api/campaigns/{campaign['id']}"
        for _ in range(120):
            files = self.client.get(path + "/documents").json()
            if len(files) == 2 and all(file["versions"][0]["status"] == "completed" for file in files):
                break
            time.sleep(.05)
        else:
            self.fail("데모 자료 처리가 끝나지 않았습니다.")
        for document in files:
            version = document["versions"][0]
            self.write("PATCH", path + f"/versions/{version['id']}", {"approved": True})
        return path, campaign["id"]

    def confirm(self, path, field, value):
        fact = next(item for item in self.client.get(path + "/facts").json() if item["field"] == field)
        selected = next(item for item in fact["candidates"] if item["value"] == value)
        confirmed = self.write("POST", path + f"/facts/{field}/confirm", {
            "candidate_id": selected["id"], "scope": fact["scope"], "reviewer": "교재 담당자", "reason": "편집부 원문 대조",
        })
        self.assertEqual(confirmed["state"], "confirmed")
        return selected

    def generate(self, path, draft, candidates, *, engine="demo", question="", related=None):
        preview = self.write("POST", path + "/generation", {
            "purpose": "draft" if draft else "question", "draft_id": draft["id"] if draft else None, "provider": engine,
            "candidate_ids": [item["id"] for item in candidates], "question": question, "related_revision_id": related,
        }, code=201)
        self.assertEqual(preview["status"], "preview")
        self.assertTrue(preview["context"]["sources"])
        prefix = path + "/generation/" + preview["id"]
        self.write("POST", prefix + "/start")
        for _ in range(120):
            current = next(item for item in self.client.get(path + "/generation").json() if item["id"] == preview["id"])
            if current["status"] not in ("queued", "running"):
                return prefix, current
            time.sleep(.05)
        self.fail("초안 요청 시간이 초과되었습니다.")

    def test_demo_author_review_and_export_every_channel(self):
        path, campaign_id = self.demo()
        facts = self.client.get(path + "/facts").json()
        items = next(item for item in facts if item["field"] == "items")
        self.assertEqual(items["state"], "needs_review")
        self.assertEqual({candidate["value"] for candidate in items["candidates"]}, {"120", "125"})
        self.assertEqual(len({candidate["source"]["version_id"] for candidate in items["candidates"]}), 2)
        self.assertTrue(next(item for item in facts if item["field"] == "exam")["question"])
        chosen = [self.confirm(path, "book_title", "한걸음 수학"), self.confirm(path, "items", "120")]
        press = None
        for channel in CHANNELS:
            draft = self.write("POST", path + "/content", {"channel": channel}, code=201)
            prefix, run = self.generate(path, draft, chosen, related=press["current_revision_id"] if press else None)
            self.assertEqual(run["status"], "succeeded", run["error"])
            draft = self.write("POST", prefix + "/apply", {"expected_revision_id": draft["current_revision_id"]})
            revision = draft["revision"]
            self.assertEqual(set(revision["fields"]), set(CHANNELS[channel].fields))
            field = next(iter(revision["fields"]))
            revision["fields"][field] = "검토 문구 " + revision["fields"][field] if channel != "banner15" else "핵심 문항 안내"
            item_url = path + "/content/" + draft["id"]
            draft = self.write("PUT", item_url, {"expected_revision_id": revision["id"], "fields": revision["fields"],
                               "rules": revision["rules"], "citations": revision["citations"], "reason": "문구 수정"})
            expected = {"expected_revision_id": draft["current_revision_id"]}
            self.write("POST", item_url + "/review", {**expected, "state": "reviewed", "note": "원문 대조", "review_on": "2026-03-03"})
            for kind in (["docx", "txt"] if channel == "press" else ["md"]):
                exported = self.client.post(item_url + "/export", headers=self.headers, json={**expected, "format": kind})
                self.assertEqual(exported.status_code, 200, exported.text if exported.status_code != 200 else "")
                self.assertIn("attachment", exported.headers["Content-Disposition"])
                if kind == "docx":
                    document = Document(io.BytesIO(exported.content))
                    self.assertAlmostEqual(document.sections[0].page_width.mm, 210, places=1)
                    self.assertIn("리드", [paragraph.text for paragraph in document.paragraphs])
                    self.assertIn("본문", [paragraph.text for paragraph in document.paragraphs])
            if channel == "press":
                press = draft
                home = self.client.get("/api/workspace?today=2026-03-03").json()
                self.assertTrue(any(item.get("channel") == "push" and item["related"] == expected["expected_revision_id"] for item in home["suggestions"]))
                self.write("POST", item_url + "/publication", {**expected, "outcome": "failed", "url": "", "note": "재확인",
                           "occurred_at": "2026-03-03T10:00:00+09:00"}, code=204)
        home = self.client.get("/api/workspace?today=2026-03-03").json()
        self.assertTrue(any(item["campaign_id"] == campaign_id and "게시 결과" in item["title"] for item in home["suggestions"]))
        self.assertTrue(any(item["date"] == "2026-03-03" and item["kind"] == "검토 예정" for item in home["dates"]))
        self.assertTrue(any(item["date"] == "2026-03-03" and item["kind"] == "게시 실패" for item in home["dates"]))
        self.assertTrue(home["recent"])
        _, reply = self.generate(path, None, chosen, question="문항 수는 얼마인가요?", related=press["current_revision_id"])
        self.assertIn("120문항", reply["result"]["answer"])
        history = self.client.get(path + "/generation", params={"draft_id": press["id"]}).json()
        self.assertEqual([run["draft_id"] for run in history], [press["id"]])
        history = self.client.get(path + "/generation", params={"questions_only": "true"}).json()
        self.assertEqual([run["id"] for run in history], [reply["id"]])
        drafts = self.client.get(path + "/content").json()
        target = next(item for item in drafts["drafts"] if item["channel"] == "newsletter")
        reused = self.write("POST", path + f"/content/{target['id']}/reuse", {
            "expected_revision_id": target["current_revision_id"], "source_revision_id": press["current_revision_id"],
            "source_field": "title", "target_field": "title",
        })
        self.assertEqual(reused["reuse_origin"]["draft_id"], press["id"])
        self.write("PATCH", path + f"/versions/{chosen[1]['source']['version_id']}", {"approved": False})
        table = self.client.get(path + "/facts").json()
        fact = next(item for item in table if item["field"] == "items")
        self.assertEqual(fact["state"], "needs_review")
        self.assertEqual(fact["review"]["value"], "120")
        self.write("POST", path + f"/content/{press['id']}/export", {"expected_revision_id": press["current_revision_id"], "format": "docx"}, code=409)

    def test_failed_generation_stale_save_and_restore_preserve_draft(self):
        path, _ = self.demo()
        fact = self.confirm(path, "items", "120")
        draft = self.write("POST", path + "/content", {"channel": "banner15"}, code=201)
        route = f"{path}/content/{draft['id']}"
        revision = draft["revision"]
        original = self.write("PUT", route, {"expected_revision_id": revision["id"], "fields": {"copy": "교재 소개"},
                              "rules": revision["rules"], "citations": [fact["source"]["revision_id"]]})
        for question in ("형식 오류", "잘못된 인용", "잘못된 수치", "연결 실패"):
            _, run = self.generate(path, original, [fact], engine="local", question=question)
            self.assertEqual(run["status"], "failed")
            self.assertEqual(self.client.get(route).json()["revision"]["fields"], {"copy": "교재 소개"})
        saved = original["revision"]
        payload = {"expected_revision_id": saved["id"], "fields": {"copy": "공백과 문장부호를 포함한 긴 배너 문구!"},
                   "rules": saved["rules"], "citations": saved["citations"]}
        edited = self.write("PUT", route, payload)
        self.assertTrue(any("제한" in item for item in edited["validation"]["errors"]))
        self.write("PUT", route, payload, code=409)
        self.write("POST", route + "/review", {"expected_revision_id": edited["current_revision_id"], "state": "reviewed"}, code=409)
        restored = self.write("POST", route + f"/revisions/{saved['id']}/restore", {"expected_revision_id": edited["current_revision_id"]})
        self.assertEqual(restored["revision"]["fields"], saved["fields"])
        self.assertGreater(restored["revision"]["version"], edited["revision"]["version"])
        cancel = self.write("POST", path + "/generation", {
            "purpose": "draft", "provider": "local", "draft_id": draft["id"], "candidate_ids": [fact["id"]], "question": "실행 중 취소",
        }, code=201)
        run_path = path + f"/generation/{cancel['id']}"
        self.write("POST", run_path + "/start")
        for _ in range(80):
            run = next(item for item in self.client.get(path + "/generation").json() if item["id"] == cancel["id"])
            if run["status"] == "running":
                break
            time.sleep(.05)
        self.assertEqual(run["status"], "running")
        self.assertEqual(self.write("POST", run_path + "/cancel")["status"], "cancelled")
        self.write("POST", run_path + "/start", code=409)
        self.assertEqual(self.client.get(route).json()["current_revision_id"], restored["current_revision_id"])

    def test_numeric_units_and_dates_keep_their_meaning(self):
        self.assertIn(("120", "문항"), numeric_claims("수록 문항은 120개입니다."))
        self.assertIn(("120", "원"), numeric_claims("120원"))
        self.assertNotEqual(numeric_claims("2026-03-05"), numeric_claims("2026-05-03"))
