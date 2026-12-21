import asyncio
import io
import json
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from threading import Event
from unittest.mock import PropertyMock, patch
from uuid import uuid4
from zipfile import ZipFile

import httpx
from docx import Document
from fastapi.testclient import TestClient

from app.api.sessions import Sessions
from app.config import Settings
from app.db.catalog import Catalog, now
from app.db.database import connection, transaction
from app.db.documents import Documents
from app.db.recovery import Recovery
from app.db.workspace import Workspace
from app.main import create_app
from app.services.ingestion import Ingestion
from app.services.ollama import Ollama
from app.services.openai_api import OpenAI
from app.services.review_handoff import confirmed_claim_warning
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

        async def status(_ollama):
            return {"state": "models_missing" if self.local_ready else "unavailable", "missing": ["embedding-test"]}

        # Keep workers idle so the tests can advance document extraction at an exact step.
        self.enterContext(patch.object(Ollama, "status", status))
        self.client = TestClient(self.app(), base_url=ORIGIN)
        self.addCleanup(self.client.close)
        self.headers = self.login(self.client, self.workspace)
        self.catalog = Catalog(self.workspace.database)
        self.path = "/api/campaigns/" + self.catalog.create_quick("교재 출간 준비")["id"]

    def app(self, settings=None):
        async def local(messages, schema):
            self.calls.append(("local", messages))
            return self.reply(schema), {"input_tokens": 17}

        def external(request):
            payload = json.loads(request.content)
            self.calls.append(("openai", payload["input"]))
            output = self.reply(payload["text"]["format"]["schema"])
            return httpx.Response(200, json={"status": "completed", "output": [{"type": "message", "role": "assistant",
                "content": [{"type": "output_text", "text": json.dumps(output)}]}]})

        return create_app(settings or self.settings, embedding_provider=embed, generator=local,
                          openai_transport=httpx.MockTransport(external))

    def login(self, client, workspace):
        ticket = Sessions(workspace.database).issue_ticket()
        session = client.post("/api/session", headers={"Origin": ORIGIN}, json={"ticket": ticket})
        session.raise_for_status()
        return {"Origin": ORIGIN, "X-CSRF-Token": session.json()["csrfToken"]}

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

    def execution_input(self, source, provider="local", outputs=None):
        return {"request_key": str(uuid4()), "outputs": outputs or ["press_request", "banner21"],
                "provider": provider, "source_ids": [source]}

    def create_execution(self, inputs, code=201):
        return self.call(self.path + "/agent/runs", inputs, code=code)

    def execution_path(self, execution):
        return f"{self.path}/agent/runs/{execution['id']}"

    def approve_execution(self, execution, code=200, confirm=True):
        return self.call(self.execution_path(execution) + "/confirm", {"requests": [
            {"id": item["run"]["id"], "confirmation": item["run"]["external_payload_digest"] if confirm else None}
            for item in execution["proposals"]
        ]}, code=code)

    def handoff(self, execution, choices, *, details=None, reviewed=True, code=200):
        response = self.client.post(self.execution_path(execution) + "/handoff", headers=self.headers, json={
            "choices": choices, "details": details or {}, "review_confirmed": reviewed,
        })
        self.assertEqual(response.status_code, code, response.text if response.is_error else "")
        return response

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

    def test_execution_creation_and_confirmation_are_idempotent(self):
        source, _ = self.prepare_generation()
        inputs = self.execution_input(source)
        with ThreadPoolExecutor(max_workers=2) as pool:
            executions = list(pool.map(self.create_execution, [inputs, inputs]))
        run = executions[0]
        self.assertEqual(executions[1], run)
        self.assertEqual(self.create_execution({**inputs, "request_key": str(uuid4())}), run)
        self.create_execution({**inputs, "outputs": ["banner21"]}, code=409)
        self.assertEqual(self.approve_execution(run)["status"], "running")
        self.assertEqual(self.approve_execution(run)["status"], "running")
        with connection(self.workspace.database) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM agent_runs").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT count(*) FROM agent_run_steps").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT count(*) FROM generation_requests").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT count(*) FROM draft_revisions").fetchone()[0], 2)
        other = self.catalog.create_quick("다른 빠른 작업")
        self.assertEqual(self.client.get(f"/api/campaigns/{other['id']}/agent/runs/{run['id']}").status_code, 404)
        path = self.execution_path(run)
        cancelled = self.call(path + "/cancel", {})
        self.assertEqual(cancelled["status"], "cancelled")
        self.assertEqual({item["run"]["status"] for item in cancelled["proposals"]}, {"cancelled"})
        self.assertEqual(self.call(path + "/cancel", {}), cancelled)
        self.approve_execution(run, code=409)
        self.assertEqual(self.calls, [])

    def test_completed_channel_survives_process_restart_and_only_failed_channel_retries(self):
        source, _ = self.prepare_generation()
        reply = self.reply

        def fail_banner(schema):
            if "copy" in schema["properties"]["fields"]["required"]:
                raise ValueError("malformed model reply")
            return reply(schema)

        with patch.object(self, "reply", fail_banner), self.client:
            run = self.create_execution(self.execution_input(source))
            self.approve_execution(run)
            press, banner = self.wait_for_runs([item["run"] for item in run["proposals"]])
            self.assertEqual((press["status"], banner["status"]), ("succeeded", "failed"))
        path = self.execution_path(run)
        with TestClient(self.app(), base_url=ORIGIN) as restarted:
            self.client = restarted
            self.headers = self.login(restarted, self.workspace)
            self.assertEqual(restarted.get(self.path + "/agent/runs").json()[0]["id"], run["id"])
            resumed = restarted.get(path).json()
            self.assertEqual(resumed["status"], "needs_attention")
            self.assertEqual(resumed["proposals"][0]["run"]["result"], press["result"])
            retry = {"request_key": str(uuid4()), "request_id": banner["id"]}
            prepared = self.call(path + "/steps/banner21/retry", retry)
            self.assertEqual(self.call(path + "/steps/banner21/retry", retry), prepared)
            self.call(path + "/steps/banner21/retry", {**retry, "request_key": str(uuid4())}, code=409)
            self.assertEqual(prepared["proposals"][1]["attempt"], 2)
            self.assertEqual(prepared["proposals"][0]["attempt"], 1)
            self.approve_execution(prepared)
            retried = self.wait_for_runs([prepared["proposals"][1]["run"]])[0]
            self.assertEqual(retried["status"], "succeeded")
            self.assertEqual(restarted.get(path).json()["status"], "review_ready")
        self.assertEqual([model for model, _ in self.calls], ["local", "local", "local"])

    def test_gpt_backup_restore_requires_new_consent_and_keeps_dispatch_marker(self):
        source, sources = self.prepare_generation()
        for revision in sources:
            self.allow_external(revision)
        run = self.create_execution(self.execution_input(source, "openai"))
        self.approve_execution(run)
        sent = run["proposals"][0]["run"]
        # Simulate the persisted boundary after dispatch but before the response was saved.
        with transaction(self.workspace.database) as db:
            db.execute("UPDATE generation_requests SET status = 'running', external_dispatched_at = ? WHERE id = ?",
                       (now(), sent["id"]))
        archive = Recovery(self.workspace).backup()
        restored = Workspace(self.workspace.directory.parent / "restored")
        Recovery(restored).queue(archive)
        with TestClient(self.app(replace(self.settings, data_dir=restored.directory)), base_url=ORIGIN) as restarted:
            self.client = restarted
            self.headers = self.login(restarted, restored)
            path = self.execution_path(run)
            recovered = restarted.get(path).json()
            first, second = recovered["proposals"]
            self.assertEqual(recovered["status"], "needs_attention")
            self.assertEqual({first["run"]["status"], second["run"]["status"]}, {"failed"})
            self.assertTrue(first["run"]["external_dispatched_at"])
            self.assertIsNone(second["run"]["external_dispatched_at"])
            self.approve_execution(run, code=409)
            self.call("/api/gpt/settings", {"enabled": True, "approved": True}, method="PUT")
            retry = self.call(path + "/steps/banner21/retry", {"request_key": str(uuid4()), "request_id": second["run"]["id"]})
            self.assertEqual(retry["proposals"][1]["run"]["status"], "preview")
            self.assertIsNone(retry["proposals"][1]["run"]["external_dispatched_at"])
            self.assertEqual(self.calls, [])

    def test_local_connection_retry_is_limited_to_one_call_per_attempt(self):
        source, _ = self.prepare_generation()
        with patch.object(self, "reply", side_effect=httpx.ConnectError("Ollama unavailable")), self.client:
            run = self.create_execution(self.execution_input(source, outputs=["banner21"]))
            self.approve_execution(run)
            failed = self.wait_for_runs([run["proposals"][0]["run"]])[0]
            state = self.client.get(self.execution_path(run)).json()
            self.assertEqual(failed["status"], "failed")
            self.assertEqual(state["proposals"][0]["attempt"], 1)
            self.assertTrue(state["proposals"][0]["local_retried"])
        self.assertEqual([model for model, _ in self.calls], ["local", "local"])

    def test_quick_upload_to_agent_handoff_zip_uses_the_reviewed_banner_candidate(self):
        uploaded = self.client.post("/api/quick", headers=self.headers, files={
            "files": ("교재 서지.txt", "교재명: 실전 수학\n판본: 초판\n출간일: 2026-12-10\n교재 구성: 모의고사와 해설".encode()),
        }).raise_for_status().json()
        work_id = uploaded["work"]["id"]
        self.path = f"/api/campaigns/{work_id}"
        self.extract_documents()
        book = self.confirm("book_title", "실전 수학")["confirmed"]
        self.confirm("edition", "초판")
        self.confirm("release", "2026-12-10")
        self.call("/api/gpt/settings", {"enabled": True, "approved": True}, method="PUT")
        for item in self.client.get(self.path + "/generation/options").json()["sources"]:
            self.allow_external(item["revision_id"])
        goal = "보도자료 요청서와 21자 배너"
        self.assertEqual(self.plan(goal)["status"], "ready")
        with self.client:
            execution = self.create_execution({**self.execution_input(book["source"]["revision_id"], "openai"), "goal": goal})
            self.approve_execution(execution)
            press, banner = self.wait_for_runs([item["run"] for item in execution["proposals"]])
        self.assertEqual({press["status"], banner["status"]}, {"succeeded"})
        choices = [{"id": press["id"]}, {"id": banner["id"], "variant_index": 1}]
        self.handoff(execution, choices, reviewed=False, code=409)
        self.handoff(execution, [{"id": banner["id"]}], code=409)
        details = {"department": "출판기획팀", "contact": "실무 담당자", "press_schedule": "2026-12-19 오전", "attachments": "교재 표지.jpg"}
        before = self.snapshot()
        archive = self.handoff(execution, choices, details=details)
        self.assertEqual(archive.headers["content-type"], "application/zip")
        with ZipFile(io.BytesIO(archive.content)) as package:
            self.assertEqual(set(package.namelist()), {"보도자료 요청서.docx", "배너 21자.txt", "검토 전달 목록.txt"})
            self.assertEqual(package.read("배너 21자.txt").decode("utf-8-sig").strip(), banner["result"]["variants"][1]["copy"])
            word = Document(io.BytesIO(package.read("보도자료 요청서.docx")))
            self.assertTrue(set(details.values()) <= {cell.text for row in word.tables[0].rows for cell in row.cells})
            self.assertIn("교재 표지.jpg", package.read("검토 전달 목록.txt").decode("utf-8-sig"))
        with ZipFile(io.BytesIO(self.handoff(execution, choices[1:]).content)) as package:
            self.assertEqual(set(package.namelist()), {"배너 21자.txt", "검토 전달 목록.txt"})
            self.assertNotIn("요청 부서", package.read("검토 전달 목록.txt").decode("utf-8-sig"))
        self.assertEqual(self.snapshot(), before)
        self.assertNotIn(work_id, {campaign["id"] for campaign in self.client.get("/api/campaigns").json()})
        question = self.call(self.path + "/generation", {"purpose": "question", "provider": "openai",
                             "question": press["followup_questions"][0], "previous_request_id": press["id"]}, code=201)
        self.assertEqual(question["status"], "preview")
        self.assertEqual(question["context"]["conversation"][0]["question"], press["context"]["question"])
        self.assertEqual([model for model, _ in self.calls], ["openai", "openai"])

    def test_handoff_exports_only_the_current_reviewed_edited_revision(self):
        source, _ = self.prepare_generation()
        with self.client:
            execution = self.create_execution(self.execution_input(source, outputs=["press_request"]))
            self.approve_execution(execution)
            run = self.wait_for_runs([execution["proposals"][0]["run"]])[0]
        applied = self.call(f"{self.path}/generation/{run['id']}/apply", {"expected_revision_id": run["base_revision_id"]})
        draft_path = f"{self.path}/content/{applied['id']}"
        revision = applied["revision"]
        fields = {**revision["fields"], "title": "실전 수학 출간 안내 편집 완료", "department": "편집부",
                  "contact": "교재 담당자", "attachments": "편집부 표지.png"}
        edit = {"expected_revision_id": revision["id"], "fields": fields, "rules": revision["rules"], "citations": revision["citations"]}
        latest = self.call(draft_path, edit, method="PUT")["revision"]["id"]
        choice = [{"id": run["id"], "revision_id": latest}]
        self.handoff(execution, choice, code=409)
        self.call(draft_path + "/review", {"expected_revision_id": latest, "state": "reviewed"})
        form = {key: fields[key] for key in ("department", "contact", "attachments")}
        with ZipFile(io.BytesIO(self.handoff(execution, choice, details=form).content)) as package:
            word = Document(io.BytesIO(package.read("보도자료 요청서.docx")))
            self.assertTrue(any(fields["title"] in paragraph.text for paragraph in word.paragraphs))
            self.assertIn("편집부 표지.png", package.read("검토 전달 목록.txt").decode("utf-8-sig"))
        with ZipFile(io.BytesIO(self.handoff(execution, choice, details={**form, "attachments": ""}).content)) as package:
            self.assertNotIn("편집부 표지.png", package.read("검토 전달 목록.txt").decode("utf-8-sig"))
        self.call(draft_path, {**edit, "expected_revision_id": latest, "fields": {**fields, "title": "실전 수학 다시 편집"}}, method="PUT")
        self.handoff(execution, choice, code=409)

    def test_handoff_blocks_replaced_supplemental_source_and_unconfirmed_item_count(self):
        source, _ = self.prepare_generation()
        supplemental = self.add_text("구성 안내", "문항 수: 120문항\n해설을 참고해 놓친 문항의 풀이를 확인합니다.")
        self.extract_documents()
        self.call(f"{self.path}/versions/{supplemental['id']}", {"approved": True}, method="PATCH")
        extra_id = next(item["revision_id"] for item in self.client.get(self.path + "/generation/options").json()["sources"]
                        if item["version_id"] == supplemental["id"])
        reply = self.reply

        def mention_count(schema):
            result = reply(schema)
            result["fields"]["body"] += " 교재에는 120문항을 수록했습니다."
            result["citations"] = schema["properties"]["citations"]["items"]["enum"]
            return result

        inputs = self.execution_input(source, outputs=["press_request"])
        inputs["source_ids"].append(extra_id)
        with patch.object(self, "reply", mention_count), self.client:
            execution = self.create_execution(inputs)
            self.approve_execution(execution)
            run = self.wait_for_runs([execution["proposals"][0]["run"]])[0]
        self.assertEqual(run["status"], "succeeded", run["error"])
        self.assertIn("문항 수", self.handoff(execution, [{"id": run["id"]}], code=409).json()["detail"])

        with self.client:
            clean = self.create_execution({**inputs, "request_key": str(uuid4())})
            self.approve_execution(clean)
            run = self.wait_for_runs([clean["proposals"][0]["run"]])[0]
        self.handoff(clean, [{"id": run["id"]}])
        updated = self.add_text("구성 변경", "해설에서 틀린 이유를 확인합니다.", supplemental["document_id"])
        self.extract_documents()
        self.call(f"{self.path}/versions/{updated['id']}", {"activate": True, "approved": True}, method="PATCH")
        delivery = self.client.get(self.execution_path(clean)).json()["proposals"][0]["delivery"]
        self.assertIn("원문이 교체", delivery["variants"][0]["issue"])
        self.assertIn("원문이 교체", self.handoff(clean, [{"id": run["id"]}], code=409).json()["detail"])
        self.assertEqual(self.client.get(f"{self.path}/workflow/proposals/{run['id']}/docx").status_code, 409)

    def test_handoff_checks_release_date_in_copy_and_leaves_request_schedule_separate(self):
        facts = [{"field": "release", "value": "2026-12-10"}]
        self.assertFalse(confirmed_claim_warning("press_request", {
            "body": "교재는 12월 10일 출간한다.", "press_schedule": "2026-12-08 오전 보도 희망",
        }, facts))
        self.assertIn("출간일", confirmed_claim_warning("press_request", {"body": "2026. 12. 11. 출간한다."}, facts))
        self.assertIn("출간일", confirmed_claim_warning("banner21", {"copy": "12월 10일 출간"}, []))
