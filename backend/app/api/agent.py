from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.services.agent import Agent, Output


class PlanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    goal: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""
    outputs: list[Output] = Field(default_factory=list, max_length=3)


def agent_router(agent: Agent, access):
    router = APIRouter(prefix="/api/campaigns/{campaign_id}/agent", dependencies=[Depends(access)])

    @router.post("/plan")
    def plan(campaign_id: str, request: PlanRequest):
        return agent.plan(campaign_id, request.goal, request.outputs)

    return router
