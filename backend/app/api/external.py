from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.db.database import connection
from app.services.external_policy import ExternalPolicy


class Activation(BaseModel):
    enabled: bool
    approved: bool = False


class Permission(BaseModel):
    allowed: bool
    sha: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


def external_router(policy: ExternalPolicy, access):
    router = APIRouter(prefix="/api", dependencies=[Depends(access)])
    campaign = "/campaigns/{campaign_id}/gpt"

    @router.get("/gpt/settings")
    def settings():
        return policy.public_settings()

    @router.put("/gpt/settings")
    def activate(data: Activation):
        return policy.set_enabled(data.enabled, data.approved)

    @router.get(campaign + "/memo")
    def memo(campaign_id: str):
        with connection(policy.database) as db:
            return policy.memo(db, campaign_id)

    @router.put(campaign + "/memo")
    def change_memo(campaign_id: str, data: Permission):
        return policy.update_memo(campaign_id, data.allowed, data.sha)

    @router.get(campaign + "/{kind}/{revision_id}")
    def permission(campaign_id: str, kind: Literal["source", "draft"], revision_id: int):
        with connection(policy.database) as db:
            return policy.permission(db, campaign_id, kind, revision_id)

    @router.put(campaign + "/{kind}/{revision_id}")
    def change_permission(campaign_id: str, kind: Literal["source", "draft"], revision_id: int, data: Permission):
        return policy.update_permission(campaign_id, kind, revision_id, data.allowed)

    return router
