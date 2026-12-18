from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, StringConstraints, field_validator
from starlette.datastructures import UploadFile

from app.ads.parse import FIELDS
from app.ads.samples import SAMPLES
from app.db.catalog import Catalog
from app.db.documents import Conflict
from app.ingestion.formats import filename_of
from app.services.ads import MAX_AD_FILE_BYTES, Ads

Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
SHA = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class Options(BaseModel):
    sheet: Annotated[str, StringConstraints(max_length=100)] | None = None
    encoding: Literal["utf-8-sig", "cp949"] | None = None
    delimiter: Literal[",", ";", "\t", "|"] | None = None
    grain: Literal["daily", "period"] | None = None
    creative: Text = ""
    channel: Text = ""
    account: Text = ""
    currency: Annotated[str, StringConstraints(strip_whitespace=True, max_length=3)] = ""
    timezone: Annotated[str, StringConstraints(strip_whitespace=True, max_length=60, pattern=r"^[A-Za-z][A-Za-z0-9_+\-]*(/[A-Za-z0-9_+\-]+){0,2}$")] = "Asia/Seoul"
    conversion_definition: Text = ""
    mapping: dict[str, Annotated[int, Field(ge=0, le=200)] | None] | None = None

    @field_validator("mapping")
    @classmethod
    def known_fields(cls, value):
        if value is not None and set(value) - set(FIELDS):
            raise ValueError("unknown column role")
        return value


class Source(BaseModel):
    sha: SHA
    filename: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
    options: Options = Field(default_factory=Options)


class Confirm(Source):
    fingerprint: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    request_id: UUID
    update_keys: list[Annotated[str, StringConstraints(max_length=11000)]] = Field(default_factory=list, max_length=5000)


class Choice(BaseModel):
    key: Annotated[str, StringConstraints(max_length=11000)]
    basis: Literal["daily", "period"]
    keep: list[Annotated[int, Field(gt=0)]] | None = Field(default=None, max_length=500)


class AdsSettings(BaseModel):
    enabled: bool


class Improve(BaseModel):
    label: Annotated[str, StringConstraints(min_length=1, max_length=300)]
    group_by: Literal["creative", "channel", "edition", "all"] = "creative"
    currency: Annotated[str, StringConstraints(max_length=3)]
    conversion_definition: Text = ""
    start: date
    end: date
    compare_start: date | None = None
    compare_end: date | None = None
    scope: Literal["campaign", "book"] = "campaign"


def ads_router(catalog: Catalog, ads: Ads, access) -> APIRouter:
    router = APIRouter(prefix="/api/campaigns/{campaign_id}/ads", dependencies=[Depends(access)])

    def known(campaign_id: str) -> str:
        catalog.campaign(campaign_id)
        return campaign_id

    @router.put("/settings")
    def settings(campaign_id: str, data: AdsSettings):
        return catalog.set_ads_enabled(campaign_id, data.enabled)

    @router.get("/samples")
    def samples(campaign_id: str):
        campaign = catalog.campaign(campaign_id)
        return ads.samples() if campaign["is_demo"] and campaign["ads_enabled"] else []

    @router.post("/samples/{name}", status_code=201)
    def sample(campaign_id: str, name: str):
        if name not in SAMPLES:
            raise KeyError(name)
        return ads.register_sample(campaign_id, name)

    @router.post("/files", status_code=201)
    async def upload(campaign_id: str, request: Request):
        await run_in_threadpool(ads.require_enabled, campaign_id)
        if not request.headers.get("content-type", "").lower().startswith("multipart/form-data;"):
            raise HTTPException(status_code=415, detail="광고 파일을 선택해 주세요.")
        async with request.form(max_files=1, max_fields=0) as form:
            files = form.getlist("file")
            if len(files) != 1 or len(form.multi_items()) != 1 or not isinstance(files[0], UploadFile):
                raise HTTPException(status_code=422, detail="광고 파일을 한 개만 선택해 주세요.")
            filename = filename_of(files[0].filename or "")
            if not filename.lower().endswith((".csv", ".xlsx", ".txt", ".tsv")):
                raise HTTPException(status_code=422, detail="CSV 또는 XLSX 파일만 가져올 수 있습니다.")
            try:
                return await run_in_threadpool(ads.register, files[0].file, filename)
            except ValueError as error:
                raise HTTPException(status_code=413, detail=f"광고 파일은 {MAX_AD_FILE_BYTES // 1024 // 1024}MB 이하여야 합니다.") from error

    @router.post("/preview")
    def preview(campaign_id: str, data: Source):
        return ads.preview(campaign_id, data.sha, data.filename, data.options.model_dump())

    @router.post("/confirm")
    def confirm(campaign_id: str, data: Confirm):
        return ads.confirm(campaign_id, data.sha, data.filename, data.options.model_dump(), data.update_keys,
                           fingerprint=data.fingerprint, request_id=str(data.request_id))

    @router.get("/imports")
    def imports(campaign_id: str):
        return ads.imports(known(campaign_id))

    @router.get("/overview")
    def overview(campaign_id: str, scope: Literal["campaign", "book"] = "campaign"):
        return ads.overview(campaign_id, scope)

    @router.get("/overlaps")
    def overlaps(campaign_id: str):
        return ads.overlaps(known(campaign_id))

    @router.post("/overlaps")
    def choose(campaign_id: str, data: Choice):
        return ads.choose(known(campaign_id), data.key, data.basis, data.keep)

    @router.get("/analysis")
    def analysis(campaign_id: str, start: date, end: date, compare_start: date | None = None, compare_end: date | None = None,
                 group_by: Literal["creative", "channel", "edition", "all"] = "creative", scope: Literal["campaign", "book"] = "campaign"):
        return ads.analysis(campaign_id, start=start.isoformat(), end=end.isoformat(),
                            compare_start=compare_start.isoformat() if compare_start else None,
                            compare_end=compare_end.isoformat() if compare_end else None, group_by=group_by, scope=scope)

    @router.get("/weekly")
    def weekly(campaign_id: str, week_of: date | None = None, scope: Literal["campaign", "book"] = "campaign"):
        return ads.weekly(campaign_id, week_of.isoformat() if week_of else None, scope)

    @router.post("/improve", status_code=201)
    def improve(campaign_id: str, data: Improve):
        if data.currency != data.currency.upper():
            raise Conflict("통화 코드를 확인해 주세요.")
        return ads.improve(campaign_id, label=data.label, group_by=data.group_by, currency=data.currency,
                           conversion_definition=data.conversion_definition, start=data.start.isoformat(), end=data.end.isoformat(),
                           compare_start=data.compare_start.isoformat() if data.compare_start else None,
                           compare_end=data.compare_end.isoformat() if data.compare_end else None, scope=data.scope)

    return router
