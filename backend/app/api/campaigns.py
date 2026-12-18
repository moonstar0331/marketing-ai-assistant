import io
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, StringConstraints
from starlette.datastructures import UploadFile

from app.db.catalog import Catalog
from app.db.documents import Documents
from app.ingestion.formats import MAX_TEXT_BYTES, file_size_limit, filename_of, inspect
from app.ingestion.pages import preview_image
from app.services.search import Search

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
Notes = Annotated[str, StringConstraints(max_length=5000)]


class CampaignUpdate(BaseModel):
    title: Title
    notes: Notes = ""
    deadline: date | None = None


class CampaignCreate(CampaignUpdate):
    book_title: Title
    edition: Title
    release_date: date | None = None


class TextUpload(BaseModel):
    title: Title
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_TEXT_BYTES)]
    document_id: str | None = Field(default=None, max_length=60)


class VersionUpdate(BaseModel):
    approved: bool | None = None
    activate: bool = False


class Correction(BaseModel):
    expected_revision_id: int = Field(gt=0)
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)]


def build_router(catalog: Catalog, documents: Documents, search: Search, require_access) -> APIRouter:
    api = APIRouter(prefix="/api", dependencies=[Depends(require_access)])
    router = APIRouter(prefix="/campaigns")

    @router.get("")
    def campaigns():
        return catalog.campaigns()

    @router.post("", status_code=201)
    def create_campaign(data: CampaignCreate):
        return catalog.create(
            data.book_title, data.edition, data.title, data.notes,
            data.release_date.isoformat() if data.release_date else None,
            data.deadline.isoformat() if data.deadline else None,
        )

    @router.get("/{campaign_id}")
    def campaign(campaign_id: str):
        return catalog.campaign(campaign_id)

    @router.patch("/{campaign_id}")
    def update_campaign(campaign_id: str, data: CampaignUpdate):
        return catalog.update(campaign_id, data.title, data.notes, data.deadline.isoformat() if data.deadline else None)

    @router.post("/{campaign_id}/open", status_code=204)
    def open_campaign(campaign_id: str):
        catalog.open(campaign_id)

    @router.get("/{campaign_id}/documents")
    def document_list(campaign_id: str):
        catalog.campaign(campaign_id)
        return documents.list(campaign_id)

    def store(source, filename):
        if not filename:
            raise ValueError("파일 이름이 필요합니다.")
        file_format, units = inspect(source, filename)
        sha, size = documents.workspace.store_original(source, max_bytes=file_size_limit(file_format))
        return file_format, sha, size, units

    def register(campaign_id, filename, stored, document_id):
        version, created = documents.register(campaign_id, filename, *stored, document_id)
        return {"filename": filename, "version": version, "duplicate": not created}

    async def receive_files(request: Request, campaign_id: str | None = None, document_id: str | None = None):
        if not request.headers.get("content-type", "").lower().startswith("multipart/form-data;"):
            raise HTTPException(status_code=415, detail="자료는 파일 업로드로 등록해 주세요.")
        async with request.form(max_files=12, max_fields=0) as form:
            files = form.getlist("files")
            if not files or any(not isinstance(item, UploadFile) for item in files) or len(files) != len(form.multi_items()):
                raise HTTPException(status_code=400, detail="등록할 파일을 선택해 주세요.")
            if document_id and len(files) != 1:
                raise HTTPException(status_code=400, detail="새 버전은 파일을 하나씩 등록해 주세요.")
            work = None
            outcomes = []
            for upload in files:
                filename = filename_of(upload.filename or "")
                try:
                    stored = await run_in_threadpool(store, upload.file, filename)
                    if campaign_id is None:
                        work = await run_in_threadpool(catalog.create_quick, filename[:160])
                        campaign_id = work["id"]
                    outcomes.append(await run_in_threadpool(register, campaign_id, filename, stored, document_id))
                except (ValueError, OSError) as error:
                    explanation = str(error) if isinstance(error, ValueError) else "파일을 저장할 수 없습니다. 저장 공간을 확인해 주세요."
                    outcomes.append({"filename": filename, "error": explanation})
            return work, outcomes

    @router.post("/{campaign_id}/documents")
    async def import_files(campaign_id: str, request: Request, document_id: str | None = Query(None, max_length=60)):
        catalog.campaign(campaign_id)
        _, outcomes = await receive_files(request, campaign_id, document_id)
        return outcomes

    @api.get("/quick")
    def quick_works():
        return catalog.campaigns(quick=True)

    @api.post("/quick")
    async def start_quick(request: Request):
        work, outcomes = await receive_files(request)
        return {"work": work, "outcomes": outcomes}

    @api.get("/quick/{work_id}")
    def quick_work(work_id: str):
        work = catalog.campaign(work_id)
        if not work["quick"]:
            raise KeyError(work_id)
        return work

    @api.post("/quick/{work_id}/promote")
    def promote_quick(work_id: str, data: CampaignCreate):
        return catalog.promote_quick(
            work_id, data.book_title, data.edition, data.title, data.notes,
            data.release_date.isoformat() if data.release_date else None,
            data.deadline.isoformat() if data.deadline else None,
        )

    @router.post("/{campaign_id}/documents/text", status_code=201)
    def import_text(campaign_id: str, data: TextUpload):
        catalog.campaign(campaign_id)
        filename = filename_of(data.title)
        if not filename or filename in {".", ".."}:
            raise HTTPException(status_code=422, detail="자료 제목을 확인해 주세요.")
        if not filename.lower().endswith(('.txt', '.md')):
            filename += ".txt"
        content = data.text.encode("utf-8")
        if len(content) > MAX_TEXT_BYTES:
            raise HTTPException(status_code=413, detail="텍스트는 2MB까지 등록할 수 있습니다.")
        try:
            return register(campaign_id, filename, store(io.BytesIO(content), filename), data.document_id)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @router.patch("/{campaign_id}/versions/{version_id}")
    def update_version(campaign_id: str, version_id: str, data: VersionUpdate):
        return documents.set_version(campaign_id, version_id, data.approved, data.activate)

    @router.post("/{campaign_id}/versions/{version_id}/retry", status_code=204)
    def retry(campaign_id: str, version_id: str):
        version = documents.version(campaign_id, version_id)
        if not documents.workspace.retry_failed_units(version["job_id"]):
            raise HTTPException(status_code=409, detail="재시도할 실패 항목이 없습니다.")

    @router.post("/{campaign_id}/versions/{version_id}/cancel", status_code=204)
    def cancel(campaign_id: str, version_id: str):
        version = documents.version(campaign_id, version_id)
        if not documents.workspace.cancel_job(version["job_id"]):
            raise HTTPException(status_code=409, detail="처리 중인 작업만 취소할 수 있습니다.")

    @router.get("/{campaign_id}/versions/{version_id}/units")
    def source_units(campaign_id: str, version_id: str):
        return documents.units(campaign_id, version_id)

    @router.get("/{campaign_id}/versions/{version_id}/units/{unit}/blocks")
    def source_blocks(campaign_id: str, version_id: str, unit: int):
        return documents.blocks(campaign_id, version_id, str(unit))

    @router.get("/{campaign_id}/versions/{version_id}/blocks/{block_id}/revisions")
    def revisions(campaign_id: str, version_id: str, block_id: str):
        return documents.revisions(campaign_id, version_id, block_id)

    @router.post("/{campaign_id}/versions/{version_id}/blocks/{block_id}/revisions", status_code=201)
    def revise(campaign_id: str, version_id: str, block_id: str, correction: Correction):
        return documents.revise(campaign_id, version_id, block_id, correction.expected_revision_id, correction.text)

    @router.get("/{campaign_id}/versions/{version_id}/original")
    def original(campaign_id: str, version_id: str):
        version = documents.version(campaign_id, version_id)
        path = documents.workspace.original_path(version["original_sha"])
        if not path.is_file():
            raise HTTPException(status_code=404, detail="원본 파일을 찾을 수 없습니다.")
        return FileResponse(path, media_type="application/octet-stream", filename=version["filename"])

    @router.get("/{campaign_id}/versions/{version_id}/preview/{page}")
    def preview(campaign_id: str, version_id: str, page: int):
        version = documents.version(campaign_id, version_id)
        if version["format"] not in {"pdf", "png", "jpeg"} or not 1 <= page <= 200:
            raise HTTPException(status_code=404, detail="미리볼 페이지가 없습니다.")
        path = documents.workspace.original_path(version["original_sha"])
        if not path.is_file():
            raise HTTPException(status_code=404, detail="원본 파일을 찾을 수 없습니다.")
        try:
            image = preview_image(path, version["format"], page)
        except (OSError, ValueError, IndexError, RuntimeError) as error:
            raise HTTPException(status_code=404, detail="미리보기를 열 수 없습니다.") from error
        output = io.BytesIO()
        image.save(output, format="PNG")
        return Response(content=output.getvalue(), media_type="image/png")

    @router.get("/{campaign_id}/search/index")
    def index_status(campaign_id: str):
        return search.index_status(campaign_id)

    @router.get("/{campaign_id}/search")
    async def search_documents(
        campaign_id: str, q: str = Query(min_length=1, max_length=160), include_editions: bool = False,
        version_id: str | None = Query(None, max_length=60), semantic: bool = True,
    ):
        if not q.strip():
            raise HTTPException(status_code=422, detail="검색어를 입력해 주세요.")
        return await search.find(campaign_id, q, include_editions, version_id, semantic)

    api.include_router(router)
    return api
