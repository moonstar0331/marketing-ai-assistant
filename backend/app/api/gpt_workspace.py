import json
from contextlib import aclosing
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, StringConstraints

from app.db.documents import Conflict
from app.services.gpt_workspace import MAX_REPLY, GPTWorkspace
from app.services.openai_api import OpenAIRequestError

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
Identifier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]


class Thread(BaseModel):
    title: Title = "새 대화"
    campaign_id: Identifier | None = None


class CampaignLink(BaseModel):
    campaign_id: Identifier


class ImportedMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100000)]


class ImportedThread(Thread):
    imported_id: Identifier
    project: Title | None = None
    created_at: datetime | None = None
    messages: list[ImportedMessage] = Field(min_length=1, max_length=1500)


class Link(BaseModel):
    title: Title
    url: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]


class Question(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)]
    source_ids: list[Annotated[int, Field(gt=0)]] = Field(default_factory=list, max_length=10)
    include_history: bool = False


class Send(Question):
    confirmation: str = Field(pattern=r"^[a-f0-9]{64}$")


class DraftReference(BaseModel):
    draft_id: Identifier
    expected_revision_id: int = Field(gt=0)
    field: Identifier


def _event(kind, value):
    return json.dumps({"type": kind, "value": value}, ensure_ascii=False) + "\n"


def gpt_workspace_router(workspace: GPTWorkspace, access):
    router = APIRouter(prefix="/api", dependencies=[Depends(access)])
    threads = "/gpt/threads"
    thread = threads + "/{thread_id}"
    links = "/campaigns/{campaign_id}/gpt-links"

    @router.get(threads)
    def list_threads():
        return workspace.list()

    @router.post(threads, status_code=201)
    def create(data: Thread):
        return workspace.create(data.title, data.campaign_id)

    @router.post("/gpt/import", status_code=201)
    def import_thread(data: ImportedThread):
        created = data.created_at.isoformat() if data.created_at else None
        return workspace.create(data.title, data.campaign_id, data.imported_id, data.project, created, data.messages)

    @router.get(thread)
    def detail(thread_id: str):
        return workspace.detail(thread_id)

    @router.delete(thread, status_code=204)
    async def delete(thread_id: str):
        workspace.delete(thread_id)

    @router.put(thread + "/campaign", status_code=204)
    def assign_campaign(thread_id: str, data: CampaignLink):
        workspace.link_campaign(thread_id, data.campaign_id)

    @router.get(links)
    def get_links(campaign_id: str):
        return workspace.links(campaign_id)

    @router.post(links, status_code=204)
    def add_link(campaign_id: str, data: Link):
        workspace.save_link(campaign_id, data.title, data.url)

    @router.delete(links + "/{link_id}", status_code=204)
    def delete_link(campaign_id: str, link_id: int):
        workspace.remove_link(campaign_id, link_id)

    @router.post(thread + "/preview")
    def preview(thread_id: str, data: Question):
        payload, _, _, _, digest = workspace.prepare(thread_id, data.question, data.source_ids, data.include_history)
        return {"model": payload["model"], "messages": payload["input"], "instructions": payload["instructions"], "confirmation": digest}

    @router.post(thread + "/send")
    async def send(thread_id: str, data: Send):
        async def stream():
            if thread_id in workspace.active:
                yield _event("error", "이 대화에서 다른 답변을 받고 있습니다.")
                return
            workspace.active.add(thread_id)
            try:
                arguments = thread_id, data.question, data.source_ids, data.include_history
                payload, binding, references, last, digest = workspace.prepare(*arguments)
                if digest != data.confirmation:
                    raise Conflict("대화 또는 연결 상태가 바뀌었습니다. 다시 미리 봐 주세요.")
                key = await workspace.external.client.authorization(binding, payload["model"])
                if workspace.prepare(*arguments)[-1] != digest:
                    raise Conflict("전송 권한 또는 연결 상태가 바뀌었습니다. 다시 미리 봐 주세요.")
                shown = 0
                async with aclosing(workspace.external.client.chat(payload, key)) as events:
                    async for kind, value in events:
                        if kind == "delta":
                            shown += len(value)
                            if shown > MAX_REPLY:
                                raise OpenAIRequestError("GPT 답변이 너무 깁니다. 짧게 답하도록 요청해 주세요.")
                            yield _event("delta", value)
                        elif kind == "completed":
                            answer, phase = value
                            if not answer.strip() or len(answer) > MAX_REPLY:
                                raise OpenAIRequestError("저장할 수 있는 GPT 답변을 받지 못했습니다.")
                            workspace.record(thread_id, data.question, answer, payload["model"], phase, references, last)
                            yield _event("completed", workspace.detail(thread_id))
            except (Conflict, OpenAIRequestError) as error:
                yield _event("error", str(error))
            except KeyError:
                yield _event("error", "대화나 자료를 찾을 수 없습니다. 새로고침해 주세요.")
            except (ValueError, TypeError):
                yield _event("error", "GPT 답변 형식을 읽을 수 없습니다. 다시 시도해 주세요.")
            finally:
                workspace.active.discard(thread_id)

        return StreamingResponse(stream(), media_type="application/x-ndjson")

    @router.post(thread + "/messages/{message_id}/draft")
    def save_to_draft(thread_id: str, message_id: int, data: DraftReference):
        return workspace.save_to_draft(thread_id, message_id, data.draft_id, data.expected_revision_id, data.field)

    return router
