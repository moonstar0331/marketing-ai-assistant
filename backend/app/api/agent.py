from typing import Annotated

from fastapi import APIRouter, Depends, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.api.campaign_workflow import Identifier, LaunchChoice, LaunchDetails, StartBundle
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


class RunRequest(PreviewRequest):
    request_key: Identifier
    goal: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""


class RetryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_key: Identifier
    request_id: Identifier
    feedback: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)] | None = None
    variant_index: int | None = Field(default=None, ge=0)


class HandoffChoice(LaunchChoice):
    revision_id: int | None = Field(default=None, gt=0)


class HandoffRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    choices: list[HandoffChoice] = Field(min_length=1, max_length=3)
    details: LaunchDetails = Field(default_factory=LaunchDetails)
    review_confirmed: bool = False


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

    @router.get("/runs")
    def list_runs(campaign_id: str):
        return agent.runs(campaign_id)

    @router.post("/runs", status_code=201)
    def create_run(campaign_id: str, request: RunRequest):
        return agent.create_run(campaign_id, request.request_key, request.goal, request.outputs, request.provider, request.source_ids)

    @router.get("/runs/{run_id}")
    def run(campaign_id: str, run_id: Identifier):
        return agent.run(campaign_id, run_id)

    @router.post("/runs/{run_id}/confirm")
    def confirm(campaign_id: str, run_id: Identifier, request: StartBundle):
        return agent.confirm(campaign_id, run_id, request.requests)

    @router.post("/runs/{run_id}/steps/{channel}/retry")
    def retry(campaign_id: str, run_id: Identifier, channel: Output, request: RetryRequest):
        return agent.retry(campaign_id, run_id, channel, request.request_key, request.request_id, request.feedback, request.variant_index)

    @router.post("/runs/{run_id}/cancel")
    def cancel(campaign_id: str, run_id: Identifier):
        return agent.cancel(campaign_id, run_id)

    @router.post("/runs/{run_id}/handoff")
    def handoff(campaign_id: str, run_id: Identifier, request: HandoffRequest):
        content = agent.handoff(campaign_id, run_id, request.choices, request.details.model_dump(), request.review_confirmed)
        return Response(content, media_type="application/zip", headers={"Content-Disposition": 'attachment; filename="agent-handoff.zip"'})

    return router
