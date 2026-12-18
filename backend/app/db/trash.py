from pathlib import Path
from typing import Literal

from .catalog import now
from .database import connection, transaction

TrashKind = Literal["campaign", "document", "draft"]
TABLES = {"campaign": "campaigns", "document": "documents", "draft": "drafts"}


class Trash:
    def __init__(self, database: Path) -> None:
        self.database = database

    def list(self) -> list[dict]:
        with connection(self.database) as db:
            rows = db.execute("""
                SELECT 'campaign' AS kind, id, title, id AS campaign_id, title AS campaign_title,
                       NULL AS channel, deleted_at, quick FROM campaigns WHERE deleted_at IS NOT NULL
                UNION ALL
                SELECT 'document', d.id, d.title, c.id, c.title, NULL, d.deleted_at, c.quick
                  FROM documents d JOIN campaigns c ON c.id = d.campaign_id
                 WHERE d.deleted_at IS NOT NULL AND c.deleted_at IS NULL
                UNION ALL
                SELECT 'draft', d.id, coalesce(nullif(trim(json_extract(r.fields, '$.title')), ''),
                                               nullif(trim(json_extract(r.fields, '$.copy')), ''),
                                               nullif(trim(json_extract(r.fields, '$.body')), ''), ''),
                       c.id, c.title, d.channel, d.deleted_at, c.quick
                  FROM drafts d JOIN campaigns c ON c.id = d.campaign_id
                  JOIN draft_revisions r ON r.id = d.current_revision_id
                 WHERE d.deleted_at IS NOT NULL AND c.deleted_at IS NULL
                ORDER BY deleted_at DESC, id
            """)
            return [dict(row) for row in rows]

    def move(self, kind: TrashKind, item_id: str, campaign_id: str) -> None:
        table = TABLES[kind]
        with transaction(self.database) as db:
            if not db.execute("SELECT 1 FROM campaigns WHERE id = ? AND deleted_at IS NULL", (campaign_id,)).fetchone():
                raise KeyError(campaign_id)
            scope = " AND campaign_id = ?" if kind != "campaign" else ""
            parameters = (now(), item_id, campaign_id) if scope else (now(), item_id)
            if not db.execute(f"UPDATE {table} SET deleted_at = ? WHERE id = ? AND deleted_at IS NULL" + scope, parameters).rowcount:
                raise KeyError(item_id)
            if kind in {"campaign", "document"}:
                key = "d.campaign_id" if kind == "campaign" else "d.id"
                db.execute(f"""UPDATE jobs SET status = 'cancelled' WHERE status IN ('queued', 'running') AND id IN (
                    SELECT v.job_id FROM document_versions v JOIN documents d ON d.id = v.document_id WHERE {key} = ?
                )""", (item_id,))
            if kind in {"campaign", "draft"}:
                key = "campaign_id" if kind == "campaign" else "draft_id"
                db.execute(f"""UPDATE generation_requests SET status = 'cancelled'
                    WHERE {key} = ? AND status IN ('preview', 'queued', 'running')""", (item_id,))

    def restore(self, kind: TrashKind, item_id: str) -> None:
        table = TABLES[kind]
        scope = "" if kind == "campaign" else " AND campaign_id IN (SELECT id FROM campaigns WHERE deleted_at IS NULL)"
        with transaction(self.database) as db:
            if not db.execute(f"UPDATE {table} SET deleted_at = NULL WHERE id = ? AND deleted_at IS NOT NULL" + scope, (item_id,)).rowcount:
                raise KeyError(item_id)
