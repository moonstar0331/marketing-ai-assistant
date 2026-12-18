import io
import json
import tempfile
import time
import unittest
from pathlib import Path

import httpx
from docx import Document
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.api.sessions import Sessions
from app.config import Settings
from app.main import create_app
from test_external import KEY, ORIGIN, extract_here


class CampaignWorkflowTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        key = root / "key"
        key.write_text(KEY, encoding="utf-8")
        self.sent = []
        self.banner_output = None
        settings = Settings(ORIGIN, root / "data", root / "static", "http://127.0.0.1:1", "unused", "unused", "gpt-test", key)
        self.client = self.enterContext(TestClient(create_app(settings, extractor=extract_here,
            openai_transport=httpx.MockTransport(self.gpt)), base_url=ORIGIN))
        ticket = Sessions(settings.data_dir / "workspace.sqlite3").issue_ticket()
        session = self.client.post("/api/session", headers={"Origin": ORIGIN}, json={"ticket": ticket})
        self.headers = {"Origin": ORIGIN, "X-CSRF-Token": session.json()["csrfToken"]}
        campaign = self.write("POST", "/api/campaigns", {"title": "신간", "book_title": "실전 수학", "edition": "초판"}, 201)
        self.campaign = f"/api/campaigns/{campaign['id']}"
        self.workflow = self.campaign + "/workflow"

    def gpt(self, request):
        payload = json.loads(request.content)
        self.sent.append(payload)
        schema = payload["text"]["format"]["schema"]["properties"]
        direction = payload["input"][-1]["content"]
        fields = {"title": "실전 수학 출간 소식", "lead": "실전 수학을 준비하는 독자에게 교재의 다양한 학습 구성을 소개합니다.",
                  "body": "교재는 실전 모의고사와 문항별 상세 해설을 담았습니다. 실전 감각을 점검하고 단원별 오답을 다시 살필 수 있습니다.",
                  "copy": "실전 수학 한 권으로", "closing": ""}
        if "해설을 앞세워" in direction:
            fields["copy"] = "상세 해설로 실전 대비"
        output = {"fields": {key: fields[key] for key in schema["fields"]["required"]},
                  "citations": [schema["citations"]["items"]["enum"][0]], "questions": []}
        if self.banner_output is not None and "copy" in output["fields"]:
            output = self.banner_output
        return httpx.Response(200, json={"status": "completed", "output": [{"type": "message", "role": "assistant",
                              "content": [{"type": "output_text", "text": json.dumps(output)}]}]})

    def write(self, method, path, data, code=200):
        res = self.client.request(method, path, headers=self.headers, json=data)
        self.assertEqual(res.status_code, code, res.text)
        return res.json()

    def wait(self, predicate, path):
        for _ in range(120):
            state = self.client.get(path).json()
            if predicate(state):
                return state
            time.sleep(.05)
        self.fail(f"처리가 끝나지 않았습니다: {state}")

    def check_cards(self):
        return self.wait(lambda cards: all(item["run"] and item["run"]["status"] not in ("preview", "running", "queued") for item in cards),
                         self.workflow + "/proposals")

    def test_quick_upload_to_summary_and_download_without_campaign_registration(self):
        invalid = self.client.post("/api/quick", files={"files": ("자료.exe", b"invalid")}, headers=self.headers)
        self.assertIsNone(invalid.json()["work"])
        self.assertEqual(self.client.get("/api/quick").json(), [])
        self.assertEqual(self.client.get("/api/quick/" + self.campaign.rsplit("/", 1)[-1]).status_code, 404)
        uploaded = self.client.post("/api/quick", headers=self.headers, files=[
            ("files", ("지원하지 않는 자료.exe", b"invalid")),
            ("files", ("책 소개.txt", "교재명: 실전 수학\n특장점: 실전 모의고사와 상세 해설을 제공합니다.".encode())),
            ("files", ("책 구성.txt", "교재 구성: 단원별 오답 분석과 워크북으로 학습을 복습합니다.".encode())),
        ])
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        work = uploaded.json()["work"]
        path = f"/api/campaigns/{work['id']}"
        workflow = path + "/workflow"
        self.assertEqual(work["title"], "책 소개.txt")
        self.assertTrue(uploaded.json()["outcomes"][0]["error"])
        self.assertEqual([item["id"] for item in self.client.get("/api/quick").json()], [work["id"]])
        for campaigns in (self.client.get("/api/campaigns").json(), self.client.get("/api/workspace").json()["campaigns"]):
            self.assertNotIn(work["id"], {item["id"] for item in campaigns})
        overview = self.wait(lambda data: len(data["documents"]) == 2, workflow + "/overview")
        self.assertIn("워크북", overview["keywords"])
        refs = overview["suggested_source_ids"]
        self.write("PUT", "/api/gpt/settings", {"enabled": True, "approved": True})
        make = {"channels": ["press_request", "banner15", "banner21"], "provider": "openai", "source_ids": refs}
        self.write("POST", workflow + "/proposals/preview", make, 409)
        cards = self.write("POST", workflow + "/proposals/preview", {**make, "authorize_sources": True}, 201)
        runs = {card["channel"]: card["run"] for card in cards if card["run"]}
        docx_path = f"{workflow}/proposals/{runs['press_request']['id']}/docx"
        self.assertEqual(self.client.get(docx_path).status_code, 409)
        self.assertEqual(self.sent, [])
        self.write("POST", workflow + "/proposals/start", {"requests": [
            {"id": run["id"], "confirmation": run["external_payload_digest"]} for run in runs.values()
        ]})
        finished = self.wait(lambda cards: all(not card["run"] or card["run"]["status"] in ("failed", "succeeded") for card in cards),
                             workflow + "/proposals")
        for card in (item for item in finished if item["run"]):
            self.assertEqual(card["run"]["status"], "succeeded", card["run"]["error"])
        download = self.client.get(docx_path)
        self.assertEqual(download.status_code, 200)
        self.assertIn("실전 수학 출간 소식", [item.text for item in Document(io.BytesIO(download.content)).paragraphs])
        self.assertEqual(self.client.get(f"{self.workflow}/proposals/{runs['press_request']['id']}/docx").status_code, 404)

        other = self.client.post("/api/quick", headers=self.headers,
                                 files={"files": ("다른 교재.txt", "교재명: 개념 수학".encode())}).json()["work"]
        other_path = f"/api/campaigns/{other['id']}"
        self.wait(lambda data: bool(data["documents"]), other_path + "/workflow/overview")
        self.write("POST", other_path + "/workflow/proposals/preview", {**make, "authorize_sources": True}, 409)
        search = self.client.get(other_path + "/search", params={"q": "실전 수학", "include_editions": True, "semantic": False}).json()
        self.assertEqual(search["hits"], [])
        self.assertEqual(self.client.delete(path, headers=self.headers).status_code, 204)
        self.assertEqual(self.client.get(f"/api/quick/{work['id']}").status_code, 404)
        restore = self.client.post(f"/api/trash/campaign/{work['id']}/restore", headers=self.headers)
        self.assertEqual(restore.status_code, 204)
        self.assertEqual(self.client.get(docx_path).status_code, 200)

    def test_upload_review_batch_preview_and_feedback(self):
        for title, text in [("소개 리플렛", "교재명: 실전 수학\n특장점: 실전 모의고사와 상세 해설을 제공합니다."),
                            ("서지 정보", "교재 구성: 단원별 오답 분석과 워크북으로 학습을 복습합니다.")]:
            self.write("POST", self.campaign + "/documents/text", {"title": title, "text": text}, 201)
        overview = self.wait(lambda data: len(data["documents"]) == 2, self.workflow + "/overview")
        self.assertIn("워크북", overview["keywords"])
        self.assertIn("해설", overview["keywords"])
        highlights = [item for doc in overview["documents"] for item in doc["highlights"]]
        self.assertTrue(all(not item["approved"] and not item["external_allowed"] for item in highlights))
        self.assertEqual({"소개 리플렛.txt", "서지 정보.txt"}, {item["title"] for item in overview["documents"]})
        self.write("PUT", "/api/gpt/settings", {"enabled": True, "approved": True})
        body = {"channels": ["press_request", "press", "banner15", "banner21"], "provider": "openai",
                "source_ids": overview["suggested_source_ids"]}
        preview_path = self.workflow + "/proposals/preview"
        start_path = self.workflow + "/proposals/start"
        self.write("POST", preview_path, body, 409)
        cards = self.write("POST", preview_path, {**body, "authorize_sources": True}, 201)
        confirmations = [{"id": item["run"]["id"], "confirmation": item["run"]["external_payload_digest"]} for item in cards]
        self.write("POST", start_path, {"requests": [*confirmations[:3], {**confirmations[3], "confirmation": "a" * 64}]}, 409)
        self.assertEqual([item["run"]["status"] for item in self.client.get(self.workflow + "/proposals").json()], ["preview"] * 4)
        self.assertEqual(self.sent, [])
        self.write("POST", start_path, {"requests": confirmations})
        cards = self.check_cards()
        self.assertEqual([item["run"]["status"] for item in cards], ["succeeded"] * 4)
        self.assertEqual(len(self.sent), 4)
        banner = next(item["run"] for item in cards if item["channel"] == "banner15")
        draft_path = self.campaign + "/content/" + banner["draft_id"]
        self.assertEqual(self.client.get(draft_path).json()["revision"]["fields"]["copy"], "")
        applied = self.write("POST", f"{self.campaign}/generation/{banner['id']}/apply",
                             {"expected_revision_id": banner["base_revision_id"]})
        feedback = self.write("POST", self.workflow + "/proposals/banner15/feedback",
                              {"request_id": banner["id"], "text": "해설을 앞세워 간결하게 써 주세요."}, 201)
        latest = self.client.get(self.workflow + "/proposals").json()[2]
        self.assertEqual(latest["previous"]["id"], banner["id"])
        self.assertIn(banner["result"]["fields"]["copy"], feedback["external_messages"][-1]["content"])
        reference = body["source_ids"][0]
        self.write("PUT", f"{self.campaign}/gpt/source/{reference}", {"allowed": False})
        confirmation = {"id": feedback["id"], "confirmation": feedback["external_payload_digest"]}
        self.write("POST", start_path, {"requests": [confirmation]}, 409)
        self.assertEqual(len(self.sent), 4)
        self.write("PUT", f"{self.campaign}/gpt/source/{reference}", {"allowed": True})
        self.write("POST", start_path, {"requests": [confirmation]})
        revised = self.check_cards()[2]["run"]
        self.assertEqual(revised["result"]["fields"]["copy"], "상세 해설로 실전 대비")
        self.assertEqual(self.client.get(draft_path).json()["current_revision_id"], applied["current_revision_id"])
        self.assertEqual(revised["base_revision_id"], applied["current_revision_id"])

    def test_numbered_book_title_in_banner_requires_cited_evidence_without_fact_review(self):
        self.write("POST", self.campaign + "/documents/text",
                   {"title": "신간 소개", "text": "교재명: 본 수능실전 500제"}, 201)
        self.write("POST", self.campaign + "/documents/text",
                   {"title": "교재 구성", "text": "교재 구성: 실전 모의고사와 해설"}, 201)
        overview = self.wait(lambda data: len(data["documents"]) == 2, self.workflow + "/overview")
        highlights = [item for document in overview["documents"] for item in document["highlights"]]
        title_source = next(item["revision_id"] for item in highlights if "500제" in item["text"])
        other_source = next(item["revision_id"] for item in highlights if "500제" not in item["text"])
        self.write("PUT", "/api/gpt/settings", {"enabled": True, "approved": True})
        request = {"channels": ["banner21"], "provider": "openai", "source_ids": [title_source, other_source],
                   "authorize_sources": True}
        banner_copy = "본 수능실전 500제로 실전 대비"
        for copy, citations, error in (
            (banner_copy, [title_source], None),
            (banner_copy, [other_source], "숫자나 단위"),
            ("500문항으로 실전 대비", [title_source], "숫자나 단위"),
            (banner_copy, [], "원문 근거를 인용하지 않았습니다"),
            ("본 수능실전 500제로 대비하는 새로운 시험 시즌", [title_source], "글자 수 제한"),
        ):
            with self.subTest(copy=copy, citations=citations):
                self.banner_output = {"fields": {"copy": copy}, "citations": citations, "questions": []}
                cards = self.write("POST", self.workflow + "/proposals/preview", request, 201)
                preview = cards[3]["run"]
                self.assertEqual(preview["context"]["facts"], [])
                self.assertIn("교재명의 숫자를 문항 수로 바꾸지 마세요", preview["external_messages"][0]["content"])
                self.write("POST", self.workflow + "/proposals/start", {"requests": [
                    {"id": preview["id"], "confirmation": preview["external_payload_digest"]}]})
                cards = self.wait(lambda items: items[3]["run"]["status"] in ("failed", "succeeded"), self.workflow + "/proposals")
                run = cards[3]["run"]
                if error:
                    self.assertEqual(run["status"], "failed")
                    self.assertIn(error, run["error"])
                else:
                    self.assertEqual(run["status"], "succeeded", run["error"])
                    applied = self.write("POST", f"{self.campaign}/generation/{run['id']}/apply",
                                         {"expected_revision_id": run["base_revision_id"]})
                    self.assertEqual(applied["revision"]["fields"]["copy"], banner_copy)
                    self.assertEqual(applied["validation"]["errors"], [])

    def test_press_request_uses_review_paragraphs_checked_in_the_preview(self):
        workbook = Workbook()
        workbook.active.append(["항목", "기입란"])
        workbook.active.append(["도서명", "실전 수학"])
        workbook.active.append(["출판사 리뷰", "\n\n".join(
            f"{topic}에 필요한 개념을 바로 찾아볼 수 있도록 단원 앞에 정리표를 배치했다. "
            "개념을 살펴본 뒤 대표 문항의 풀이 과정을 읽고, 유사 문항으로 같은 풀이 원리를 적용할 수 있도록 했다. "
            "해설에는 단원별 주요 오답의 근거와 복습할 내용을 함께 담았다."
            for topic in ("수와 식", "방정식", "함수", "도형", "확률", "통계")
        )])
        buffer = io.BytesIO()
        workbook.save(buffer)
        upload = self.client.post(self.campaign + "/documents", files={"files": ("서지.xlsx", buffer.getvalue())}, headers=self.headers)
        self.assertLess(upload.status_code, 300, upload.text)
        overview = self.wait(lambda data: len(data["press_sources"]) == 7, self.workflow + "/overview")
        source_ids = [item["revision_id"] for item in overview["press_sources"]]
        self.assertGreater(len(source_ids), len(overview["suggested_source_ids"]))
        self.write("PUT", "/api/gpt/settings", {"enabled": True, "approved": True})
        cards = self.write("POST", self.workflow + "/proposals/preview", {
            "channels": ["press_request"], "provider": "openai", "source_ids": source_ids, "authorize_sources": True,
        }, 201)
        run = cards[0]["run"]
        self.assertEqual([item["revision_id"] for item in run["context"]["sources"]], source_ids)
        self.assertIn("600~850자", run["external_messages"][0]["content"])
        self.assertEqual(self.sent, [])
        self.write("POST", self.workflow + "/proposals/start", {"requests": [
            {"id": run["id"], "confirmation": run["external_payload_digest"]},
        ]})
        cards = self.wait(lambda items: items[0]["run"]["status"] in ("failed", "succeeded"), self.workflow + "/proposals")
        self.assertEqual(cards[0]["run"]["status"], "failed")
        self.assertIn("견본 분량에 못 미쳤습니다", cards[0]["run"]["error"])
