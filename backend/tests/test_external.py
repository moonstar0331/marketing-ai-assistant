import json
import tempfile
import time
import unittest
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from app.api.sessions import Sessions
from app.config import Settings
from app.ingestion.worker import extract
from app.main import create_app

ORIGIN = "http://127.0.0.1:8765"
KEY = "sk-test-0123456789abcdef"


async def embed(texts):
    return [[1.0, 0.0] for _ in texts]


async def extract_here(path, format, unit):
    return {"blocks": extract(path, format, int(unit))}


class ExternalGptTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.sent = []
        self.local_calls = 0
        self.reply = None

        async def local(messages, schema):
            self.local_calls += 1
            raise OSError("local model is down")

        def handle(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            self.sent.append((request, body))
            schema = body["text"]["format"]["schema"]["properties"]
            if self.reply is not None:
                output = self.reply
            elif "variants" in schema:
                source = schema["variants"]["items"]["properties"]["citations"]["items"]["enum"][0]
                output = {"variants": [{"copy": copy, "citations": [source]}
                                       for copy in ("교재 안내", "한걸음 수학 만나기", "수학 공부 시작")], "questions": []}
            else:
                output = {"fields": {key: "교재 안내" for key in schema["fields"]["required"]},
                          "citations": [schema["citations"]["items"]["enum"][0]], "questions": []}
            return httpx.Response(200, json={
                "status": "completed", "usage": {"input_tokens": 11, "output_tokens": 7},
                "output": [{"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": json.dumps(output)}]}],
            })

        self.key_file = self.root / "keys" / "openai_api_key"
        self.key_file.parent.mkdir()
        self.key_file.write_text(KEY, encoding="utf-8")
        settings = Settings(ORIGIN, self.root / "data", self.root / "static", "http://127.0.0.1:1", "local-test", "embed-test",
                            "gpt-test", self.key_file)
        self.settings = settings
        self.client = self.enterContext(TestClient(create_app(
            settings, embedding_provider=embed, extractor=extract_here, generator=local,
            openai_transport=httpx.MockTransport(handle)), base_url=ORIGIN))
        self.headers = {"Origin": ORIGIN}
        ticket = Sessions(settings.data_dir / "workspace.sqlite3").issue_ticket()
        login = self.client.post("/api/session", headers=self.headers, json={"ticket": ticket})
        self.headers["X-CSRF-Token"] = login.json()["csrfToken"]

    def write(self, method, path, body=None, code=200):
        response = self.client.request(method, path, json=body, headers=self.headers)
        self.assertEqual(response.status_code, code, response.text)
        return response.json()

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
            self.write("PATCH", path + f"/versions/{document['versions'][0]['id']}", {"approved": True})
        fact = next(item for item in self.client.get(path + "/facts").json() if item["field"] == "book_title")
        candidate = next(item for item in fact["candidates"] if item["value"] == "한걸음 수학")
        self.write("POST", path + "/facts/book_title/confirm", {
            "candidate_id": candidate["id"], "scope": fact["scope"], "reviewer": "교재 담당자", "reason": "편집부 원문 대조"})
        draft = self.write("POST", path + "/content", {"channel": "banner15"}, code=201)
        return path, draft, candidate

    def enable(self):
        self.write("PUT", "/api/gpt/settings", {"enabled": True, "approved": True})

    def preview(self, path, draft, candidate, code=201, **extra):
        return self.write("POST", path + "/generation", {
            "purpose": "draft", "draft_id": draft["id"], "provider": "openai", "candidate_ids": [candidate["id"]],
            **extra}, code=code)

    def allow_sources(self, path):
        sources = self.client.get(path + "/generation/options").json()["sources"]
        self.assertTrue(sources)
        for item in sources:
            self.write("PUT", path + f"/gpt/source/{item['revision_id']}", {"allowed": True})
        return [item["revision_id"] for item in sources]

    def wait(self, path, request_id):
        for _ in range(120):
            run = next(item for item in self.client.get(path + "/generation").json() if item["id"] == request_id)
            if run["status"] not in ("queued", "running"):
                return run
            time.sleep(.05)
        self.fail("요청 시간이 초과되었습니다.")

    def test_activation_needs_approval_and_a_usable_key_file(self):
        status = self.client.get("/api/gpt/settings").json()
        self.assertEqual((status["enabled"], status["configured"], status["available"]), (False, True, False))
        self.write("PUT", "/api/gpt/settings", {"enabled": True, "approved": False}, code=409)
        self.assertFalse(self.client.get("/api/gpt/settings").json()["enabled"])
        self.enable()
        self.assertTrue(self.client.get("/api/gpt/settings").json()["available"])

    def test_key_file_inside_app_storage_is_rejected(self):
        inside = self.settings.data_dir / "key"
        inside.write_text(KEY, encoding="utf-8")
        settings = Settings(ORIGIN, self.settings.data_dir, self.settings.static_dir, "http://127.0.0.1:1", "local-test",
                            "embed-test", "gpt-test", inside)
        from app.services.openai_api import OpenAI
        self.assertFalse(OpenAI(settings).configured())
        self.assertFalse(OpenAI(Settings(ORIGIN, self.settings.data_dir, self.settings.static_dir, "http://127.0.0.1:1", "l", "e",
                                         "not-a-gpt-name", self.key_file)).configured())

    def test_external_requests_are_blocked_until_enabled_and_sources_are_allowed(self):
        path, draft, candidate = self.demo()
        self.preview(path, draft, candidate, code=409)
        self.enable()
        self.preview(path, draft, candidate, code=409)  # excerpts behind the confirmed fact are not allowed yet
        self.assertEqual(self.sent, [])

    def test_press_recommendations_for_gpt_use_only_the_approved_source_pool(self):
        path, _, _ = self.demo()
        options = self.client.get(path + "/generation/options").json()
        self.assertGreaterEqual(len(options["press_source_ids"]), 2)
        self.assertEqual(options["external_press_source_ids"], [])
        source = options["press_source_ids"][-1]
        self.write("PUT", path + f"/gpt/source/{source}", {"allowed": True})
        options = self.client.get(path + "/generation/options").json()
        self.assertEqual(options["external_press_source_ids"], [source])
        self.assertEqual(options["external_source_ids"], [source])
        self.assertEqual(self.sent, [])
        self.write("PUT", path + f"/gpt/source/{source}", {"allowed": False})
        self.assertEqual(self.client.get(path + "/generation/options").json()["external_press_source_ids"], [])

    def test_confirmed_payload_is_sent_once_with_store_disabled_and_result_is_validated(self):
        path, draft, candidate = self.demo()
        self.enable()
        self.allow_sources(path)
        preview = self.preview(path, draft, candidate)
        self.assertEqual((preview["provider"], preview["model"]), ("openai", "gpt-test"))
        self.assertTrue(any("한걸음 수학" in message["content"] for message in preview["external_messages"]))
        prefix = path + f"/generation/{preview['id']}"
        self.write("POST", prefix + "/start", code=409)
        self.write("POST", prefix + "/start", {"external_confirmation": "0" * 64}, code=409)
        self.assertEqual(self.sent, [])
        self.write("POST", prefix + "/start", {"external_confirmation": preview["external_payload_digest"]})
        run = self.wait(path, preview["id"])
        self.assertEqual(run["status"], "succeeded", run["error"])
        self.assertEqual(len(run["result"]["variants"]), 3)
        self.assertEqual(len(self.sent), 1)
        request, body = self.sent[0]
        self.assertEqual(request.headers["authorization"], f"Bearer {KEY}")
        self.assertIs(body["store"], False)
        self.assertEqual(str(request.url), "https://api.openai.com/v1/responses")
        self.assertNotIn(KEY, json.dumps(run))
        self.assertEqual(run["usage"], {"input_tokens": 11, "output_tokens": 7})
        # a second start of the same request is refused and nothing more is sent
        self.write("POST", prefix + "/start", {"external_confirmation": preview["external_payload_digest"]}, code=409)
        self.assertEqual(len(self.sent), 1)

    def test_revoking_a_source_after_preview_stops_the_dispatch(self):
        path, draft, candidate = self.demo()
        self.enable()
        revisions = self.allow_sources(path)
        preview = self.preview(path, draft, candidate)
        self.write("PUT", path + f"/gpt/source/{revisions[0]}", {"allowed": False})
        self.write("POST", path + f"/generation/{preview['id']}/start",
                   {"external_confirmation": preview["external_payload_digest"]}, code=409)
        self.assertEqual(self.sent, [])

    def test_turning_gpt_off_cancels_unsent_previews_and_local_failure_never_falls_back(self):
        path, draft, candidate = self.demo()
        self.enable()
        self.allow_sources(path)
        preview = self.preview(path, draft, candidate)
        self.write("PUT", "/api/gpt/settings", {"enabled": False})
        cancelled = next(item for item in self.client.get(path + "/generation").json() if item["id"] == preview["id"])
        self.assertEqual(cancelled["status"], "cancelled")
        local = self.write("POST", path + "/generation", {
            "purpose": "draft", "draft_id": draft["id"], "provider": "local", "candidate_ids": [candidate["id"]]}, code=201)
        self.write("POST", path + f"/generation/{local['id']}/start")
        run = self.wait(path, local["id"])
        self.assertEqual(run["status"], "failed")
        self.assertEqual((self.local_calls, self.sent), (1, []))

    def test_campaign_memo_is_sent_only_when_allowed_and_unchanged(self):
        path, draft, candidate = self.demo()
        self.enable()
        self.allow_sources(path)
        campaign_id = path.rsplit("/", 1)[1]
        campaign = self.write("GET", path)
        self.write("PATCH", path, {"title": campaign["title"], "notes": "내부 협의 메모", "deadline": campaign["deadline"]})
        self.preview(path, draft, candidate, code=409, include_memo=True)
        memo = self.write("GET", path + "/gpt/memo")
        self.write("PUT", path + "/gpt/memo", {"allowed": True, "sha": memo["sha"]})
        preview = self.preview(path, draft, candidate, include_memo=True)
        self.assertTrue(any("내부 협의 메모" in message["content"] for message in preview["external_messages"]))
        self.write("PATCH", path, {"title": campaign["title"], "notes": "바뀐 메모", "deadline": campaign["deadline"]})
        self.assertFalse(self.write("GET", path + "/gpt/memo")["allowed"])
        self.write("POST", path + f"/generation/{preview['id']}/start",
                   {"external_confirmation": preview["external_payload_digest"]}, code=409)
        self.assertEqual(self.sent, [])
        self.assertTrue(campaign_id)

    def test_unapproved_reference_draft_blocks_the_request(self):
        path, draft, candidate = self.demo()
        self.enable()
        self.allow_sources(path)
        other = self.write("POST", path + "/content", {"channel": "banner15"}, code=201)
        self.preview(path, draft, candidate, code=409, related_revision_id=other["current_revision_id"])
        self.write("PUT", path + f"/gpt/draft/{other['current_revision_id']}", {"allowed": True})
        self.preview(path, draft, candidate, related_revision_id=other["current_revision_id"])

    def test_restoring_a_backup_leaves_gpt_disabled(self):
        self.enable()
        import sqlite3
        from contextlib import closing
        from app.db.recovery import _clear_browser_access
        _clear_browser_access(self.settings.data_dir / "workspace.sqlite3")
        with closing(sqlite3.connect(self.settings.data_dir / "workspace.sqlite3")) as db:
            self.assertEqual(db.execute("SELECT enabled FROM external_settings").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
