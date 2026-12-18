from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, StringConstraints

from app.services.fact_changes import FactChanges
from app.services.series import Series

ShortText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)]


class ApplyCorrection(BaseModel):
    key: str = Field(pattern=r"^[a-f0-9]{64}$")
    blocks: list[Annotated[int, Field(ge=0)]] = Field(min_length=1, max_length=200)


class SeriesSelection(BaseModel):
    label: ShortText


class Guidelines(BaseModel):
    channel: ShortText
    brand: ShortText = ""
    blocked: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]] = Field(default_factory=list, max_length=50)
    preference: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1200)] = ""


class ApprovedCopy(BaseModel):
    revision_id: int = Field(gt=0)
    field: ShortText


def followthrough_router(drafts, access):
    changes, series = FactChanges(drafts), Series(drafts)
    router = APIRouter(prefix="/api/campaigns/{campaign_id}", dependencies=[Depends(access)])

    @router.get("/fact-changes")
    def fact_changes(campaign_id: str):
        return changes.report(campaign_id)

    @router.post("/fact-changes/apply")
    def apply_correction(campaign_id: str, data: ApplyCorrection):
        return changes.apply(campaign_id, data.key, data.blocks)

    @router.get("/series")
    def references(campaign_id: str):
        return series.references(campaign_id)

    @router.put("/series")
    def select_series(campaign_id: str, data: SeriesSelection):
        return series.select(campaign_id, data.label)

    @router.put("/series/guidelines")
    def guidelines(campaign_id: str, data: Guidelines):
        return series.save_guidelines(campaign_id, data.channel, data.brand, data.blocked, data.preference)

    @router.post("/content/{draft_id}/approved-copy")
    def save_copy(campaign_id: str, draft_id: str, data: ApprovedCopy):
        return series.save_copy(campaign_id, draft_id, data.revision_id, data.field)

    @router.delete("/series/copy/{revision_id}/{field}")
    def remove_copy(campaign_id: str, revision_id: int, field: str):
        return series.remove_copy(campaign_id, revision_id, field)

    return router
