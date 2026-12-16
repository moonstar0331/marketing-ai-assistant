import logging
import shutil
import sqlite3
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from app.db.recovery import ARCHIVE_LIMIT, BackupError, Recovery

LOGGER = logging.getLogger(__name__)


def recovery_router(recovery: Recovery, access):
    router = APIRouter(prefix="/api/workspace", dependencies=[Depends(access)])

    @router.get("/recovery")
    def status():
        return recovery.status()

    @router.get("/backup")
    def download():
        try:
            archive = recovery.backup()
        except (BackupError, OSError, sqlite3.Error) as error:
            LOGGER.warning("Workspace backup failed (%s)", type(error).__name__)
            message = str(error) if isinstance(error, BackupError) else "백업을 만들 수 없습니다. 원본 파일과 디스크 여유 공간을 확인해 주세요."
            raise HTTPException(409, message) from error
        day = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
        return FileResponse(archive, media_type="application/zip", filename=f"marketing-workspace-{day}.zip",
                            background=BackgroundTask(shutil.rmtree, archive.parent, ignore_errors=True))

    @router.put("/restore", status_code=202)
    async def restore(request: Request):
        if request.headers.get("content-type") not in {"application/zip", "application/octet-stream"}:
            raise HTTPException(415, "작업실에서 내려받은 ZIP 백업을 선택해 주세요.")
        declared = request.headers.get("content-length", "")
        if not declared.isascii() or not declared.isdecimal() or len(declared) > 12 or not 0 < int(declared) <= ARCHIVE_LIMIT:
            raise HTTPException(413, "백업 파일은 비어 있으면 안 되며 최대 8GB입니다.")
        if recovery.pending.is_dir():
            raise HTTPException(409, "이미 재시작을 기다리는 복원이 있습니다.")
        try:
            with tempfile.TemporaryDirectory(prefix="upload-", dir=recovery.directory) as temporary:
                path = Path(temporary) / "upload.zip"
                received = 0
                with path.open("xb") as destination:
                    async for chunk in request.stream():
                        received += len(chunk)
                        if received > int(declared):
                            raise HTTPException(413, "전송된 백업 크기가 올바르지 않습니다.")
                        await run_in_threadpool(destination.write, chunk)
                if received != int(declared):
                    raise HTTPException(400, "백업 전송이 완료되지 않았습니다.")
                return await run_in_threadpool(recovery.queue, path)
        except BackupError as error:
            raise HTTPException(409, str(error)) from error
        except OSError as error:
            LOGGER.warning("Workspace restore upload failed (%s)", type(error).__name__)
            raise HTTPException(409, "백업을 준비할 수 없습니다. 디스크 여유 공간을 확인해 주세요.") from error

    @router.delete("/restore", status_code=204)
    def cancel():
        recovery.cancel()

    return router
