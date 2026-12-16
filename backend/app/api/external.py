from typing import Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field

from app.db.database import connection
from app.services.chatgpt_signin import CALLBACK_PATH, LOGIN_SECONDS
from app.services.external_policy import ExternalPolicy

CHATGPT_COOKIE = "chatgpt_oauth"


class Activation(BaseModel):
    enabled: bool
    approved: bool = False


class Permission(BaseModel):
    allowed: bool
    sha: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class ChatGPTAccount(BaseModel):
    client_id: str | None = Field(default=None, max_length=210)


class ChatGPTModel(BaseModel):
    model: str | None = Field(default=None, max_length=121)


def external_router(policy: ExternalPolicy, access):
    router = APIRouter(prefix="/api", dependencies=[Depends(access)])
    campaign = "/campaigns/{campaign_id}/gpt"

    @router.get("/gpt/settings")
    def settings():
        return policy.public_settings()

    @router.put("/gpt/settings")
    def activate(data: Activation):
        return policy.set_enabled(data.enabled, data.approved)

    @router.post("/gpt/chatgpt/authorize")
    async def authorize(data: ChatGPTAccount, response: Response, session: str = Depends(access)):
        url, cookie = await policy.client.chatgpt.start(session, data.client_id)
        response.set_cookie(CHATGPT_COOKIE, cookie, path=CALLBACK_PATH, max_age=LOGIN_SECONDS, httponly=True, samesite="lax")
        return {"url": url}

    @router.post("/gpt/chatgpt/models")
    async def models(data: ChatGPTModel):
        choices = await policy.client.chatgpt.models(data.model)
        return {"models": choices, "settings": policy.public_settings()}

    @router.delete("/gpt/chatgpt")
    async def disconnect():
        revoked = await policy.client.chatgpt.disconnect(lambda: policy.set_enabled(False, False))
        return {"revoked": revoked, "settings": policy.public_settings()}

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
