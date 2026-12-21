from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.services.agent import Agent, Output, Provider
from app.services.press_requests import PRESS_SOURCE_LIMIT


class PlanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    goal: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""
    outputs: list[Output] = Field(default_factory=list, max_length=3)


class ModelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    outputs: list[Output] = Field(min_length=1, max_length=3)


class PreviewRequest(ModelRequest):
    provider: Provider
    source_ids: list[Annotated[int, Field(gt=0)]] = Field(min_length=1, max_length=PRESS_SOURCE_LIMIT)


def agent_router(agent: Agent, access, local_status):
    router = APIRouter(prefix="/api/campaigns/{campaign_id}/agent", dependencies=[Depends(access)])

    @router.post("/plan")
    def plan(campaign_id: str, request: PlanRequest):
        return agent.plan(campaign_id, request.goal, request.outputs)

    @router.post("/models")
    async def models(campaign_id: str, request: ModelRequest):
        return await run_in_threadpool(agent.models, campaign_id, request.outputs, await local_status())

    @router.post("/preview", status_code=201)
    def preview(campaign_id: str, request: PreviewRequest):
        return agent.preview(campaign_id, request.outputs, request.provider, request.source_ids)

    return router
