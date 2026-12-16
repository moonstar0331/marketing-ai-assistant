import hashlib
import json
import os
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from sqlite3 import Connection
from typing import BinaryIO
from uuid import uuid4

from .database import connection, initialize, transaction


class Workspace:
    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.database = directory / "workspace.sqlite3"

    def initialize(self) -> None:
        initialize(self.database)

    def original_path(self, digest: str) -> Path:
        return self.directory / "originals" / digest

    def store_original(self, stream: BinaryIO, *, max_bytes: int | None = None,
                       expected_digest: str | None = None) -> tuple[str, int]:
        originals = self.directory / "originals"
        originals.mkdir(parents=True, exist_ok=True)
        checksum = hashlib.sha256()
        size = 0
        with tempfile.NamedTemporaryFile(dir=originals, prefix=".upload-", delete=False) as temporary:
            staging = Path(temporary.name)
            try:
                while block := stream.read(1024 * 1024):
                    size += len(block)
                    if max_bytes is not None and size > max_bytes:
                        raise ValueError("파일 크기 제한을 초과했습니다.")
                    temporary.write(block)
                    checksum.update(block)
                temporary.close()
                digest = checksum.hexdigest()
                if expected_digest is not None and digest != expected_digest:
                    raise ValueError("원본 파일의 해시가 일치하지 않습니다.")
                target = self.original_path(digest)
                if expected_digest is not None or not target.exists():
                    os.replace(staging, target)
            finally:
                temporary.close()
                staging.unlink(missing_ok=True)
        return digest, size

    def create_job(self, kind: str, unit_keys: list[str]) -> str:
        with transaction(self.database) as db:
            return self.enqueue(db, kind, unit_keys)

    @staticmethod
    def enqueue(db: Connection, kind: str, unit_keys: list[str]) -> str:
        if not unit_keys or len(set(unit_keys)) != len(unit_keys):
            raise ValueError("A job requires unique processing units")
        job_id = str(uuid4())
        db.execute("INSERT INTO jobs VALUES (?, ?, 'queued', ?)", (job_id, kind, time.time_ns()))
        db.executemany(
            "INSERT INTO job_units (job_id, unit_key, position, status) VALUES (?, ?, ?, 'pending')",
            ((job_id, key, position) for position, key in enumerate(unit_keys)),
        )
        return job_id

    def recover_interrupted_jobs(self) -> None:
        with transaction(self.database) as db:
            db.execute("UPDATE jobs SET status = 'queued' WHERE status = 'running'")

    def claim_job(self, kind: str) -> str | None:
        with transaction(self.database) as db:
            job = db.execute(
                """UPDATE jobs SET status = 'running'
                   WHERE id = (SELECT id FROM jobs WHERE status = 'queued' AND kind = ? ORDER BY created_at, id LIMIT 1)
                   RETURNING id""",
                (kind,),
            ).fetchone()
        return job["id"] if job else None

    def pending_units(self, job_id: str) -> list[str]:
        with connection(self.database) as db:
            units = db.execute(
                "SELECT unit_key FROM job_units WHERE job_id = ? AND status = 'pending' ORDER BY position",
                (job_id,),
            ).fetchall()
        return [unit["unit_key"] for unit in units]

    def record_unit(
        self, job_id: str, unit_key: str, *, result: dict | None = None,
        error_code: str | None = None, on_commit: Callable[[Connection], None] | None = None,
    ) -> bool:
        if (result is None) == (error_code is None):
            raise ValueError("Provide a processing result or an error code")
        status = "completed" if error_code is None else "failed"
        with transaction(self.database) as db:
            changed = db.execute(
                """UPDATE job_units SET status = ?, result = ?, error_code = ?
                   WHERE job_id = ? AND unit_key = ? AND status = 'pending'
                     AND EXISTS (SELECT 1 FROM jobs WHERE id = ? AND status = 'running')""",
                (status, json.dumps(result, ensure_ascii=False) if result is not None else None, error_code, job_id, unit_key, job_id),
            ).rowcount
            if changed:
                if on_commit is not None:
                    on_commit(db)
                counts = self._counts(db, job_id)
                if counts["pending"] == 0:
                    final_status = "completed"
                    if counts["failed"]:
                        final_status = "partial" if counts["completed"] else "failed"
                    db.execute("UPDATE jobs SET status = ? WHERE id = ?", (final_status, job_id))
        return changed == 1

    def retry_failed_units(self, job_id: str) -> bool:
        with transaction(self.database) as db:
            changed = db.execute(
                """UPDATE jobs SET status = 'queued' WHERE id = ? AND status IN ('failed', 'partial', 'cancelled')
                   AND EXISTS (SELECT 1 FROM job_units WHERE job_id = ? AND status <> 'completed')
                   AND NOT EXISTS (SELECT 1 FROM document_versions v JOIN documents d ON d.id = v.document_id
                       JOIN campaigns c ON c.id = d.campaign_id WHERE v.job_id = jobs.id
                       AND (d.deleted_at IS NOT NULL OR c.deleted_at IS NOT NULL))""",
                (job_id, job_id),
            ).rowcount
            if changed:
                db.execute(
                    "UPDATE job_units SET status = 'pending', error_code = NULL WHERE job_id = ? AND status = 'failed'",
                    (job_id,),
                )
        return changed == 1

    def cancel_job(self, job_id: str) -> bool:
        with transaction(self.database) as db:
            changed = db.execute(
                "UPDATE jobs SET status = 'cancelled' WHERE id = ? AND status IN ('queued', 'running')",
                (job_id,),
            ).rowcount
        return changed == 1

    def progress(self, job_id: str) -> dict:
        with connection(self.database) as db:
            job = db.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if job is None:
                raise KeyError(job_id)
            return {"status": job["status"], **self._counts(db, job_id)}

    @staticmethod
    def _counts(db, job_id: str) -> dict[str, int]:
        counts = dict.fromkeys(("pending", "completed", "failed"), 0)
        counts.update(db.execute("SELECT status, count(*) FROM job_units WHERE job_id = ? GROUP BY status", (job_id,)))
        return counts
