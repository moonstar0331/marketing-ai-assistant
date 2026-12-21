import io
import json
import tempfile
import time
import unittest
from datetime import date
from pathlib import Path
from zipfile import ZipFile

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
        if "variants" in schema:
            refs = schema["variants"]["items"]["properties"]["citations"]["items"]["enum"]
            output = self.banner_output or {"variants": [
                {"copy": copy, "citations": [refs[index % len(refs)]]}
                for index, copy in enumerate((fields["copy"], "해설로 오답 정리", "모의고사로 실전 점검"))
            ], "questions": []}
        else:
            output = {"fields": {key: fields[key] for key in schema["fields"]["required"]},
                      "citations": [schema["citations"]["items"]["enum"][0]], "questions": []}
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

    def test_launch_facts_compare_excel_rows_and_word_without_mixing_editions(self):
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "도서 서지"
        sheet.append(["도서명", "판본", "대상", "출간일", "문항 수(문항)", "구성"])
        sheet.append(["실전 수학", "초판", "고등학생", date(2026, 12, 10), 120, "모의고사와 해설"])
        sheet.append(["실전 수학", "개정판", "고등학생", date(2026, 12, 18), 125, "개정 모의고사"])
        excel = io.BytesIO()
        workbook.save(excel)
        doc = Document()
        for line in ("교재명: 실전 수학", "판본: 초판", "출간일: 2026년 12월 10일", "교재 구성: 모의고사와 해설"):
            doc.add_paragraph(line)
        word = io.BytesIO()
        doc.save(word)
        work = self.client.post("/api/quick", headers=self.headers, files=[
            ("files", ("서지.xlsx", excel.getvalue())), ("files", ("소개서.docx", word.getvalue())),
        ]).json()["work"]
        path = "/api/campaigns/" + work["id"]

        def review(field, value, code=200):
            fact = next(item for item in self.client.get(path + "/facts").json() if item["field"] == field)
            candidate = next(item for item in fact["candidates"] if item["value"] == value)
            return self.write("POST", f"{path}/facts/{field}/confirm", {
                "candidate_id": candidate["id"], "scope": fact["scope"], "reviewer": "검토자", "reason": "원문 대조",
            }, code)

        self.wait(lambda value: len(value["documents"]) == 2, path + "/workflow/overview")
        facts = {fact["field"]: fact for fact in self.client.get(path + "/facts").json()}
        self.assertEqual({(item["value"], item["unit"], item["source"]["locator"]["cell"])
                          for item in facts["items"]["candidates"]}, {("120", "문항", "E2"), ("125", "문항", "E3")})
        self.assertEqual({item["source"]["version"] for item in facts["items"]["candidates"]}, {1})
        self.assertEqual({item["source"]["locator"]["kind"] for item in facts["release"]["candidates"]}, {"xlsx_cell", "docx_paragraph"})
        self.assertFalse(any(fact["confirmed"] for fact in facts.values()))
        self.assertTrue(facts["release"]["conflict"])
        self.assertTrue(facts["items"]["requires_identity"])
        review("items", "125", 409)
        review("edition", "초판")
        date_fact = next(fact for fact in self.client.get(path + "/facts").json() if fact["field"] == "release")
        self.assertFalse(date_fact["selection_required"])
        review("items", "125", 409)
        self.assertEqual(review("items", "120")["confirmed"]["value"], "120")
        self.assertEqual(review("release", "2026년 12월 10일")["confirmed"]["value"], "2026년 12월 10일")
        review("edition", "개정판")
        switched = {fact["field"]: fact for fact in self.client.get(path + "/facts").json()}
        self.assertIsNone(switched["items"]["confirmed"])
        self.assertIsNone(switched["release"]["confirmed"])
        self.assertEqual(switched["items"]["review"]["value"], "120")
        self.assertEqual(review("items", "125")["confirmed"]["value"], "125")

    def test_launch_package_uses_shared_confirmed_facts_and_exports_only_selected_outputs(self):
        work = self.client.post("/api/quick", headers=self.headers, files={
            "files": ("교재 소개.txt", ("교재명: 실전 수학\n판본: 초판\n구성: 실전 모의고사와 문항별 상세 해설로 오답을 확인할 수 있습니다.").encode()),
        }).json()["work"]
        path = "/api/campaigns/" + work["id"]
        workflow = path + "/workflow"
        launch = workflow + "/launch"
        self.write("PUT", "/api/gpt/settings", {"enabled": True, "approved": True})
        defaults = {"department": "출판기획팀", "contact": "실무 담당자"}
        self.assertEqual(self.write("PUT", "/api/launch/defaults", defaults), defaults)
        self.assertEqual(self.client.get("/api/launch/defaults").json(), defaults)
        overview = self.wait(lambda value: bool(value["documents"]), workflow + "/overview")
        make = {"channels": ["press_request", "banner15", "banner21"], "provider": "openai",
                "launch_package": True, "source_ids": overview["suggested_source_ids"], "authorize_sources": True}
        self.write("POST", workflow + "/proposals/preview", make, 409)
        facts = self.client.get(launch).json()["facts"]
        book = next(item for item in facts if item["field"] == "book_title")
        confirmed = self.write("POST", path + "/facts/book_title/confirm", {
            "candidate_id": book["candidates"][0]["id"], "scope": book["scope"], "reviewer": "검토자", "reason": "서지 대조",
        })["confirmed"]
        make["source_ids"] = [ref for ref in make["source_ids"] if ref != confirmed["source"]["revision_id"]] or make["source_ids"]
        cards = self.write("POST", workflow + "/proposals/preview", make, 201)
        runs = {card["channel"]: card["run"] for card in cards if card["run"]}
        for run in runs.values():
            self.assertEqual([fact["id"] for fact in run["context"]["facts"]], [confirmed["id"]])
            self.assertEqual(run["context"]["sources"][0]["revision_id"], confirmed["source"]["revision_id"])
            message = json.dumps(run["external_messages"], ensure_ascii=False)
            for value in defaults.values():
                self.assertNotIn(value, message)
        self.assertEqual(self.sent, [])
        self.write("POST", workflow + "/proposals/start?launch_package=true", {"requests": [
            {"id": run["id"], "confirmation": run["external_payload_digest"]} for run in runs.values()
        ]})
        done = self.wait(lambda result: all(not item["run"] or item["run"]["status"] in ("succeeded", "failed") for item in result),
                         workflow + "/proposals?launch_package=true")
        runs = {card["channel"]: card["run"] for card in done if card["run"]}
        for run in runs.values():
            self.assertEqual(run["status"], "succeeded", run["error"])
        choices = [{"id": runs["press_request"]["id"]}, {"id": runs["banner21"]["id"], "variant_index": 1}]
        self.write("POST", launch + "/export", {"choices": [{"id": runs["banner21"]["id"]}]}, 409)
        missing = self.client.post(launch + "/export", headers=self.headers, json={"choices": choices[:1]})
        self.assertEqual(missing.status_code, 200)
        with ZipFile(io.BytesIO(missing.content)) as archive:
            document = Document(io.BytesIO(archive.read(archive.namelist()[0])))
            self.assertEqual(document.tables[0].cell(2, 1).text, "확인 필요")
            self.assertEqual(document.tables[0].cell(3, 1).text, "확인 필요")
        details = {**defaults, "press_schedule": "2026-12-19 오전", "attachments": "교재 표지.jpg"}
        exported = self.client.post(launch + "/export", headers=self.headers, json={"choices": choices, "details": details})
        self.assertEqual(exported.status_code, 200, exported.text if exported.status_code != 200 else "")
        with ZipFile(io.BytesIO(exported.content)) as archive:
            self.assertEqual(len(archive.namelist()), 2)
            docx = next(name for name in archive.namelist() if name.endswith(".docx"))
            banner = next(name for name in archive.namelist() if name.endswith(".txt"))
            self.assertIn("21", banner)
            self.assertEqual(archive.read(banner).decode("utf-8-sig").strip(), runs["banner21"]["result"]["variants"][1]["copy"])
            document = Document(io.BytesIO(archive.read(docx)))
            values = {cell.text for row in document.tables[0].rows for cell in row.cells}
            self.assertTrue(set(details.values()) <= values)
        handoff = self.client.post(launch + "/export", headers=self.headers,
                                   json={"choices": choices, "details": details, "handoff": True})
        self.assertEqual(handoff.status_code, 200)
        with ZipFile(io.BytesIO(handoff.content)) as archive:
            checklist = archive.read("검토 전달 목록.txt").decode("utf-8-sig")
            self.assertEqual(len(archive.namelist()), 3)
            self.assertIn("교재 표지.jpg", checklist)
            self.assertIn("출간일", checklist)
            self.assertTrue(any("21" in name and name in checklist for name in archive.namelist()))
        self.write("POST", launch + "/export", {"choices": choices[1:], "handoff": True}, 409)
        self.assertNotIn(work["id"], {item["id"] for item in self.client.get("/api/campaigns").json()})
        campaign = self.write("POST", f"/api/quick/{work['id']}/promote", {
            "title": "실전 수학 출간 홍보", "book_title": "실전 수학", "edition": "초판",
        })
        self.assertEqual(campaign["id"], work["id"])
        self.assertFalse(campaign["ads_enabled"])
        self.assertEqual(self.client.get(f"/api/quick/{work['id']}").status_code, 404)
        self.assertTrue(self.client.get(path + "/documents").json())
        self.assertEqual(next(fact for fact in self.client.get(path + "/facts").json()
                              if fact["field"] == "book_title")["confirmed"]["id"], confirmed["id"])
        self.assertEqual({item["run"]["id"] for item in self.client.get(workflow + "/proposals").json() if item["run"]},
                         {run["id"] for run in runs.values()})

    def test_quick_banner_correction_uses_the_exact_candidate_and_keeps_original_result(self):
        created = self.client.post("/api/quick", headers=self.headers, files={
            "files": ("서지.txt", "교재명: 실전 수학\n문항 수: 120문항\n구성: 상세 해설".encode()),
        }).json()
        version = created["outcomes"][0]["version"]
        path = f"/api/campaigns/{created['work']['id']}"
        workflow = path + "/workflow"
        self.wait(lambda result: bool(result["documents"]), workflow + "/overview")

        def confirm_count(value):
            fact = next(item for item in self.client.get(path + "/facts").json() if item["field"] == "items")
            chosen = next(candidate for candidate in fact["candidates"] if candidate["value"] == value)
            return self.write("POST", path + "/facts/items/confirm", {
                "candidate_id": chosen["id"], "scope": fact["scope"], "reviewer": "검토자", "reason": "서지",
            })["confirmed"]["source"]["revision_id"]

        old = confirm_count("120")
        self.banner_output = {"variants": [
            {"copy": copy, "citations": [old]} for copy in ("해설로 오답 정리", "문제 120문항 실전 대비", "실전 연습과 해설")
        ], "questions": []}
        self.write("PUT", "/api/gpt/settings", {"enabled": True, "approved": True})
        cards = self.write("POST", workflow + "/proposals/preview", {
            "channels": ["banner21"], "provider": "openai", "source_ids": [old], "authorize_sources": True, "launch_package": True,
        }, 201)
        run = next(item["run"] for item in cards if item["channel"] == "banner21")
        self.write("POST", workflow + "/proposals/start?launch_package=true", {"requests": [
            {"id": run["id"], "confirmation": run["external_payload_digest"]},
        ]})
        self.wait(lambda cards: any(item["run"] and item["run"]["status"] == "succeeded" for item in cards), workflow + "/proposals")
        replacement = self.write("POST", path + "/documents/text", {
            "title": "수정 서지", "document_id": version["document_id"], "text": "교재명: 실전 수학\n문항 수: 125문항\n구성: 상세 해설",
        }, 201)["version"]
        self.wait(lambda docs: any(item["id"] == replacement["id"] and item["status"] == "completed"
                                   for doc in docs for item in doc["versions"]), path + "/documents")
        self.write("PATCH", f"{path}/versions/{replacement['id']}", {"activate": True})
        new = confirm_count("125")
        changes = self.client.get(path + "/fact-changes").json()
        changed = next(item for item in changes["impacts"] if item["run_id"] == run["id"] and item["blocks"])
        self.assertEqual(changed["variant_index"], 1)
        saved = self.write("POST", path + "/fact-changes/apply", {"key": changed["key"], "blocks": [0]})
        revision = self.client.get(f"{path}/content/{saved['draft_id']}").json()["revision"]
        self.assertEqual(revision["fields"]["copy"], "문제 125문항 실전 대비")
        self.assertEqual(revision["citations"], [new])
        result = self.client.get(f"{path}/generation/{run['id']}").json()["result"]
        self.assertEqual(result["variants"][1]["copy"], "문제 120문항 실전 대비")
        self.assertEqual(result["applied_variant_index"], 1)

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
            if card["channel"] in {"banner15", "banner21"}:
                variants = card["run"]["result"]["variants"]
                self.assertEqual(len({variant["copy"] for variant in variants}), 3)
                self.assertTrue(all(len(variant["copy"]) <= int(card["channel"][6:]) for variant in variants))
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
        selected = banner["result"]["variants"][1]
        apply_path = f"{self.campaign}/generation/{banner['id']}/apply"
        self.write("POST", apply_path, {"expected_revision_id": banner["base_revision_id"], "variant_index": 3}, 409)
        applied = self.write("POST", apply_path, {"expected_revision_id": banner["base_revision_id"], "variant_index": 1})
        self.assertEqual(applied["revision"]["fields"], {"copy": selected["copy"]})
        self.assertEqual(applied["revision"]["citations"], selected["citations"])
        self.assertEqual(self.client.get(f"{self.campaign}/generation/{banner['id']}").json()["result"]["applied_variant_index"], 1)
        feedback = self.write("POST", self.workflow + "/proposals/banner15/feedback",
                              {"request_id": banner["id"], "text": "해설을 앞세워 간결하게 써 주세요.", "variant_index": 1}, 201)
        latest = self.client.get(self.workflow + "/proposals").json()[2]
        self.assertEqual(latest["previous"]["id"], banner["id"])
        self.assertEqual(feedback["context"]["revision_feedback"]["fields"], {"copy": selected["copy"]})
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
                self.banner_output = {"variants": [{"copy": copy, "citations": citations}], "questions": []}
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
                    self.assertIn("후보 1개", run["result"]["variant_notice"])
                    applied = self.write("POST", f"{self.campaign}/generation/{run['id']}/apply",
                                         {"expected_revision_id": run["base_revision_id"]})
                    self.assertEqual(applied["revision"]["fields"]["copy"], banner_copy)
                    self.assertEqual(applied["validation"]["errors"], [])

        self.banner_output = {"variants": [
            {"copy": banner_copy, "citations": [title_source]},
            {"copy": banner_copy + "!", "citations": [title_source]},
            {"copy": "500문항으로 실전 대비", "citations": [title_source]},
        ], "questions": []}
        preview = self.write("POST", self.workflow + "/proposals/preview", request, 201)[3]["run"]
        self.write("POST", self.workflow + "/proposals/start", {"requests": [
            {"id": preview["id"], "confirmation": preview["external_payload_digest"]}]})
        run = self.wait(lambda items: items[3]["run"]["status"] in ("failed", "succeeded"), self.workflow + "/proposals")[3]["run"]
        self.assertEqual(run["status"], "succeeded", run["error"])
        self.assertEqual(run["result"]["variants"], [{"copy": banner_copy, "citations": [title_source]}])
        self.assertIn("후보 1개", run["result"]["variant_notice"])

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
        self.assertEqual(cards[0]["run"]["status"], "succeeded", cards[0]["run"]["error"])
        self.assertIn("견본 분량에 못 미쳤습니다", cards[0]["run"]["result"]["questions"][0])
