import asyncio
import json
import tempfile
import time
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import PropertyMock, patch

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
from app.services.ollama import Ollama
from app.services.openai_api import OpenAI
from test_external import KEY, ORIGIN, embed, extract_here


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
        self.local_ready = True

        async def local(messages, schema):
            self.calls.append(("local", messages))
            return self.reply(schema), {"input_tokens": 17}

        def external(request):
            payload = json.loads(request.content)
            self.calls.append(("openai", payload["input"]))
            output = self.reply(payload["text"]["format"]["schema"])
            return httpx.Response(200, json={"status": "completed", "output": [{"type": "message", "role": "assistant",
                "content": [{"type": "output_text", "text": json.dumps(output)}]}]})

        async def status(_ollama):
            return {"state": "models_missing" if self.local_ready else "unavailable", "missing": ["embedding-test"]}

        # Keep workers idle so the tests can advance document extraction at an exact step.
        self.enterContext(patch.object(Ollama, "status", status))
        self.client = TestClient(create_app(self.settings, embedding_provider=embed, generator=local,
                                            openai_transport=httpx.MockTransport(external)), base_url=ORIGIN)
        self.addCleanup(self.client.close)
        ticket = Sessions(self.workspace.database).issue_ticket()
        session = self.client.post("/api/session", headers={"Origin": ORIGIN}, json={"ticket": ticket})
        self.headers = {"Origin": ORIGIN, "X-CSRF-Token": session.json()["csrfToken"]}
        self.catalog = Catalog(self.workspace.database)
        self.path = "/api/campaigns/" + self.catalog.create_quick("교재 출간 준비")["id"]

    @staticmethod
    def reply(schema):
        shape = schema["properties"]
        if "variants" in shape:
            citations = shape["variants"]["items"]["properties"]["citations"]["items"]["enum"]
            return {"variants": [{"copy": copy, "citations": [citations[0]]} for copy in (
                "실전 수학 한 권으로", "해설로 오답 정리", "모의고사로 실전 점검",
            )], "questions": []}
        values = {"title": "실전 수학 모의고사 출간", "lead": "모의고사와 해설을 담은 실전 수학 교재가 출간을 준비합니다.",
                  "body": "교재는 모의고사와 해설로 구성했습니다. 모의고사로 문제 유형을 살피고 해설을 참고해 놓친 풀이를 점검할 수 있습니다.",
                  "closing": "", "copy": "실전 수학 한 권으로"}
        citations = shape["citations"]["items"]["enum"]
        return {"fields": {key: values[key] for key in shape["fields"]["required"]},
                "citations": [citations[0]], "questions": []}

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

    def prepare_generation(self):
        self.add_text("서지", "교재명: 실전 수학\n판본: 초판\n출간일: 2026-12-10\n교재 구성: 모의고사와 해설")
        self.extract_documents()
        book = self.confirm("book_title", "실전 수학")["confirmed"]
        self.confirm("edition", "초판")
        self.confirm("release", "2026-12-10")
        self.call("/api/gpt/settings", {"enabled": True, "approved": True}, method="PUT")
        options = self.client.get(self.path + "/generation/options").json()
        return book["source"]["revision_id"], [item["revision_id"] for item in options["sources"]]

    def allow_external(self, revision_id, allowed=True):
        self.call(f"{self.path}/gpt/source/{revision_id}", {"allowed": allowed}, method="PUT")

    def model_options(self, outputs=None):
        return self.call(self.path + "/agent/models", {"outputs": outputs or ["press_request", "banner21"]})

    def proposal_previews(self, provider, source_id, outputs=None, code=201):
        result = self.call(self.path + "/agent/preview", {
            "outputs": outputs or ["press_request", "banner21"], "provider": provider, "source_ids": [source_id],
        }, code=code)
        return [item["run"] for item in result if item["run"]] if code == 201 else result

    def start_proposals(self, runs, confirm=True, code=200):
        return self.call(self.path + "/workflow/proposals/start?agent_workflow=true&launch_package=true", {
            "requests": [{"id": run["id"], "confirmation": run["external_payload_digest"] if confirm else None} for run in runs],
        }, code=code)

    def wait_for_runs(self, runs):
        for _ in range(120):
            results = [self.client.get(f"{self.path}/generation/{run['id']}").json() for run in runs]
            if all(result["status"] not in {"preview", "queued", "running"} for result in results):
                return results
            time.sleep(.05)
        self.fail(f"Agent generation did not finish: {results}")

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

    def test_recommendation_uses_connection_and_external_permissions(self):
        source, sources = self.prepare_generation()
        before = self.snapshot()
        result = self.model_options()
        self.assertEqual(result["recommended"], "local")
        self.assertIn("전송", result["models"][1]["reason"])
        self.assertEqual(self.snapshot(), before)
        self.proposal_previews("openai", source, code=409)
        for revision in sources:
            self.allow_external(revision)
        self.assertIsNone(self.model_options()["recommended"])
        self.local_ready = False
        self.assertEqual(self.model_options()["recommended"], "openai")
        self.assertEqual(self.calls, [])

    def test_both_models_use_same_confirmed_facts_and_only_gpt_needs_consent(self):
        source, sources = self.prepare_generation()
        for revision in sources:
            self.allow_external(revision)
        with self.client:
            local = self.proposal_previews("local", source)
            self.start_proposals(local, confirm=False)
            self.assertEqual({result["status"] for result in self.wait_for_runs(local)}, {"succeeded"})
            self.assertEqual(self.model_options()["recommended"], "local")
            external = self.proposal_previews("openai", source)
            self.assertEqual([run["context"]["facts"] for run in local], [run["context"]["facts"] for run in external])
            self.assertTrue(all(run["external_messages"] and run["context"]["external_account_label"] == "API 키 연결"
                                for run in external))
            self.start_proposals(external, confirm=False, code=409)
            self.assertEqual([model for model, _ in self.calls], ["local", "local"])
            self.start_proposals(external)
            results = self.wait_for_runs(external)
            self.assertEqual({result["status"] for result in results}, {"succeeded"})
            self.assertEqual(len(next(run for run in results if run["context"]["channel"] == "banner21")["result"]["variants"]), 3)
            self.assertEqual([model for model, _ in self.calls], ["local", "local", "openai", "openai"])

    def test_changes_to_key_model_account_and_sources_invalidate_gpt_preview(self):
        source, sources = self.prepare_generation()
        for revision in sources:
            self.allow_external(revision)
        runs = self.proposal_previews("openai", source)
        self.settings.openai_key_file.write_text("sk-test-different-key-9876", encoding="utf-8")
        self.assertIn("API 키", self.start_proposals(runs, code=409)["detail"])
        runs = self.proposal_previews("openai", source)
        with patch.object(OpenAI, "model", new_callable=PropertyMock, return_value="gpt-other"):
            self.assertIn("계정 또는 모델", self.start_proposals(runs, code=409)["detail"])
        with patch.object(OpenAI, "binding", new_callable=PropertyMock, return_value="chatgpt:changed-account"):
            self.assertIn("계정 또는 모델", self.start_proposals(runs, code=409)["detail"])
        self.allow_external(source, False)
        self.assertIn("전송 승인", self.start_proposals(runs, code=409)["detail"])
        other = self.catalog.create_quick("다른 교재")
        self.call(f"/api/campaigns/{other['id']}/documents/text", {"title": "다른 자료", "text": "교재명: 다른 수학"}, code=201)
        self.extract_documents()
        evidence = self.client.get(f"/api/campaigns/{other['id']}/facts").json()
        foreign = next(item for item in evidence if item["field"] == "book_title")["candidates"][0]["source"]["revision_id"]
        self.proposal_previews("openai", foreign, code=409)
        self.assertEqual(self.calls, [])

    def test_revoking_permission_after_queueing_stops_dispatch(self):
        source, sources = self.prepare_generation()
        for revision in sources:
            self.allow_external(revision)
        authorization = OpenAI.authorization
        started, revoked = Event(), Event()

        async def delay_authorization(client, binding, model):
            credential = await authorization(client, binding, model)
            started.set()
            if not await asyncio.to_thread(revoked.wait, 5):
                raise AssertionError("The test did not revoke the permission")
            return credential

        with patch.object(OpenAI, "authorization", delay_authorization), self.client:
            runs = self.proposal_previews("openai", source, ["banner21"])
            self.start_proposals(runs)
            try:
                self.assertTrue(started.wait(5))
                self.allow_external(source, False)
            finally:
                revoked.set()
            result = self.wait_for_runs(runs)[0]
            self.assertEqual(result["status"], "failed")
            self.assertIn("전송 승인", result["error"])
            self.assertIsNone(result["external_dispatched_at"])
            self.assertEqual(self.calls, [])

    def test_agent_generation_rejects_out_of_scope_citations_before_apply(self):
        source, _ = self.prepare_generation()
        with patch.object(self, "reply", return_value={"fields": {"copy": "실전 수학"}, "citations": [99999], "questions": []}), self.client:
            runs = self.proposal_previews("local", source, ["banner21"])
            self.start_proposals(runs, confirm=False)
            failed = self.wait_for_runs(runs)[0]
        self.assertEqual(failed["status"], "failed")
        self.assertIsNone(failed["result"])
        self.call(f"{self.path}/generation/{failed['id']}/apply", {"expected_revision_id": failed["base_revision_id"]}, code=409)
