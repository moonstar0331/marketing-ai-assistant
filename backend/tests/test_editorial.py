import asyncio
import io
import tempfile
import time
import unittest
from pathlib import Path

from docx import Document
from fastapi.testclient import TestClient
from openpyxl import Workbook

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

    def test_trash_hides_documents_and_drafts_and_restores_their_versions(self):
        path, campaign_id = self.demo()
        candidate = self.confirm(path, "items", "120")
        source = candidate["source"]
        document = next(item for item in self.client.get(path + "/documents").json()
                        if item["versions"][0]["id"] == source["version_id"])
        draft = self.write("POST", path + "/content", {"channel": "press"}, code=201)
        draft_url = path + "/content/" + draft["id"]
        preview = self.write("POST", path + "/generation", {
            "purpose": "draft", "provider": "demo", "draft_id": draft["id"], "candidate_ids": [candidate["id"]],
        }, code=201)
        document_url = path + "/documents/" + document["id"]
        original = path + f"/versions/{source['version_id']}/original"
        self.assertEqual(self.client.delete(document_url, headers={"Origin": ORIGIN}).status_code, 403)
        other, _ = self.demo()
        self.write("DELETE", other + "/documents/" + document["id"], code=404)
        self.write("DELETE", document_url, code=204)
        self.assertNotIn(document["id"], {item["id"] for item in self.client.get(path + "/documents").json()})
        self.assertEqual(self.client.get(original).status_code, 404)
        options = self.client.get(path + "/generation/options").json()
        self.assertNotIn(source["revision_id"], {item["revision_id"] for item in options["sources"]})
        self.assertFalse(next(item for item in options["facts"] if item["field"] == "items")["confirmed"])
        self.write("POST", path + f"/generation/{preview['id']}/start", code=409)
        self.write("DELETE", draft_url, code=204)
        self.assertEqual(self.client.get(draft_url).status_code, 404)
        self.assertEqual(self.client.get(path + "/generation").json(), [])

        self.write("DELETE", path, code=204)
        self.assertNotIn(campaign_id, {item["id"] for item in self.client.get("/api/campaigns").json()})
        self.assertEqual(self.client.get(path + "/ads/overview").status_code, 404)
        self.assertEqual([item["kind"] for item in self.client.get("/api/trash").json()], ["campaign"])
        self.write("POST", f"/api/trash/draft/{draft['id']}/restore", code=404)
        self.write("POST", f"/api/trash/campaign/{campaign_id}/restore", code=204)
        self.assertEqual({item["kind"] for item in self.client.get("/api/trash").json()}, {"document", "draft"})
        self.write("POST", f"/api/trash/document/{document['id']}/restore", code=204)
        self.write("POST", f"/api/trash/draft/{draft['id']}/restore", code=204)
        self.assertEqual(self.client.get(original).status_code, 200)
        self.assertEqual(self.client.get(draft_url).json()["current_revision_id"], draft["current_revision_id"])
        self.assertEqual(self.client.get(path + f"/generation/{preview['id']}").json()["status"], "cancelled")
        self.assertEqual(self.client.get("/api/trash").json(), [])

    def test_press_request_uses_bibliographic_cells_without_confirming_the_fact_table(self):
        campaign = self.write("POST", "/api/campaigns", {"book_title": "해봄 과학", "edition": "초판", "title": "신간 출간"}, code=201)
        path = f"/api/campaigns/{campaign['id']}"
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "서지 정보"
        sheet.append(["번호", "항목", "세부항목", "기입란"])
        sheet.append([1, "기본정보", "도서명", "해봄 과학"])
        sheet.append([None, None, "출간예정일", "2027.01.10"])
        sheet.append([None, "출판사 리뷰", None, "개념 확인 문제 80문항 수록"])
        source = io.BytesIO()
        workbook.save(source)
        upload = self.client.post(path + "/documents", files={"files": ("서지.xlsx", source.getvalue())}, headers=self.headers)
        self.assertEqual(upload.status_code, 200, upload.text)
        version = upload.json()[0]["version"]["id"]
        for _ in range(120):
            current = self.client.get(path + "/documents").json()[0]["versions"][0]
            if current["status"] == "completed":
                break
            time.sleep(.05)
        else:
            self.fail(f"서지 자료의 처리가 끝나지 않았습니다. {current['status']}")
        self.assertEqual(self.client.get(path + "/generation/options").json()["press_source_ids"], [])
        self.write("PATCH", path + f"/versions/{version}", {"approved": True})
        options = self.client.get(path + "/generation/options").json()
        self.assertFalse(any(item["confirmed"] for item in options["facts"]))
        title = next(item for item in options["sources"] if item["text"] == "해봄 과학")
        self.assertEqual((title["locator"]["sheet"], title["locator"]["cell"]), ("서지 정보", "D2"))
        self.assertIn(title["revision_id"], options["press_source_ids"])

        draft = self.write("POST", path + "/content", {"channel": "press_request"}, code=201)
        self.assertEqual(self.write("POST", path + "/generation", {"purpose": "draft", "provider": "local", "draft_id": draft["id"],
                                "source_ids": options["press_source_ids"]}, code=201)["context"]["fields"],
                         {"title": "헤드라인", "lead": "리드문", "body": "본문"})
        item_url = path + "/content/" + draft["id"]
        fields = {**draft["revision"]["fields"], "department": "마케팅팀", "contact": "담당자", "press_schedule": "1월 18일",
                  "title": "해봄 과학 출간", "lead": "해봄 과학을 출간합니다.", "body": "80문항 수록"}
        save = {"expected_revision_id": draft["current_revision_id"], "fields": fields, "rules": draft["revision"]["rules"],
                "citations": [title["revision_id"]], "reason": "원문 대조"}
        saved = self.write("PUT", item_url, save)
        self.assertTrue(any("80문항" in error for error in saved["validation"]["errors"]))
        saved = self.write("PUT", item_url, {**save, "expected_revision_id": saved["current_revision_id"], "citations": options["press_source_ids"]})
        self.assertFalse(saved["validation"]["errors"])
        incomplete = self.write("PUT", item_url, {**save, "expected_revision_id": saved["current_revision_id"],
                                "fields": {**fields, "lead": ""}, "citations": []})
        completed = self.write("POST", item_url + "/press-starter", {"expected_revision_id": incomplete["current_revision_id"]})
        self.assertEqual(completed["revision"]["fields"]["body"], fields["body"])
        self.assertEqual(completed["revision"]["fields"]["press_schedule"], fields["press_schedule"])
        self.assertIn("해봄 과학", completed["revision"]["fields"]["lead"])
        self.assertFalse(completed["validation"]["errors"])
        self.write("PATCH", path + f"/versions/{version}", {"approved": False})
        self.assertTrue(self.client.get(item_url).json()["validation"]["errors"])

    def test_followup_uses_previous_answer_and_current_sources_in_the_same_campaign(self):
        path, _ = self.demo()
        chosen = [self.confirm(path, "items", "120")]
        prefix, first = self.generate(path, None, chosen, question="교재에 몇 문항이 있나요?")
        suggestion = next(item for item in first["followup_questions"] if "수록 문항" in item)
        self.assertEqual(self.client.get(prefix).json()["result"], first["result"])
        data = {"purpose": "question", "provider": "demo", "question": suggestion, "previous_request_id": first["id"]}
        other, _ = self.demo()
        self.write("POST", other + "/generation", data, code=404)
        self.write("POST", path + "/generation", {**data, "provider": "openai"}, code=409)
        preview = self.write("POST", path + "/generation", data, code=201)
        self.assertEqual(preview["context"]["conversation"][0]["question"], first["context"]["question"])
        self.assertIn("120문항", preview["context"]["conversation"][0]["answer"])
        self.assertEqual([source["revision_id"] for source in preview["context"]["sources"]], first["result"]["citations"])
        self.write("PATCH", path + f"/versions/{chosen[0]['source']['version_id']}", {"approved": False})
        self.write("POST", path + f"/generation/{preview['id']}/start", code=409)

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
            if channel == "press_request":
                revision["fields"]["contact"] = "담당자"
            item_url = path + "/content/" + draft["id"]
            draft = self.write("PUT", item_url, {"expected_revision_id": revision["id"], "fields": revision["fields"],
                               "rules": revision["rules"], "citations": revision["citations"], "reason": "문구 수정"})
            expected = {"expected_revision_id": draft["current_revision_id"]}
            self.write("POST", item_url + "/review", {**expected, "state": "reviewed", "note": "원문 대조", "review_on": "2026-03-03"})
            for kind in (["docx", "txt"] if channel in {"press", "press_request"} else ["md"]):
                exported = self.client.post(item_url + "/export", headers=self.headers, json={**expected, "format": kind})
                self.assertEqual(exported.status_code, 200, exported.text if exported.status_code != 200 else "")
                self.assertIn("attachment", exported.headers["Content-Disposition"])
                if kind == "docx":
                    document = Document(io.BytesIO(exported.content))
                    self.assertAlmostEqual(document.sections[0].page_width.mm, 210, places=1)
                    paragraphs = [paragraph.text for paragraph in document.paragraphs]
                    if channel == "press_request":
                        self.assertEqual(document.tables[0].cell(0, 0).text, "언론 보도자료 요청서")
                        self.assertTrue(any(value.startswith("[리드문]") for value in paragraphs))
                        self.assertTrue(any(value.startswith("[본문]") for value in paragraphs))
                        self.assertTrue(any(value.startswith("[마무리]") for value in paragraphs))
                        self.assertEqual(len(document.sections[0].header.part.rels), 1)
                        self.assertAlmostEqual(document.sections[0].top_margin.mm, 30, places=1)
                    else:
                        self.assertIn("리드", paragraphs)
                        self.assertIn("본문", paragraphs)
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
