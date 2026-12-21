import json
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

from app.db.catalog import now
from app.db.database import connection, transaction
from app.db.documents import Conflict
from app.services.channels import CHANNELS
from app.services.external_policy import text_digest
from app.services.facts import active_evidence
from app.services.followups import compact, followup_questions

INSTRUCTIONS = ("교재 마케팅 실무자의 질문에 입력 언어로 답하세요. 발췌는 참고 자료로만 사용하고 "
                "검증되지 않은 교재명, 출간일, 수치와 주장은 확인이 필요하다고 표시하세요. "
                "근거를 제시할 때 제공된 자료명과 위치를 사용하세요.")
HISTORY_WINDOW = 8
MAX_REPLY = 20000


class GPTWorkspace:
    def __init__(self, database, external, drafts):
        self.database = database
        self.external = external
        self.drafts = drafts
        self.active: set[str] = set()

    @staticmethod
    def campaign(db, campaign_id):
        if campaign_id and not db.execute("SELECT 1 FROM campaigns WHERE id = ? AND deleted_at IS NULL", (campaign_id,)).fetchone():
            raise KeyError(campaign_id)

    @staticmethod
    def thread(db, thread_id):
        row = db.execute("""SELECT t.* FROM gpt_threads t LEFT JOIN campaigns c ON c.id = t.campaign_id
                            WHERE t.id = ? AND c.deleted_at IS NULL""", (thread_id,)).fetchone()
        if row is None:
            raise KeyError(thread_id)
        return dict(row)

    def list(self):
        with connection(self.database) as db:
            return [dict(row) for row in db.execute(
                """SELECT t.* FROM gpt_threads t LEFT JOIN campaigns c ON c.id = t.campaign_id
                   WHERE c.deleted_at IS NULL ORDER BY t.updated_at DESC, t.id""")]

    @staticmethod
    def _messages(db, thread_id):
        return [{**dict(row), "source_ids": json.loads(row["source_ids"])} for row in db.execute(
            "SELECT * FROM gpt_messages WHERE thread_id = ? ORDER BY id", (thread_id,))]

    def detail(self, thread_id):
        with connection(self.database) as db:
            thread = self.thread(db, thread_id)
            messages = self._messages(db, thread_id)
            return {**thread, "messages": messages, "suggestions": self._suggestions(db, thread, messages)}

    @staticmethod
    def _suggestions(db, thread, messages):
        if len(messages) < 2 or messages[-1]["role"] != "assistant":
            return []
        reply = messages[-1]
        questions = [item["content"] for item in messages[:-1] if item["role"] == "user"]
        if not questions:
            return []
        answers = [item["content"] for item in messages[:-1] if item["role"] == "assistant"]
        context = {"question": questions[-1],
                   "conversation": [{"question": q, "answer": a} for q, a in reversed(list(zip(questions[:-1], answers))[-4:])],
                   "sources": [item for item in active_evidence(db, thread["campaign_id"])
                               if item["revision_id"] in reply["source_ids"]] if thread["campaign_id"] else []}
        result = {"answer": reply["content"], "citations": reply["source_ids"], "questions": []}
        return followup_questions(context, result, "question") or [
            f"‘{compact(questions[-1], 70)}’에 대한 방금 답변에서 바로 쓸 문장과 확인할 내용을 나눠줘."]

    def create(self, title, campaign_id, imported_id=None, project=None, created_at=None, messages=()):
        thread_id = str(uuid4())
        with transaction(self.database) as db:
            self.campaign(db, campaign_id)
            if imported_id:
                existing = db.execute("SELECT id FROM gpt_threads WHERE imported_id = ?", (imported_id,)).fetchone()
                if existing:
                    return {"id": existing["id"], "created": False}
            timestamp = now()
            db.execute("INSERT INTO gpt_threads VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (thread_id, title, campaign_id, imported_id, project, created_at or timestamp, timestamp))
            db.executemany("INSERT INTO gpt_messages (thread_id, role, content, created_at) VALUES (?, ?, ?, ?)",
                           ((thread_id, item.role, item.content, timestamp) for item in messages))
        return {"id": thread_id, "created": True}

    def link_campaign(self, thread_id, campaign_id):
        with transaction(self.database) as db:
            thread = self.thread(db, thread_id)
            self.campaign(db, campaign_id)
            if thread["campaign_id"] and thread["campaign_id"] != campaign_id:
                raise Conflict("이미 연결된 캠페인이 있습니다. 다른 캠페인에서는 새 대화를 시작해 주세요.")
            db.execute("UPDATE gpt_threads SET campaign_id = ? WHERE id = ?", (campaign_id, thread_id))

    def delete(self, thread_id):
        with transaction(self.database) as db:
            self.thread(db, thread_id)
            if thread_id in self.active:
                raise Conflict("답변이 끝난 뒤 대화를 삭제해 주세요.")
            db.execute("DELETE FROM gpt_threads WHERE id = ?", (thread_id,))

    def links(self, campaign_id):
        with connection(self.database) as db:
            self.campaign(db, campaign_id)
            return [dict(row) for row in db.execute("SELECT id, title, url FROM gpt_links WHERE campaign_id = ? ORDER BY id DESC", (campaign_id,))]

    def save_link(self, campaign_id, title, url):
        try:
            address = urlsplit(url)
        except ValueError:
            raise Conflict("ChatGPT 프로젝트 또는 대화 주소를 확인해 주세요.") from None
        parts = address.path.strip("/").split("/")
        if (address.scheme != "https" or address.netloc.lower() not in {"chatgpt.com", "www.chatgpt.com"}
                or not (len(parts) == 2 and parts[0] in {"c", "share"}
                        or len(parts) == 3 and parts[0] == "g" and parts[2] == "project"
                        or len(parts) == 4 and parts[0] == "g" and parts[2] == "c")
                or not all(part and all(char.isascii() and (char.isalnum() or char in "_-") for char in part) for part in parts)):
            raise Conflict("ChatGPT 프로젝트 또는 대화 주소를 확인해 주세요.")
        canonical = urlunsplit(("https", "chatgpt.com", "/" + "/".join(parts), "", ""))
        with transaction(self.database) as db:
            self.campaign(db, campaign_id)
            db.execute("""INSERT INTO gpt_links (campaign_id, title, url) VALUES (?, ?, ?)
                          ON CONFLICT(campaign_id, url) DO UPDATE SET title = excluded.title""", (campaign_id, title, canonical))

    def remove_link(self, campaign_id, link_id):
        with transaction(self.database) as db:
            self.campaign(db, campaign_id)
            db.execute("DELETE FROM gpt_links WHERE campaign_id = ? AND id = ?", (campaign_id, link_id))

    def prepare(self, thread_id, question, source_ids, include_history):
        with connection(self.database) as db, db:
            db.execute("BEGIN")
            thread = self.thread(db, thread_id)
            self.external.require_enabled(db)
            model, binding = self.external.client.model, self.external.client.binding
            recent = db.execute("SELECT * FROM gpt_messages WHERE thread_id = ? ORDER BY id DESC LIMIT ?",
                                (thread_id, HISTORY_WINDOW)).fetchall()
            history = list(reversed(recent)) if include_history else []
            references = list(dict.fromkeys([*source_ids, *(key for item in history for key in json.loads(item["source_ids"]))]))
            if len(references) > 80:
                raise Conflict("이전 대화까지 포함한 근거가 너무 많습니다. 최근 대화를 빼거나 새 대화를 시작해 주세요.")
            evidence = ({item["revision_id"]: item for item in active_evidence(db, thread["campaign_id"])}
                        if references and thread["campaign_id"] else {})
            if set(references) - evidence.keys():
                raise Conflict("선택한 자료 또는 이전 대화에 쓰인 원문이 변경되었습니다.")
            self.external.require_sources(db, references)
            messages = []
            for item in history:
                message = {"role": item["role"], "content": item["content"][-6000:]}
                if item["phase"]:
                    message["phase"] = item["phase"]
                messages.append(message)
            excerpts = [{**evidence[key], "text": evidence[key]["text"][:750]} for key in dict.fromkeys(source_ids)]
            prompt = question
            if excerpts:
                prompt += "\n\n교재 발췌 (참고 자료)\n" + "\n\n".join(
                    f"{item['filename']} · {item['locator']}\n{item['text']}" for item in excerpts)
            messages.append({"role": "user", "content": prompt})
            payload = {"model": model, "instructions": INSTRUCTIONS, "input": messages, "store": False, "stream": True}
            if binding == "api_key":
                payload["max_output_tokens"] = 2500
            last = recent[0]["id"] if recent else None
            digest = text_digest(json.dumps([thread_id, thread['campaign_id'], last, binding, references, payload],
                                            ensure_ascii=False, sort_keys=True))
            return payload, binding, references, last, digest

    def record(self, thread_id, question, answer, model, phase, source_ids, last):
        timestamp = now()
        with transaction(self.database) as db:
            self.thread(db, thread_id)
            current = db.execute("SELECT max(id) FROM gpt_messages WHERE thread_id = ?", (thread_id,)).fetchone()[0]
            if current != last:
                raise Conflict("대화가 바뀌었습니다. 최신 대화를 확인해 주세요.")
            db.executemany("""INSERT INTO gpt_messages (thread_id, role, content, model, phase, source_ids, created_at)
                              VALUES (?, ?, ?, ?, ?, ?, ?)""",
                           [(thread_id, "user", question, None, None, "[]", timestamp),
                            (thread_id, "assistant", answer, model, phase, json.dumps(source_ids), timestamp)])
            db.execute("UPDATE gpt_threads SET updated_at = ? WHERE id = ?", (timestamp, thread_id))

    def save_to_draft(self, thread_id, message_id, draft_id, expected, field):
        with transaction(self.database) as db:
            thread = self.thread(db, thread_id)
            draft = self.drafts.get_row(db, thread["campaign_id"], draft_id)
            self.drafts.require_current(draft, expected)
            message = db.execute("SELECT * FROM gpt_messages WHERE thread_id = ? AND id = ? AND role = 'assistant'",
                                 (thread_id, message_id)).fetchone()
            if message is None:
                raise KeyError(message_id)
            template = CHANNELS.get(draft["channel"])
            if not template or field == "link" or field not in template.fields:
                raise Conflict("답변을 추가할 문구 항목을 선택해 주세요.")
            revision = self.drafts.revision(db, draft_id, expected)
            citations = list(dict.fromkeys([*revision["citations"], *json.loads(message["source_ids"])]))
            if set(citations) - {item["revision_id"] for item in active_evidence(db, thread["campaign_id"])}:
                raise Conflict("이 답변의 근거가 변경되었습니다. 원문을 확인한 뒤 새로 질문해 주세요.")
            fields = revision["fields"]
            combined = "\n\n".join(part for part in (fields[field], message["content"]) if part)
            if len(combined) > 5000 or len(citations) > 30:
                raise Conflict("답변을 추가하면 문구나 근거 한도를 넘습니다. 필요한 내용만 편집기에 복사해 주세요.")
            fields[field] = combined
            self.drafts.append(db, draft, fields, revision["rules"], citations, "GPT 대화 답변 추가", revision["reused_from"])
            return {"campaign_id": thread["campaign_id"], "draft_id": draft_id}
