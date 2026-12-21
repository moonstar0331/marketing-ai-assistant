import asyncio
import tempfile
import unittest
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from app.api.sessions import Sessions
from app.config import Settings
from app.db.catalog import Catalog
from app.db.database import connection
from app.db.documents import Documents
from app.db.workspace import Workspace
from app.main import create_app
from app.services.ingestion import Ingestion
from test_external import KEY, ORIGIN, extract_here


class AgentPlanTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        key = root / "api-key"
        key.write_text(KEY, encoding="utf-8")
        self.settings = Settings(ORIGIN, root / "data", root / "static", "http://127.0.0.1:1",
                                 "local-test", "embedding-test", "gpt-test", key)
        self.workspace = Workspace(self.settings.data_dir)
        self.workspace.initialize()
        self.calls = []

        async def local(*_):
            self.calls.append("Ollama")
            raise AssertionError("The planner must not call a local model")

        def external(_):
            self.calls.append("GPT")
            raise AssertionError("The planner must not call GPT")

        # Keep workers idle so the tests can advance document extraction at an exact step.
        self.client = TestClient(create_app(self.settings, embedding_provider=local, generator=local,
                                            openai_transport=httpx.MockTransport(external)), base_url=ORIGIN)
        self.addCleanup(self.client.close)
        ticket = Sessions(self.workspace.database).issue_ticket()
        session = self.client.post("/api/session", headers={"Origin": ORIGIN}, json={"ticket": ticket})
        self.headers = {"Origin": ORIGIN, "X-CSRF-Token": session.json()["csrfToken"]}
        self.catalog = Catalog(self.workspace.database)
        self.path = "/api/campaigns/" + self.catalog.create_quick("교재 출간 준비")["id"]

    def call(self, path, body, method="POST", code=200):
        response = self.client.request(method, path, json=body, headers=self.headers)
        self.assertEqual(response.status_code, code, response.text)
        return response.json()

    def plan(self, goal="", outputs=None):
        return self.call(self.path + "/agent/plan", {"goal": goal, "outputs": outputs or []})

    def add_text(self, title, text, document_id=None):
        return self.call(self.path + "/documents/text", {"title": title, "text": text, "document_id": document_id},
                         code=201)["version"]

    def extract_documents(self):
        ingestion = Ingestion(Documents(self.workspace), extract_here)
        while asyncio.run(ingestion.run_next()):
            pass

    def confirm(self, field, value):
        facts = self.client.get(self.path + "/facts").json()
        fact = next(item for item in facts if item["field"] == field)
        candidate = next(item for item in fact["candidates"] if item["value"] == value)
        return self.call(self.path + f"/facts/{field}/confirm", {
            "candidate_id": candidate["id"], "scope": fact["scope"], "reviewer": "교재 담당자", "reason": "원문 대조",
        })

    def snapshot(self):
        with connection(self.workspace.database) as db:
            return list(db.iterdump())

    def test_routes_goal_and_asks_when_outputs_are_unclear(self):
        for goal, expected in (
            ("보도자료 요청서와 21자 배너를 준비해 줘", ["press_request", "banner21"]),
            ("배너 15자/21자 만들어 줘", ["banner15", "banner21"]),
            ("15자와 21자 배너", ["banner15", "banner21"]),
        ):
            with self.subTest(goal=goal):
                result = self.plan(goal)
                self.assertEqual([output["id"] for output in result["outputs"]], expected)
                self.assertEqual([step["id"] for step in result["steps"]], ["materials", "facts", *expected, "review"])
        for goal, selected in (("홍보를 도와줘", []), ("배너", []), ("배너 50자", []),
                               ("보도자료를 써줘", []), ("요청서 말고 15자 배너", []), ("배너 21자", ["banner15"])):
            with self.subTest(goal=goal):
                result = self.plan(goal, selected)
                self.assertEqual(result["status"], "choose_outputs")
                self.assertEqual(result["steps"], [])
        self.assertEqual(self.plan("배너를 부탁해", ["banner15"])["status"], "needs_materials")

    def test_waits_for_processing_then_shows_both_release_sources(self):
        goal = "요청서와 15자 배너"
        self.assertEqual(self.plan(goal)["status"], "needs_materials")
        first = self.add_text("공급 안내", "교재명: 실전 수학\n판본: 초판\n출간일: 2026-12-10\n수록 문항 수: 120문항")
        self.assertEqual(self.plan(goal)["status"], "processing_materials")
        self.add_text("출간 일정", "교재명: 실전 수학\n판본: 초판\n출간일: 2026-12-12\n교재 구성: 모의고사")
        self.extract_documents()
        self.confirm("book_title", "실전 수학")
        self.confirm("edition", "초판")
        # A new version still awaiting activation stays outside the plan.
        self.add_text("교체 예정", "교재명: 실전 수학\n판본: 초판\n출간일: 2026-12-24", first["document_id"])
        result = self.plan(goal)
        self.assertEqual(result["status"], "needs_review")
        self.assertIn("출간일", result["message"])
        release = next(fact for fact in result["facts"] if fact["field"] == "release")
        self.assertEqual(release["state"], "conflict")
        self.assertEqual({(item["value"], item["source"]["filename"]) for item in release["candidates"]},
                         {("2026-12-10", "공급 안내.txt"), ("2026-12-12", "출간 일정.txt")})
        self.assertTrue(all(item["source"]["locator"]["start"] for item in release["candidates"]))

    def test_excludes_other_editions_and_preserves_existing_editorial_state(self):
        self.add_text("초판", "교재명: 실전 수학\n판본: 초판\n출간일: 2026-12-10\n특장점: 문항별 상세 해설\n수록 문항 수: 120문항")
        self.add_text("개정판", "교재명: 실전 수학\n판본: 개정판\n출간일: 2026-12-12\n특장점: 개정판전용해설\n수록 문항 수: 135문항")
        self.extract_documents()
        selection = ["press_request", "banner21"]
        blocked = self.plan(outputs=selection)
        self.assertIn("판본", blocked["message"])
        self.assertFalse(blocked["highlights"])
        book = self.confirm("book_title", "실전 수학")["confirmed"]
        self.confirm("edition", "초판")
        self.confirm("release", "2026-12-10")
        draft = self.call(self.path + "/content", {"channel": "banner15"}, code=201)
        self.call(self.path + "/generation", {"purpose": "draft", "provider": "local", "draft_id": draft["id"],
                                               "candidate_ids": [book["id"]]}, code=201)
        self.call("/api/gpt/settings", {"enabled": True, "approved": True}, method="PUT")
        before = self.snapshot()
        plan = self.plan(outputs=selection)
        self.assertEqual(plan["status"], "ready")
        self.assertEqual(self.plan(outputs=selection), plan)
        self.assertGreater(plan["excluded_sources"], 0)
        self.assertTrue(plan["highlights"])
        self.assertEqual({source["filename"] for source in plan["highlights"]}, {"초판.txt"})
        self.assertNotIn("개정판전용해설", plan["keywords"])
        release = next(fact for fact in plan["facts"] if fact["field"] == "release")
        self.assertTrue(next(item for item in release["candidates"] if item["value"] == "2026-12-12")["other_edition"])
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.calls, [])

    def test_requires_local_session_and_limits_plan_to_active_quick_work(self):
        endpoint = self.path + "/agent/plan"
        with TestClient(create_app(self.settings), base_url=ORIGIN) as anonymous:
            self.assertEqual(anonymous.post(endpoint, headers=self.headers, json={}).status_code, 401)
        self.assertEqual(self.client.post(endpoint, headers={"Origin": ORIGIN}, json={}).status_code, 403)
        self.call(endpoint, {"outputs": ["press"]}, code=422)
        self.call(endpoint, {"goal": "x" * 501}, code=422)
        campaign = self.call("/api/campaigns", {"title": "다른 업무", "book_title": "다른 교재", "edition": "초판"}, code=201)
        self.call(f"/api/campaigns/{campaign['id']}/agent/plan", {}, code=404)
        self.assertEqual(self.client.delete(self.path, headers=self.headers).status_code, 204)
        self.call(endpoint, {}, code=404)
