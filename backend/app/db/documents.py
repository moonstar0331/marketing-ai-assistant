import json
import unicodedata
from pathlib import Path
from sqlite3 import Connection
from uuid import uuid4

from .catalog import now
from .database import connection, transaction
from .workspace import Workspace


class Conflict(ValueError):
    pass


def normalize(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


VERSION_SELECT = """
    SELECT v.*, d.campaign_id, d.title, d.active_version_id, j.status, e.label AS edition
    FROM document_versions v JOIN documents d ON d.id = v.document_id
    JOIN jobs j ON j.id = v.job_id JOIN campaigns c ON c.id = d.campaign_id
    JOIN editions e ON e.id = c.edition_id
"""
ACTIVE_VERSIONS = VERSION_SELECT + " WHERE d.deleted_at IS NULL AND c.deleted_at IS NULL"


class Documents:
    def __init__(self, workspace: Workspace) -> None:
        self.workspace = workspace
        self.database: Path = workspace.database

    def clean_staging_files(self) -> None:
        directory = self.workspace.directory / "originals"
        for path in directory.glob(".upload-*"):
            if path.is_file():
                path.unlink(missing_ok=True)

    def list(self, campaign_id: str, db: Connection | None = None) -> list[dict]:
        if db is None:
            with connection(self.database) as reader:
                return self.list(campaign_id, reader)
        rows = db.execute(
            ACTIVE_VERSIONS + " AND d.campaign_id = ? ORDER BY d.created_at DESC, v.version DESC", (campaign_id,),
        ).fetchall()
        versions = [self._version_summary(db, row) for row in rows]
        documents = {}
        for version in versions:
            doc_id = version["document_id"]
            if doc_id not in documents:
                documents[doc_id] = {"id": doc_id, "title": version["title"], "versions": []}
            documents[doc_id]["versions"].append(version)
        return list(documents.values())

    def version(self, campaign_id: str, version_id: str) -> dict:
        with connection(self.database) as db:
            return self._version_summary(db, self._version(db, campaign_id, version_id))

    def version_for_job(self, job_id: str) -> dict:
        with connection(self.database) as db:
            row = db.execute(VERSION_SELECT + " WHERE v.job_id = ?", (job_id,)).fetchone()
            if row is None:
                raise KeyError(job_id)
            return dict(row)

    def register(
        self, campaign_id: str, filename: str, file_format: str, digest: str, size: int, units: int,
        document_id: str | None = None,
    ) -> tuple[dict, bool]:
        with transaction(self.database) as db:
            if not db.execute("SELECT 1 FROM campaigns WHERE id = ? AND deleted_at IS NULL", (campaign_id,)).fetchone():
                raise KeyError(campaign_id)
            if document_id is not None:
                if not db.execute("SELECT 1 FROM documents WHERE id = ? AND campaign_id = ? AND deleted_at IS NULL", (document_id, campaign_id)).fetchone():
                    raise KeyError(document_id)
                duplicate = db.execute(
                    ACTIVE_VERSIONS + " AND d.id = ? AND v.original_sha = ?", (document_id, digest),
                ).fetchone()
            else:
                duplicate = db.execute(
                    ACTIVE_VERSIONS + " AND d.campaign_id = ? AND v.original_sha = ? LIMIT 1", (campaign_id, digest),
                ).fetchone()
            if duplicate is not None:
                return self._version_summary(db, duplicate), False

            created = now()
            if document_id is None:
                document_id = str(uuid4())
                db.execute(
                    "INSERT INTO documents (id, campaign_id, title, created_at) VALUES (?, ?, ?, ?)",
                    (document_id, campaign_id, filename, created),
                )
            version = db.execute(
                "SELECT coalesce(max(version), 0) + 1 FROM document_versions WHERE document_id = ?", (document_id,),
            ).fetchone()[0]
            job_id = self.workspace.enqueue(db, "document", [str(page) for page in range(1, units + 1)])
            version_id = str(uuid4())
            db.execute(
                """INSERT INTO document_versions
                   (id, document_id, version, filename, format, original_sha, byte_size, job_id, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (version_id, document_id, version, filename, file_format, digest, size, job_id, created),
            )
            if version == 1:
                db.execute("UPDATE documents SET active_version_id = ? WHERE id = ?", (version_id, document_id))
            return self._version_summary(db, self._version(db, campaign_id, version_id)), True

    def set_version(self, campaign_id: str, version_id: str, approved: bool | None, activate: bool) -> dict:
        with transaction(self.database) as db:
            row = self._version(db, campaign_id, version_id)
            if (activate or approved is True) and not db.execute(
                "SELECT 1 FROM source_blocks WHERE version_id = ? LIMIT 1", (version_id,),
            ).fetchone():
                raise Conflict("추출된 내용이 있는 버전만 검색에 적용할 수 있습니다.")
            if approved is not None:
                db.execute("UPDATE document_versions SET approved = ? WHERE id = ?", (approved, version_id))
            if activate:
                db.execute("UPDATE documents SET active_version_id = ? WHERE id = ?", (version_id, row["document_id"]))
            return self._version_summary(db, self._version(db, campaign_id, version_id))

    def units(self, campaign_id: str, version_id: str) -> list[dict]:
        with connection(self.database) as db:
            row = self._version(db, campaign_id, version_id)
            return [dict(unit) for unit in db.execute(
                "SELECT unit_key, status, error_code FROM job_units WHERE job_id = ? ORDER BY position", (row["job_id"],),
            )]

    def blocks(self, campaign_id: str, version_id: str, unit_key: str) -> list[dict]:
        with connection(self.database) as db:
            self._version(db, campaign_id, version_id)
            rows = db.execute(
                """SELECT r.*, b.position FROM source_blocks b JOIN source_revisions r ON r.id = b.current_revision_id
                   WHERE b.version_id = ? AND b.unit_key = ? ORDER BY b.position""", (version_id, unit_key),
            )
            return [self._revision_data(row) for row in rows]

    def revisions(self, campaign_id: str, version_id: str, block_id: str) -> list[dict]:
        with connection(self.database) as db:
            self._version(db, campaign_id, version_id)
            return [self._revision_data(row) for row in db.execute(
                """SELECT r.*, b.position FROM source_revisions r JOIN source_blocks b ON b.id = r.block_id
                   WHERE b.id = ? AND b.version_id = ? ORDER BY r.revision DESC""", (block_id, version_id),
            )]

    def revise(self, campaign_id: str, version_id: str, block_id: str, expected_id: int, text: str) -> dict:
        with transaction(self.database) as db:
            self._version(db, campaign_id, version_id)
            current = db.execute(
                """SELECT r.*, b.position FROM source_blocks b JOIN source_revisions r ON r.id = b.current_revision_id
                   WHERE b.id = ? AND b.version_id = ?""", (block_id, version_id),
            ).fetchone()
            if current is None:
                raise KeyError(block_id)
            if current["id"] != expected_id:
                raise Conflict("다른 화면에서 먼저 보정했습니다. 최신 내용을 다시 열어 주세요.")
            revision_id = self._add_revision(db, block_id, current["revision"] + 1, text, current["locator"], "corrected", None, False)
            row = db.execute("SELECT *, ? AS position FROM source_revisions WHERE id = ?", (current["position"], revision_id)).fetchone()
            return self._revision_data(row)

    def save_unit(self, db: Connection, version_id: str, unit_key: str, blocks: list[dict]) -> None:
        for position, block in enumerate(blocks):
            block_id = str(uuid4())
            db.execute(
                "INSERT INTO source_blocks (id, version_id, unit_key, position) VALUES (?, ?, ?, ?)",
                (block_id, version_id, unit_key, position),
            )
            self._add_revision(
                db, block_id, 1, block["text"], json.dumps(block["locator"], ensure_ascii=False),
                block["method"], block.get("confidence"), block.get("needs_review", False),
            )

    @staticmethod
    def _add_revision(
        db: Connection, block_id: str, number: int, text: str, locator: str, method: str,
        confidence: float | None, needs_review: bool,
    ) -> int:
        location = json.loads(locator)
        normalized = normalize(" ".join((location.get("heading", ""), location.get("header", ""), text)))
        revision_id = db.execute(
            """INSERT INTO source_revisions (block_id, revision, text, normalized, locator, method, confidence, needs_review, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id""",
            (block_id, number, text, normalized, locator, method, confidence, needs_review, now()),
        ).fetchone()[0]
        db.execute("INSERT INTO evidence_fts (rowid, normalized) VALUES (?, ?)", (revision_id, normalized))
        db.execute("UPDATE source_blocks SET current_revision_id = ? WHERE id = ?", (revision_id, block_id))
        return revision_id

    @staticmethod
    def _version(db: Connection, campaign_id: str, version_id: str):
        row = db.execute(ACTIVE_VERSIONS + " AND d.campaign_id = ? AND v.id = ?", (campaign_id, version_id)).fetchone()
        if row is None:
            raise KeyError(version_id)
        return row

    @staticmethod
    def _version_summary(db: Connection, row) -> dict:
        value = dict(row)
        value["active"] = row["id"] == row["active_version_id"]
        value["approved"] = bool(row["approved"])
        value["progress"] = Workspace._counts(db, row["job_id"])
        value["failures"] = dict(db.execute(
            "SELECT error_code, count(*) FROM job_units WHERE job_id = ? AND status = 'failed' AND error_code IS NOT NULL GROUP BY error_code",
            (row["job_id"],),
        ).fetchall())
        return value

    @staticmethod
    def _revision_data(row) -> dict:
        value = dict(row)
        value.pop("normalized", None)
        value["locator"] = json.loads(row["locator"])
        value["needs_review"] = bool(row["needs_review"])
        return value
