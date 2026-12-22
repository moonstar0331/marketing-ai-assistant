import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from app.api.sessions import COOKIE_NAME, Sessions
from app.config import Settings
from app.db.database import connection
from app.db.workspace import Workspace
from app.main import create_app
from app.services.ollama import Ollama


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.workspace = Workspace(Path(temporary.name))
        self.workspace.initialize()

    def test_original_reused_and_available_after_restart(self):
        first = self.workspace.store_original(io.BytesIO(b"sample document"))
        self.assertEqual(first, self.workspace.store_original(io.BytesIO(b"sample document")))
        reopened = Workspace(self.workspace.directory)
        reopened.initialize()
        original = reopened.directory / "originals" / first[0]
        self.assertEqual(original.read_bytes(), b"sample document")
        self.assertEqual(list(original.parent.iterdir()), [original])
        with connection(reopened.database) as db:
            self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0], "wal")
            self.assertEqual(db.execute("PRAGMA foreign_keys").fetchone()[0], 1)

    def test_resume_skips_completed_units_and_retry_skips_successes(self):
        job = self.workspace.create_job("fixture", ["page:1", "page:2"])
        self.assertEqual(self.workspace.claim_job("fixture"), job)
        self.assertIsNone(self.workspace.claim_job("fixture"))
        self.assertTrue(self.workspace.record_unit(job, "page:1", result={"matches": 1}))
        self.assertFalse(self.workspace.record_unit(job, "page:1", result={"matches": 9}))

        reopened = Workspace(self.workspace.directory)
        reopened.initialize()
        reopened.recover_interrupted_jobs()
        self.assertEqual(reopened.claim_job("fixture"), job)
        self.assertEqual(reopened.pending_units(job), ["page:2"])
        self.assertTrue(reopened.record_unit(job, "page:2", error_code="page_read_error"))
        self.assertEqual(reopened.progress(job), {"status": "partial", "pending": 0, "completed": 1, "failed": 1})
        self.assertTrue(reopened.retry_failed_units(job))
        self.assertEqual(reopened.claim_job("fixture"), job)
        self.assertEqual(reopened.pending_units(job), ["page:2"])
        self.assertTrue(reopened.record_unit(job, "page:2", result={"matches": 2}))
        self.assertEqual(reopened.progress(job), {"status": "completed", "pending": 0, "completed": 2, "failed": 0})

    def test_cancelled_worker_result_is_not_committed(self):
        job = self.workspace.create_job("fixture", ["page:1"])
        self.workspace.claim_job("fixture")
        self.assertTrue(self.workspace.cancel_job(job))
        self.assertFalse(self.workspace.record_unit(job, "page:1", result={"matches": 1}))
        self.assertEqual(self.workspace.progress(job)["status"], "cancelled")


class BrowserTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        directory = Path(temporary.name)
        static = directory / "web"
        static.mkdir()
        (static / "index.html").write_text("<title>Fixture</title>", encoding="utf-8")
        (static / "assets").mkdir()
        self.origin = "http://127.0.0.1:8765"
        self.workspace = Workspace(directory / "data")
        settings = Settings(self.origin, self.workspace.directory, static, "http://127.0.0.1:1", "local", "embedding")
        self.client = self.enterContext(TestClient(create_app(settings), base_url=self.origin))

    def test_browser_routes_do_not_replace_api_errors(self):
        for path in ("/", "/campaigns", "/campaigns/new", "/campaigns/example", "/settings"):
            result = self.client.get(path)
            self.assertEqual(result.status_code, 200)
            self.assertIn("<title>Fixture</title>", result.text)
        self.assertEqual(self.client.get("/api/health").json(), {"state": "ready"})
        self.assertEqual(self.client.get("/api/missing").status_code, 404)
        self.assertEqual(self.client.get("/api/status").status_code, 401)

    def test_browser_ticket_host_origin_csrf_and_logout(self):
        self.assertEqual(self.client.get("/api/health", headers={"Host": "invalid.example"}).status_code, 400)
        ticket = Sessions(self.workspace.database).issue_ticket()
        headers = {"Origin": self.origin}
        wrong = self.client.post("/api/session", json={"ticket": ticket}, headers={"Origin": "https://other.example"})
        self.assertEqual(wrong.status_code, 403)
        response = self.client.post("/api/session", json={"ticket": ticket}, headers=headers)
        self.assertEqual(response.status_code, 200)
        cookie = response.headers["Set-Cookie"]
        self.assertIn(COOKIE_NAME, cookie)
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=strict", cookie)
        self.assertEqual(self.client.get("/api/session").json(), response.json())
        self.assertEqual(self.client.post("/api/session", json={"ticket": ticket}, headers=headers).status_code, 401)
        self.assertEqual(self.client.delete("/api/session", headers=headers).status_code, 403)
        headers["X-CSRF-Token"] = response.json()["csrfToken"]
        self.assertEqual(self.client.delete("/api/session", headers={**headers, "Origin": "https://other.example"}).status_code, 403)
        self.assertEqual(self.client.delete("/api/session", headers=headers).status_code, 204)
        self.assertEqual(self.client.get("/api/status").status_code, 401)

    def test_expired_browser_ticket_is_rejected(self):
        ticket = Sessions(self.workspace.database).issue_ticket()
        with connection(self.workspace.database) as db, db:
            db.execute("UPDATE browser_tickets SET expires_at = 0")
        self.assertEqual(self.client.post("/api/session", json={"ticket": ticket}, headers={"Origin": self.origin}).status_code, 401)


class ModelConnectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_ollama_increases_output_space_for_long_instagram_posts(self):
        settings = Settings("http://127.0.0.1:8765", Path("data"), Path("web"), "http://ollama:11434", "local:small", "local:embed")
        options = []

        def respond(request):
            options.append(json.loads(request.content)["options"])
            return httpx.Response(200, json={"message": {"content": "{}"}})

        client_class = httpx.AsyncClient
        with patch("app.services.ollama.httpx.AsyncClient", side_effect=lambda **config: client_class(**config, transport=httpx.MockTransport(respond))):
            ollama = Ollama(settings)
            await ollama.generate([], {"properties": {"fields": {"properties": {"title1": {}, "hashtags": {}}}}})
            await ollama.generate([], {"properties": {"fields": {"properties": {"title5": {}, "hashtags": {}}}}})
        self.assertEqual(options, [{"num_ctx": 4096, "num_predict": 1000, "temperature": 0},
                                   {"num_ctx": 6144, "num_predict": 2400, "temperature": 0}])

    async def test_probe_uses_local_models_and_validates_response_shape(self):
        settings = Settings("http://127.0.0.1:8765", Path("data"), Path("web"), "http://ollama:11434", "local:small", "local:embed")
        calls = []

        def respond(request):
            calls.append(request.url.path)
            self.assertEqual(request.url.host, "ollama")
            if request.url.path == "/api/tags":
                return httpx.Response(200, json={"models": [{"name": settings.generation_model}, {"name": settings.embedding_model}]})
            if request.url.path == "/api/chat":
                payload = json.loads(request.content)
                self.assertEqual(payload["model"], settings.generation_model)
                self.assertEqual(payload["options"]["num_ctx"], 4096)
                self.assertEqual(payload["format"]["required"], ["item_count"])
                return httpx.Response(200, json={"message": {"content": '{"item_count":120}'}, "load_duration": 1000000000})
            if request.url.path == "/api/embed":
                self.assertEqual(json.loads(request.content)["model"], settings.embedding_model)
                return httpx.Response(200, json={"embeddings": [[0.2, 0.3], [0.1, 0.4]]})
            self.assertEqual(request.url.path, "/api/ps")
            return httpx.Response(200, json={"models": []})

        client_class = httpx.AsyncClient
        with patch("app.services.ollama.httpx.AsyncClient", side_effect=lambda **settings: client_class(**settings, transport=httpx.MockTransport(respond))):
            result = await Ollama(settings).probe(4096)
        self.assertEqual(result["generation"]["value"], {"item_count": 120})
        self.assertEqual(result["generation"]["load_seconds"], 1)
        self.assertEqual(result["embedding"]["dimension"], 2)
        self.assertEqual(calls, ["/api/tags", "/api/chat", "/api/ps", "/api/embed", "/api/ps"])


if __name__ == "__main__":
    unittest.main()
