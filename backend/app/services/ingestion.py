import asyncio
import json
import sys
from collections.abc import Awaitable, Callable
from contextlib import suppress
from pathlib import Path

from app.db.documents import Documents


async def extract_unit(path: Path, file_format: str, unit: str) -> dict:
    process = await asyncio.create_subprocess_exec(
        sys.executable, "-m", "app.ingestion.worker", str(path), file_format, unit,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        # A mixed page can contain several independently scanned regions.
        output, _ = await asyncio.wait_for(process.communicate(), 120)
        return json.loads(output) if process.returncode == 0 else {"error": "extraction_failed"}
    except (TimeoutError, asyncio.CancelledError) as error:
        if process.returncode is None:
            with suppress(ProcessLookupError):
                process.kill()
            await process.wait()
        if isinstance(error, asyncio.CancelledError):
            raise
        return {"error": "extraction_timeout"}


class Ingestion:
    def __init__(self, documents: Documents, extractor: Callable[[Path, str, str], Awaitable[dict]] = extract_unit):
        self.documents = documents
        self.workspace = documents.workspace
        self.extractor = extractor

    async def _process_unit(self, job: str, path: Path, file_format: str, unit: str) -> dict | None:
        running = asyncio.create_task(self.extractor(path, file_format, unit))
        try:
            while not running.done():
                await asyncio.wait({running}, timeout=0.25)
                if self.workspace.progress(job)["status"] != "running":
                    return None
            return running.result()
        finally:
            if not running.done():
                running.cancel()
                await asyncio.gather(running, return_exceptions=True)

    async def run_next(self) -> bool:
        job = self.workspace.claim_job("document")
        if job is None:
            return False
        version = self.documents.version_for_job(job)
        for unit in self.workspace.pending_units(job):
            if self.workspace.progress(job)["status"] != "running":
                break
            try:
                outcome = await self._process_unit(job, self.workspace.original_path(version["original_sha"]), version["format"], unit)
                if outcome is None:
                    break
                if "error" in outcome:
                    self.workspace.record_unit(job, unit, error_code=outcome["error"])
                else:
                    blocks = outcome["blocks"]
                    self.workspace.record_unit(
                        job, unit, result={"blocks": len(blocks)},
                        on_commit=lambda db: self.documents.save_unit(db, version["id"], unit, blocks),
                    )
            except (OSError, ValueError, KeyError):
                self.workspace.record_unit(job, unit, error_code="extraction_failed")
        return True

    async def run(self) -> None:
        while True:
            if not await self.run_next():
                await asyncio.sleep(0.35)
