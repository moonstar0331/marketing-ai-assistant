import json
import tempfile
import time
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app.api.sessions import Sessions
from app.config import Settings
from app.main import create_app
from app.services.chatgpt_signin import ISSUER, RESOURCE
from test_external import ORIGIN, embed, extract_here


class ChatGPTSignInTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.settings = Settings(ORIGIN, root / "data", root / "static", "http://127.0.0.1:1", "local", "embed")
        self.client_id = "oaiapp_test_registration"
        self.private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.jwk = jwt.algorithms.RSAAlgorithm.to_jwk(self.private.public_key(), as_dict=True)
        self.jwk["kid"] = "test-signing-key"
        self.nonce = ""
        self.scope = "openid offline_access chatgpt.tokens.use.direct resource.invoke"
        self.requests = []
        self.client = self.enterContext(TestClient(create_app(self.settings, extractor=extract_here,
                                        embedding_provider=embed, openai_transport=httpx.MockTransport(self.remote)), base_url=ORIGIN))
        ticket = Sessions(self.settings.data_dir / "workspace.sqlite3").issue_ticket()
        response = self.client.post("/api/session", json={"ticket": ticket}, headers={"Origin": ORIGIN})
        self.headers = {"Origin": ORIGIN, "X-CSRF-Token": response.json()["csrfToken"]}

    def remote(self, request):
        self.requests.append(request)
        if request.url.path.endswith("/oauth/token"):
            fields = parse_qs(request.content.decode())
            self.assertEqual(fields["client_id"], [self.client_id])
            self.assertEqual(fields["resource"], [RESOURCE])
            if fields["grant_type"] == ["refresh_token"]:
                self.assertEqual(fields["refresh_token"], ["first-refresh-token"])
                return httpx.Response(200, json={"access_token": "renewed-access-token", "refresh_token": "rotated-refresh-token", "expires_in": 3600})
            self.assertEqual(fields["redirect_uri"], [ORIGIN + "/auth/chatgpt/callback"])
            self.assertTrue(fields["code_verifier"])
            claims = {"iss": ISSUER, "aud": self.client_id, "iat": int(time.time()), "exp": int(time.time()) + 300,
                      "sub": "synthetic-account", "nonce": self.nonce, "email": "synthetic@example.test"}
            token = jwt.encode(claims, self.private, algorithm="RS256", headers={"kid": "test-signing-key"})
            return httpx.Response(200, json={"id_token": token, "access_token": "first-access-token", "scope": self.scope,
                                             "refresh_token": "first-refresh-token", "expires_in": 10, "token_type": "Bearer"})
        if request.url.path.endswith("/jwks.json"):
            return httpx.Response(200, json={"keys": [self.jwk]})
        if request.url.path == "/v1/models":
            self.assertEqual(request.headers["Authorization"], "Bearer renewed-access-token")
            return httpx.Response(200, json={"models": [{"slug": "gpt-test-chatgpt", "visibility": "list", "display_name": "GPT Test"},
                                                        {"slug": "gpt-test-second", "visibility": "list", "display_name": "GPT Second"},
                                                        {"slug": "invisible-model", "visibility": "hidden"}]})
        if request.url.path == "/v1/responses":
            body = json.loads(request.content)
            self.assertNotIn("max_output_tokens", body)
            self.assertEqual(request.headers["Authorization"], "Bearer renewed-access-token")
            if "text" in body:
                schema = body["text"]["format"]["schema"]["properties"]
                source = schema["variants"]["items"]["properties"]["citations"]["items"]["enum"][0]
                result = json.dumps({"variants": [{"copy": copy, "citations": [source]}
                                                  for copy in ("교재 안내", "교재 미리 보기", "새 교재 만나기")], "questions": []})
            else:
                self.assertFalse(body["store"])
                self.assertTrue(body["stream"])
                self.assertTrue(body["instructions"])
                self.assertNotIn("previous_response_id", body)
                result = "신간 교재의 학습 대상을 확인해 주세요."
            event = {"type": "response.completed", "response": {"status": "completed", "output": [
                {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": result}]}]}}
            return httpx.Response(200, headers={"Content-Type": "text/event-stream"},
                                  text=f"event: response.completed\r\ndata: {json.dumps(event)}\r\n\r\n")
        self.assertEqual(request.url.path, "/api/accounts/oauth/revoke")
        self.assertEqual(parse_qs(request.content.decode())["token"], ["rotated-refresh-token"])
        return httpx.Response(200)

    def start(self, client_id=None):
        response = self.client.post("/api/gpt/chatgpt/authorize", json={"client_id": client_id}, headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        url = urlsplit(response.json()["url"])
        self.assertEqual((url.netloc, url.path), ("auth.openai.com", "/api/accounts/authorize"))
        self.assertIn("SameSite=lax", response.headers["Set-Cookie"])
        values = {key: value[0] for key, value in parse_qs(url.query).items()}
        self.nonce = values["nonce"]
        return values

    def callback(self, state, **extra):
        response = self.client.get("/auth/chatgpt/callback", params={"state": state, "code": "synthetic-code", **extra}, follow_redirects=False)
        self.assertEqual(response.status_code, 303)
        return response.headers["Location"]

    def test_signed_in_account_can_start_a_chat_without_campaign_or_local_model(self):
        login = self.start()
        self.assertIn("chatgpt=first", self.callback(login["state"], client_id=self.client_id))
        self.assertEqual(self.client.post("/api/gpt/chatgpt/models", json={"model": "gpt-test-chatgpt"}, headers=self.headers).status_code, 200)
        self.assertEqual(self.client.put("/api/gpt/settings", json={"enabled": True, "approved": True}, headers=self.headers).status_code, 200)
        thread = self.client.post("/api/gpt/threads", json={"title": "교재 문의"}, headers=self.headers).json()["id"]
        path = f"/api/gpt/threads/{thread}"
        prompt = {"question": "신간 교재 질문에서 먼저 확인할 것은?"}
        preview = self.client.post(path + "/preview", json=prompt, headers=self.headers).json()
        result = self.client.post(path + "/send", json={**prompt, "confirmation": preview["confirmation"]}, headers=self.headers)
        event = json.loads(result.text)
        self.assertEqual(event["type"], "completed", result.text)
        self.assertEqual(event["value"]["messages"][-1]["content"], "신간 교재의 학습 대상을 확인해 주세요.")

    def test_reject_wrong_state_bad_nonce_and_unapproved_scope(self):
        first = self.start()
        self.assertIn("chatgpt=expired", self.callback("bad-state", client_id=self.client_id))
        self.assertEqual(self.requests, [])
        self.nonce = "incorrect-provider-nonce"
        self.assertIn("chatgpt=failed", self.callback(first["state"], client_id=self.client_id))
        self.assertIn("chatgpt=expired", self.callback(first["state"], client_id=self.client_id))
        second = self.start()
        self.scope = "openid profile"
        self.assertIn("chatgpt=ineligible", self.callback(second["state"], client_id=self.client_id))
        self.assertIsNone(self.client.get("/api/gpt/settings").json()["chatgpt"]["active"])

    def test_sign_in_select_models_and_stream_only_after_consent(self):
        login = self.start()
        self.assertEqual(login["client_id"], "dynamic_agent_client")
        self.assertIn("chatgpt=first", self.callback(login["state"], client_id=self.client_id))
        status = self.client.post("/api/gpt/chatgpt/models", json={}, headers=self.headers).json()
        self.assertEqual(status["models"], [{"id": "gpt-test-chatgpt", "label": "GPT Test"},
                                            {"id": "gpt-test-second", "label": "GPT Second"}])
        self.assertFalse(status["settings"]["enabled"])
        self.assertNotIn("renewed-access-token", json.dumps(status))
        self.client.put("/api/gpt/settings", json={"enabled": True, "approved": True}, headers=self.headers).raise_for_status()
        campaign = self.client.post("/api/campaigns", json={"book_title": "교재", "edition": "가상", "title": "검증"}, headers=self.headers).json()
        path = f"/api/campaigns/{campaign['id']}"
        added = self.client.post(path + "/documents/text", json={"title": "출판 자료", "text": "도서명: 교재"}, headers=self.headers).json()["version"]
        for _ in range(100):
            if self.client.get(path + "/documents").json()[0]["versions"][0]["status"] == "completed":
                break
            time.sleep(.05)
        self.client.patch(path + f"/versions/{added['id']}", json={"approved": True}, headers=self.headers).raise_for_status()
        revision = self.client.get(path + "/generation/options").json()["sources"][0]["revision_id"]
        self.client.put(path + f"/gpt/source/{revision}", json={"allowed": True}, headers=self.headers).raise_for_status()
        draft = self.client.post(path + "/content", json={"channel": "banner15"}, headers=self.headers).json()
        request_body = {"purpose": "draft", "provider": "openai", "draft_id": draft["id"], "source_ids": [revision]}
        preview = self.client.post(path + "/generation", json=request_body, headers=self.headers).json()
        request_url = path + "/generation/" + preview["id"]
        self.assertEqual(self.client.post(request_url + "/start", headers=self.headers).status_code, 409)
        self.assertFalse(any(request.url.path == "/v1/responses" for request in self.requests))
        self.client.post(request_url + "/start", json={"external_confirmation": preview["external_payload_digest"]}, headers=self.headers).raise_for_status()
        for _ in range(100):
            run = self.client.get(request_url).json()
            if run["status"] not in {"queued", "running"}:
                break
            time.sleep(.05)
        self.assertEqual(run["status"], "succeeded", run["error"])
        self.assertEqual(len(run["result"]["variants"]), 3)
        payloads = [json.loads(request.content) for request in self.requests if request.url.path == "/v1/responses"]
        self.assertEqual(len(payloads), 1)
        self.assertIs(payloads[0]["store"], False)
        self.assertIs(payloads[0]["stream"], True)
        self.assertEqual(payloads[0]["instructions"], preview["external_messages"][0]["content"])
        self.assertEqual(payloads[0]["input"], preview["external_messages"][1:])
        stale = self.client.post(path + "/generation", json=request_body, headers=self.headers).json()
        self.client.post("/api/gpt/chatgpt/models", json={"model": "gpt-test-second"}, headers=self.headers).raise_for_status()
        self.assertEqual(self.client.post(path + f"/generation/{stale['id']}/start",
                         json={"external_confirmation": stale["external_payload_digest"]}, headers=self.headers).status_code, 409)
        self.assertEqual(sum(request.url.path == "/v1/responses" for request in self.requests), 1)
        disconnected = self.client.delete("/api/gpt/chatgpt", headers=self.headers).json()
        self.assertTrue(disconnected["revoked"])
        self.assertFalse(disconnected["settings"]["enabled"])
        credentials = (self.settings.data_dir / ".chatgpt" / "credentials.json").read_text(encoding="utf-8")
        self.assertNotIn("rotated-refresh-token", credentials)
        returning = self.start(self.client_id)
        self.assertEqual(returning["ext_agent_host_id"], login["ext_agent_host_id"])
        self.assertEqual(returning["client_id"], self.client_id)
        self.assertNotIn("agent_name_hint", returning)
