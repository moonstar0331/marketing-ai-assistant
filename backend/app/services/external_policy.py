import hashlib
import json
from contextlib import nullcontext
from pathlib import Path

from app.db.database import connection, transaction
from app.db.documents import Conflict
from app.services.openai_api import OpenAI


def text_digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class ExternalPolicy:
    def __init__(self, database: Path, client: OpenAI):
        self.database = database
        self.client = client

    def settings(self, db) -> dict:
        enabled = bool(db.execute("SELECT enabled FROM external_settings WHERE id = 1").fetchone()[0])
        configured = self.client.configured()
        return {"enabled": enabled, "configured": configured, "available": enabled and configured,
                "model": self.client.model, "chatgpt": self.client.chatgpt.public_status()}

    def set_enabled(self, enabled: bool, approved: bool) -> dict:
        with transaction(self.database) as db:
            if enabled and (not approved or not self.client.configured()):
                raise Conflict("외부 처리 승인과 GPT 계정 또는 API 키 설정을 확인해 주세요.")
            db.execute("UPDATE external_settings SET enabled = ? WHERE id = 1", (enabled,))
            if not enabled:
                db.execute("""UPDATE generation_requests SET status = 'cancelled'
                              WHERE provider = 'openai' AND status IN ('preview', 'queued', 'running')
                                AND external_dispatched_at IS NULL""")
            return self.settings(db)

    def require_enabled(self, db):
        if not self.settings(db)["available"]:
            raise Conflict("설정에서 GPT 연결과 모델을 확인하고 외부 GPT 사용을 허용해 주세요.")

    @staticmethod
    def memo(db, campaign_id: str) -> dict:
        row = db.execute("SELECT notes, external_memo_sha FROM campaigns WHERE id = ? AND deleted_at IS NULL", (campaign_id,)).fetchone()
        if row is None:
            raise KeyError(campaign_id)
        text = row["notes"]
        digest = text_digest(text)
        return {"allowed": digest == row["external_memo_sha"], "available": bool(text.strip()), "sha": digest, "text": text}

    def require_memo(self, db, campaign_id: str, digest: str | None = None) -> dict:
        memo = self.memo(db, campaign_id)
        if not memo["available"] or not memo["allowed"] or (digest is not None and digest != memo["sha"]):
            raise Conflict("캠페인 메모가 변경되었거나 GPT 전송이 승인되지 않았습니다.")
        return {"sha": memo["sha"], "text": memo["text"]}

    def update_memo(self, campaign_id: str, allowed: bool, digest: str | None) -> dict:
        with transaction(self.database) as db:
            memo = self.memo(db, campaign_id)
            if allowed and (not memo["available"] or digest != memo["sha"]):
                raise Conflict("메모가 변경되었습니다. 저장한 메모를 다시 확인해 주세요.")
            db.execute("UPDATE campaigns SET external_memo_sha = ? WHERE id = ?", (digest if allowed else None, campaign_id))
            return self.memo(db, campaign_id)

    @staticmethod
    def _revision(db, kind: str, revision_id: int):
        if kind == "source":
            return db.execute(
                """SELECT r.external_allowed, d.campaign_id, v.approved FROM source_revisions r
                   JOIN source_blocks b ON b.id = r.block_id JOIN document_versions v ON v.id = b.version_id
                   JOIN documents d ON d.id = v.document_id JOIN campaigns c ON c.id = d.campaign_id
                   WHERE r.id = ? AND d.deleted_at IS NULL AND c.deleted_at IS NULL""", (revision_id,),
            ).fetchone()
        return db.execute(
            """SELECT r.*, d.campaign_id,
                      EXISTS (SELECT 1 FROM draft_ad_links WHERE draft_id = d.id) AS from_ads
               FROM draft_revisions r JOIN drafts d ON d.id = r.draft_id JOIN campaigns c ON c.id = d.campaign_id
               WHERE r.id = ? AND d.deleted_at IS NULL AND c.deleted_at IS NULL""", (revision_id,),
        ).fetchone()

    def permission(self, db, campaign_id: str, kind: str, revision_id: int) -> dict:
        row = self._revision(db, kind, revision_id)
        if row is None or row["campaign_id"] != campaign_id:
            raise KeyError(revision_id)
        return {"allowed": bool(row["external_allowed"])}

    def update_permission(self, campaign_id: str, kind: str, revision_id: int, allowed: bool, *, db=None) -> dict:
        with (nullcontext(db) if db is not None else transaction(self.database)) as db:
            self.permission(db, campaign_id, kind, revision_id)
            if allowed:
                if kind == "source" and not self._revision(db, kind, revision_id)["approved"]:
                    raise Conflict("교재 자료에서 먼저 이 원본을 근거로 사용할 수 있게 설정해 주세요.")
                if kind == "draft":
                    self.require_draft(db, revision_id, require_approval=False)
            table = "source_revisions" if kind == "source" else "draft_revisions"
            db.execute(f"UPDATE {table} SET external_allowed = ? WHERE id = ?", (allowed, revision_id))
            return {"allowed": allowed}

    @staticmethod
    def require_sources(db, references):
        sources = set(references)
        if not sources:
            return
        marks = ",".join("?" for _ in sources)
        count = db.execute(
            f"""SELECT COUNT(*) FROM source_revisions r JOIN source_blocks b ON b.id = r.block_id
                JOIN document_versions v ON v.id = b.version_id JOIN documents d ON d.id = v.document_id
                JOIN campaigns c ON c.id = d.campaign_id WHERE r.id IN ({marks}) AND r.external_allowed = 1
                AND v.approved = 1 AND d.deleted_at IS NULL AND c.deleted_at IS NULL""", list(sources),
        ).fetchone()[0]
        if count != len(sources):
            raise Conflict("전송 승인이 없는 발췌 또는 그 발췌를 근거로 한 사실이 포함되어 있습니다.")

    @staticmethod
    def _legacy_inputs(db, row):
        previous = db.execute(
            "SELECT id FROM draft_revisions WHERE draft_id = ? AND version < ? ORDER BY version DESC LIMIT 1",
            (row["draft_id"], row["version"]),
        ).fetchone()
        applied = db.execute("SELECT context FROM generation_requests WHERE applied_revision_id = ?", (row["id"],)).fetchone()
        context = json.loads(applied["context"]) if applied else {}
        related = context.get("related")
        return {
            "previous": previous[0] if previous else None,
            "sources": [*json.loads(row["citations"]), *(source["revision_id"] for source in context.get("sources", []))],
            "references": [item for item in (row["reused_from"], related["id"] if related else None) if item is not None],
            "memo": None,
        }

    def require_draft(self, db, revision_id: int, *, require_approval: bool = True):
        stack = [(revision_id, require_approval)]
        checked = set()
        while stack:
            key = stack.pop()
            if key in checked:
                continue
            checked.add(key)
            current, needs_approval = key
            row = self._revision(db, "draft", current)
            if row is None or (needs_approval and not row["external_allowed"]):
                raise Conflict("참고 문구 또는 재사용한 문구의 GPT 전송 승인이 필요합니다.")
            if row["from_ads"]:
                raise Conflict("광고 성과를 바탕으로 만든 문구는 참고 자료로 GPT에 전송할 수 없습니다.")
            inputs = json.loads(row["external_inputs"]) if row["external_inputs"] is not None else self._legacy_inputs(db, row)
            self.require_sources(db, inputs["sources"])
            if inputs["memo"]:
                self.require_memo(db, row["campaign_id"], inputs["memo"])
            if inputs["previous"]:
                stack.append((inputs["previous"], False))
            stack.extend((reference, True) for reference in inputs["references"])

    def public_settings(self) -> dict:
        with connection(self.database) as db:
            return self.settings(db)
