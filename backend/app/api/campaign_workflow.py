from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field, StringConstraints

from app.services.campaign_workflow import CampaignWorkflow
from app.services.press_requests import PRESS_SOURCE_LIMIT

Channel = Literal["press_request", "press", "banner15", "banner21"]
Identifier = Annotated[str, StringConstraints(min_length=1, max_length=60)]


class ProposalPreview(BaseModel):
    channels: list[Channel] = Field(min_length=1, max_length=4)
    provider: Literal["openai", "demo", "local"]
    source_ids: list[Annotated[int, Field(gt=0)]] = Field(min_length=1, max_length=PRESS_SOURCE_LIMIT)
    authorize_sources: bool = False
    launch_package: bool = False


class StartRequest(BaseModel):
    id: Identifier
    confirmation: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class StartBundle(BaseModel):
    requests: list[StartRequest] = Field(min_length=1, max_length=4)


class Feedback(BaseModel):
    request_id: Identifier
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    variant_index: int | None = Field(default=None, ge=0)

class LaunchDefaults(BaseModel):
    department: Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)] = ""
    contact: Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)] = ""


class LaunchDetails(LaunchDefaults):
    press_schedule: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""
    attachments: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""
    asset_note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""


class LaunchChoice(BaseModel):
    id: Identifier
    variant_index: int | None = Field(default=None, ge=0)


class LaunchDownload(BaseModel):
    choices: list[LaunchChoice] = Field(min_length=1, max_length=4)
    details: LaunchDetails = Field(default_factory=LaunchDetails)
    handoff: bool = False


def campaign_workflow_router(workflow: CampaignWorkflow, access):
    api = APIRouter(prefix="/api", dependencies=[Depends(access)])
    router = APIRouter(prefix="/campaigns/{campaign_id}/workflow")

    @api.get("/launch/defaults")
    def launch_defaults():
        return workflow.launch_defaults()

    @api.put("/launch/defaults")
    def save_launch_defaults(data: LaunchDefaults):
        return workflow.save_launch_defaults(data.department, data.contact)

    @router.get("/launch")
    def launch_context(campaign_id: str):
        return workflow.launch_context(campaign_id)

    @router.post("/launch/export")
    def download_launch(campaign_id: str, data: LaunchDownload):
        return Response(workflow.download_launch(campaign_id, data.choices, data.details.model_dump(), data.handoff),
                        media_type="application/zip",
                        headers={"Content-Disposition": 'attachment; filename="launch-package.zip"'})

    @router.get("/overview")
    def overview(campaign_id: str):
        return workflow.overview(campaign_id)

    @router.get("/proposals")
    def proposals(campaign_id: str, launch_package: bool = False, agent_workflow: bool = False):
        return workflow.proposals(campaign_id, launch_package, agent_workflow=agent_workflow)

    @router.post("/proposals/preview", status_code=201)
    def preview(campaign_id: str, data: ProposalPreview):
        return workflow.preview(campaign_id, data.channels, data.provider, data.source_ids, data.authorize_sources,
                                data.launch_package)

    @router.post("/proposals/start")
    def start(campaign_id: str, data: StartBundle, launch_package: bool = False, agent_workflow: bool = False):
        return workflow.start(campaign_id, data.requests, launch_package, agent_workflow=agent_workflow)

    @router.post("/proposals/{channel}/feedback", status_code=201)
    def feedback(campaign_id: str, channel: Channel, data: Feedback):
        return workflow.feedback(campaign_id, channel, data.request_id, data.text, data.variant_index)

    @router.get("/proposals/{request_id}/docx")
    def download(campaign_id: str, request_id: str):
        return Response(
            workflow.download_proposal(campaign_id, request_id),
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": 'attachment; filename="press-draft.docx"'},
        )

    api.include_router(router)
    return api
