import json
import tempfile
import time
import unittest
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from app.api.sessions import Sessions
from app.config import Settings
from app.main import create_app
from test_external import KEY, ORIGIN, extract_here

THREADS = "/api/gpt/threads"
ANSWER = "대상 독자는 고등학교 3학년입니다. 원문에서 과목과 출간일을 확인해 주세요."


class GPTWorkspaceTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        key = root / "key"
        key.write_text(KEY)
        self.sent = []
        self.interrupt = False
        settings = Settings(ORIGIN, root / "data", root / "static", "http://127.0.0.1:1", "unused", "unused", "gpt-test", key)
        self.client = self.enterContext(TestClient(create_app(settings, extractor=extract_here,
            openai_transport=httpx.MockTransport(self.remote)), base_url=ORIGIN))
        ticket = Sessions(settings.data_dir / "workspace.sqlite3").issue_ticket()
        session = self.client.post("/api/session", headers={"Origin": ORIGIN}, json={"ticket": ticket})
        self.headers = {"Origin": ORIGIN, "X-CSRF-Token": session.json()["csrfToken"]}

    def remote(self, request):
        self.assertEqual(str(request.url), "https://api.openai.com/v1/responses")
        self.sent.append(json.loads(request.content))
        events = [{"type": "response.output_item.added", "output_index": 0, "item": {"phase": "commentary"}},
                  {"type": "response.output_text.delta", "output_index": 0, "delta": "중간 안내"},
                  {"type": "response.output_text.delta", "output_index": 1, "delta": ANSWER[:6]}]
        if not self.interrupt:
            events += [{"type": "response.output_text.delta", "output_index": 1, "delta": ANSWER[6:]},
                       {"type": "response.completed", "response": {"status": "completed", "output": [
                           {"type": "message", "role": "assistant", "phase": "commentary", "content": [{"type": "output_text", "text": "중간 안내"}]},
                           {"type": "message", "role": "assistant", "phase": "final_answer", "content": [{"type": "output_text", "text": ANSWER}]}]}}]
        return httpx.Response(200, text="".join(f"data: {json.dumps(event)}\n\n" for event in events))

    def change(self, method, path, body=None, status=200):
        response = self.client.request(method, path, headers=self.headers, json=body)
        self.assertEqual(response.status_code, status, response.text)
        return response

    def enable(self):
        self.change("PUT", "/api/gpt/settings", {"enabled": True, "approved": True})

    def thread(self, campaign_id=None):
        return THREADS + "/" + self.change("POST", THREADS, {"campaign_id": campaign_id}, 201).json()["id"]

    def send(self, path, data, confirmation):
        response = self.change("POST", path + "/send", {**data, "confirmation": confirmation})
        return [json.loads(line) for line in response.text.splitlines()]

    def test_preview_then_stream_retry_and_history_without_local_models(self):
        path = self.thread()
        data = {"question": "교재 발행일과 학습 대상을 정리해줘.", "include_history": True}
        self.change("POST", path + "/preview", data, 409)
        self.enable()
        preview = self.change("POST", path + "/preview", data).json()
        self.assertEqual(self.sent, [])
        self.assertEqual(self.send(path, data | {"question": "다른 질문"}, preview["confirmation"])[-1]["type"], "error")
        self.assertEqual(self.sent, [])
        self.interrupt = True
        self.assertEqual([event["type"] for event in self.send(path, data, preview["confirmation"])], ["delta", "error"])
        self.assertEqual(self.client.get(path).json()["messages"], [])
        self.interrupt = False
        events = self.send(path, data, preview["confirmation"])
        self.assertEqual([item["type"] for item in events], ["delta", "delta", "completed"])
        self.assertEqual(self.client.get(path).json()["messages"][-1]["content"], ANSWER)
        self.assertTrue(self.client.get(path).json()["suggestions"])
        self.assertEqual(self.send(path, data, preview["confirmation"])[-1]["type"], "error")
        next_question = {"question": "방금 답변을 짧게 써줘.", "include_history": True}
        next_preview = self.change("POST", path + "/preview", next_question).json()
        self.assertEqual([item["role"] for item in next_preview["messages"]], ["user", "assistant", "user"])
        self.assertEqual(next_preview["messages"][1]["phase"], "final_answer")
        self.assertEqual(self.send(path, next_question, next_preview["confirmation"])[-1]["type"], "completed")
        self.assertEqual(self.sent[-1]["input"], next_preview["messages"])

    def test_import_deduplicates_and_keeps_original_link_local(self):
        campaign = self.change("POST", "/api/campaigns", {"title": "신간", "book_title": "교재", "edition": "초판"}, 201).json()["id"]
        links = f"/api/campaigns/{campaign}/gpt-links"
        self.change("POST", links, {"title": "위조 주소", "url": "https://chatgpt.com.example.org/c/123"}, 409)
        self.change("POST", links, {"title": "원본", "url": "https://chatgpt.com/g/g-p-123/project?tracking=1"}, 204)
        self.assertEqual(self.client.get(links).json()[0]["url"], "https://chatgpt.com/g/g-p-123/project")
        imported = {"title": "기존 대화", "imported_id": "export-123", "project": "교재 홍보", "campaign_id": campaign,
                    "messages": [{"role": "user", "content": "비공개 기존 문의"}, {"role": "assistant", "content": "기존 답변"}]}
        first = self.change("POST", "/api/gpt/import", imported, 201).json()
        again = self.change("POST", "/api/gpt/import", imported, 201).json()
        self.assertTrue(first["created"])
        self.assertEqual(again, {"id": first["id"], "created": False})
        self.assertEqual(self.sent, [])
        self.enable()
        path = f"{THREADS}/{first['id']}"
        preview = self.change("POST", path + "/preview", {"question": "새 질문"}).json()
        self.assertEqual(preview["messages"], [{"role": "user", "content": "새 질문"}])

    def test_source_permission_rechecked_before_send_and_draft_keeps_provenance(self):
        campaign = self.change("POST", "/api/demo", status=201).json()["id"]
        campaign_path = f"/api/campaigns/{campaign}"
        for _ in range(80):
            files = self.client.get(campaign_path + "/documents").json()
            version = next((item["versions"][0] for item in files if item["versions"][0]["status"] == "completed"), None)
            if version:
                break
            time.sleep(.05)
        else:
            self.fail("가상 교재의 자료 처리가 끝나지 않았습니다.")
        self.change("PATCH", campaign_path + f"/versions/{version['id']}", {"approved": True})
        search = self.client.get(campaign_path + "/search", params={"q": "문항", "semantic": True}).json()
        self.assertEqual(search["mode"], "keywords_fallback")
        self.assertTrue(search["hits"])
        source = self.client.get(campaign_path + "/generation/options").json()["sources"][0]["revision_id"]
        starter = self.change("POST", campaign_path + "/content", {"channel": "press_request"}, 201).json()
        created = self.change("POST", campaign_path + f"/content/{starter['id']}/press-starter", {
            "expected_revision_id": starter["current_revision_id"],
        }).json()
        self.assertTrue(created["revision"]["citations"])
        self.assertEqual(self.sent, [])
        permission = campaign_path + f"/gpt/source/{source}"
        self.enable()
        path = self.thread(campaign)
        data = {"question": "선택한 발췌를 요약해줘.", "source_ids": [source]}
        self.change("POST", path + "/preview", data, 409)
        self.change("PUT", permission, {"allowed": True})
        preview = self.change("POST", path + "/preview", data).json()
        self.change("PUT", permission, {"allowed": False})
        self.assertEqual(self.send(path, data, preview["confirmation"])[-1]["type"], "error")
        self.assertEqual(self.sent, [])
        self.change("PUT", permission, {"allowed": True})
        result = self.send(path, data, preview["confirmation"])[-1]["value"]
        message = result["messages"][-1]
        draft = self.change("POST", campaign_path + "/content", {"channel": "press_request"}, 201).json()
        endpoint = path + f"/messages/{message['id']}/draft"
        apply = {"draft_id": draft["id"], "expected_revision_id": draft["current_revision_id"], "field": "body"}
        self.change("POST", endpoint, apply)
        self.change("POST", endpoint, apply, 409)
        updated = self.client.get(campaign_path + f"/content/{draft['id']}").json()
        self.assertEqual(updated["revision"]["fields"]["body"], ANSWER)
        self.assertEqual(updated["revision"]["citations"], [source])
        self.assertEqual(updated["state"], "writing")
        self.change("PUT", permission, {"allowed": False})
        self.change("POST", path + "/preview", {"question": "이어서", "include_history": True}, 409)
