import io
from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field, StringConstraints

from app.db.catalog import Catalog
from app.db.database import connection, transaction
from app.db.documents import Documents
from app.services.ads import Ads
from app.services.channels import CHANNELS, INSTAGRAM, PRESS_REQUEST, TEMPLATE_VERSION, valid_link
from app.services.drafts import Drafts
from app.services.facts import Facts
from app.services.generation import Generation

Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Note = Annotated[str, StringConstraints(max_length=5000)]


class ConfirmFact(BaseModel):
    candidate_id: Short
    scope: Short
    reviewer: Short
    reason: Short


class DraftCreate(BaseModel):
    channel: Short


class Current(BaseModel):
    expected_revision_id: int = Field(gt=0)


class ApplyProposal(Current):
    variant_index: int | None = Field(default=None, ge=0)


class Rules(BaseModel):
    limits: dict[str, Annotated[int, Field(ge=1, le=500)]] = Field(max_length=12)
    blocked: list[Short] = Field(max_length=30)


class DraftSave(Current):
    fields: dict[str, Note] = Field(max_length=12)
    rules: Rules
    citations: list[Annotated[int, Field(gt=0)]] = Field(max_length=30)
    reason: Short = "편집 내용 저장"


class DraftReview(Current):
    state: Literal["writing", "review_needed", "reviewed"]
    note: Note = ""
    review_on: date | None = None


class DraftReuse(Current):
    source_revision_id: int = Field(gt=0)
    source_field: Short
    target_field: Short


class Publication(Current):
    outcome: Literal["posted", "failed"]
    url: Annotated[str, StringConstraints(max_length=2000)] = ""
    occurred_at: datetime
    note: Note = ""


class Export(Current):
    format: Literal["txt", "md", "docx", "handoff"]


class Preview(BaseModel):
    purpose: Literal["draft", "question"]
    provider: Literal["local", "demo", "openai"] = "local"
    draft_id: str | None = Field(default=None, max_length=60)
    question: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""
    candidate_ids: list[Short] = Field(default_factory=list, max_length=9)
    source_ids: list[Annotated[int, Field(gt=0)]] = Field(default_factory=list, max_length=10)
    related_revision_id: int | None = Field(default=None, gt=0)
    previous_request_id: str | None = Field(default=None, max_length=60)
    include_memo: bool = False


class Start(BaseModel):
    external_confirmation: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


SAMPLE = [
    ("가상 교재 편집부 자료.md", "교재명: 한걸음 수학\n과목: 수학\n학년: 초등학교 사학년\n교육과정: 개정 교육과정\n구성: 개념 설명과 단원별 연습\n특장점: 단계별 학습\n수록 문항 수: 120문항"),
    ("가상 교재 유통 자료.md", "교재명: 한걸음 수학\n수록 문항 수: 125문항\n출시일: 2026-03-05"),
]


def _work(catalog: Catalog, documents: Documents, facts: Facts, drafts: Drafts, ads: Ads, today: date) -> dict:
    suggestions, dates, recent = [], [], []
    campaigns = catalog.campaigns()
    for campaign in campaigns:
        campaign_id = campaign["id"]
        entries = drafts.list(campaign_id)
        publications = {}
        for record in drafts.publications(campaign_id):
            publications.setdefault(record["draft_id"], record)
        latest = next((item for item in entries if item["channel"] == "press" and any(item["fields"].values())), None)
        if not latest:
            latest = next((item for item in entries if item["channel"] == PRESS_REQUEST and item["state"] in {"reviewed", "exported"}), None)
        for key in ("release_date", "deadline"):
            if campaign[key]:
                dates.append({"date": campaign[key], "title": campaign["title"], "kind": "출시" if key == "release_date" else "자료 마감",
                              "campaign_id": campaign_id})
        reviewable = [fact for fact in facts.table(campaign_id) if fact["candidates"]]
        if not reviewable:
            has_documents = bool(documents.list(campaign_id))
            suggestions.append({
                "campaign_id": campaign_id, "campaign": campaign["title"], "tab": "documents",
                "title": "근거로 쓸 자료 확인" if has_documents else "교재 자료 등록", "note": "",
            })
        for fact in reviewable:
            if fact["question"]:
                suggestions.append({"campaign_id": campaign_id, "campaign": campaign["title"], "tab": "facts", "field": fact["field"],
                                    "title": f"{fact['label']} 확인", "note": fact["question"]})
        if latest:
            for key in ("banner15", "push"):
                if not any(item["channel"] == key and any(item["fields"].values()) for item in entries):
                    suggestions.append({"campaign_id": campaign_id, "campaign": campaign["title"], "tab": "content", "channel": key,
                                        "title": f"{CHANNELS[key].name} 초안 작성", "related": latest["current_revision_id"],
                                        "note": f"{CHANNELS[latest['channel']].name} 참고"})
        if campaign["ads_enabled"] and (pending := ads.unresolved_overlaps(campaign_id)):
            suggestions.append({"campaign_id": campaign_id, "campaign": campaign["title"], "tab": "ads",
                                "title": "광고 집계 기준 선택", "note": f"겹치는 범위 {pending}곳은 선택 전까지 합산하지 않습니다."})
        for item in entries:
            label = CHANNELS[item["channel"]].name
            shared = {"title": label, "campaign_id": campaign_id, "draft_id": item["id"], "state": item["state"]}
            recent.append({**shared, "date": item["updated_at"], "kind": campaign["title"]})
            publication = publications.get(item["id"])
            failed = bool(publication and publication["outcome"] == "failed")
            if item["review_on"]:
                dates.append({**shared, "date": item["review_on"], "kind": "검토 예정"})
            if item["state"] == "exported" and item["exported_at"]:
                dates.append({**shared, "date": item["exported_at"][:10], "timestamp": item["exported_at"], "kind": "내보낸 편집본"})
            if publication:
                dates.append({**shared, "date": publication["occurred_at"][:10], "timestamp": publication["occurred_at"],
                              "kind": "게시 실패" if failed else "게시 확인"})
            if item["state"] == "review_needed" or failed:
                suggestions.append({"campaign_id": campaign_id, "campaign": campaign["title"], "tab": "content", "draft_id": item["id"],
                                    "title": f"{label} {'게시 결과 확인' if failed else '검토'}",
                                    "note": publication["note"] if failed else item["review_note"]})
    dates.sort(key=lambda entry: entry["date"])
    recent.sort(key=lambda entry: entry["date"], reverse=True)
    return {"campaigns": campaigns, "dates": dates, "suggestions": suggestions, "recent": recent[:6], "today": today.isoformat()}


def editorial_router(catalog: Catalog, documents: Documents, facts: Facts, drafts: Drafts, generation: Generation, ads: Ads, access) -> APIRouter:
    router = APIRouter(prefix="/api", dependencies=[Depends(access)])
    path = "/campaigns/{campaign_id}"

    @router.get("/workspace")
    def workspace(today: date | None = None):
        return _work(catalog, documents, facts, drafts, ads, today or date.today())

    @router.post("/demo", status_code=201)
    def demo():
        campaign = catalog.create("한걸음 수학 가상 교재", "가상 판본", "가상 교재 출시 데모", "편집부와 유통 자료의 수록 문항 수를 대조해 주세요.", "2026-03-05", None)
        with transaction(catalog.database) as db:
            db.execute("UPDATE campaigns SET is_demo = 1 WHERE id = ?", (campaign["id"],))
        for filename, content in SAMPLE:
            sha, size = documents.workspace.store_original(io.BytesIO(content.encode()))
            documents.register(campaign["id"], filename, "markdown", sha, size, 1)
        return catalog.campaign(campaign["id"])

    @router.get(path + "/facts")
    def fact_list(campaign_id: str):
        return facts.table(campaign_id)

    @router.post(path + "/facts/{field}/confirm")
    def confirm(campaign_id: str, field: str, data: ConfirmFact):
        return facts.confirm(campaign_id, field, data.candidate_id, data.scope, data.reviewer, data.reason)

    @router.get(path + "/content")
    def content(campaign_id: str):
        campaign = catalog.campaign(campaign_id)
        return {"drafts": drafts.list(campaign_id), "templates": CHANNELS, "template_version": TEMPLATE_VERSION,
                "is_demo": bool(campaign["is_demo"]), "reusable": drafts.reusable(campaign_id)}

    @router.post(path + "/content", status_code=201)
    def create(campaign_id: str, data: DraftCreate):
        if data.channel == INSTAGRAM:
            raise KeyError(data.channel)
        return drafts.create(campaign_id, data.channel)

    @router.get(path + "/content/{draft_id}")
    def detail(campaign_id: str, draft_id: str):
        return drafts.detail(campaign_id, draft_id)

    @router.put(path + "/content/{draft_id}")
    def save(campaign_id: str, draft_id: str, data: DraftSave):
        return drafts.save(campaign_id, draft_id, data.expected_revision_id, data.fields, data.rules.model_dump(), data.citations, data.reason)

    @router.post(path + "/content/{draft_id}/press-starter")
    def press_starter(campaign_id: str, draft_id: str, data: Current):
        return drafts.start_press_request(campaign_id, draft_id, data.expected_revision_id)

    @router.get(path + "/content/{draft_id}/revisions/{revision_id}")
    def revision(campaign_id: str, draft_id: str, revision_id: int):
        with connection(catalog.database) as db:
            drafts.get_row(db, campaign_id, draft_id)
            return drafts.revision(db, draft_id, revision_id)

    @router.post(path + "/content/{draft_id}/revisions/{revision_id}/restore")
    def restore(campaign_id: str, draft_id: str, revision_id: int, data: Current):
        return drafts.restore(campaign_id, draft_id, data.expected_revision_id, revision_id)

    @router.post(path + "/content/{draft_id}/reuse")
    def reuse(campaign_id: str, draft_id: str, data: DraftReuse):
        return drafts.reuse(campaign_id, draft_id, data.expected_revision_id, data.source_revision_id, data.source_field, data.target_field)

    @router.post(path + "/content/{draft_id}/review")
    def review(campaign_id: str, draft_id: str, data: DraftReview):
        return drafts.review(campaign_id, draft_id, data.expected_revision_id, data.state, data.note, data.review_on.isoformat() if data.review_on else None)

    @router.post(path + "/content/{draft_id}/publication", status_code=204)
    def publication(campaign_id: str, draft_id: str, data: Publication):
        if (data.url and not valid_link(data.url)) or (data.outcome == "posted" and not data.url):
            raise HTTPException(status_code=422, detail="게시 결과에 올바른 웹 주소를 입력해 주세요.")
        drafts.publication(campaign_id, draft_id, data.expected_revision_id, data.outcome, data.url, data.occurred_at.isoformat(), data.note)

    @router.post(path + "/content/{draft_id}/export")
    def export(campaign_id: str, draft_id: str, data: Export):
        mime = {"txt": "text/plain", "md": "text/markdown", "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                "handoff": "application/zip"}
        extension = "zip" if data.format == "handoff" else data.format
        return Response(drafts.export(campaign_id, draft_id, data.expected_revision_id, data.format), media_type=mime[data.format],
                        headers={"Content-Disposition": f'attachment; filename="draft-{data.expected_revision_id}.{extension}"'})

    @router.get(path + "/generation/options")
    def options(campaign_id: str):
        return generation.options(campaign_id)

    @router.get(path + "/generation")
    def requests(campaign_id: str, draft_id: str | None = None, questions_only: bool = False):
        catalog.campaign(campaign_id)
        return generation.recent(campaign_id, draft_id, questions_only=questions_only)

    @router.post(path + "/generation", status_code=201)
    def preview(campaign_id: str, data: Preview):
        return generation.preview(campaign_id, data.purpose, data.provider, data.draft_id, data.question, data.candidate_ids,
                                  data.source_ids, data.related_revision_id, data.include_memo, data.previous_request_id)

    @router.get(path + "/generation/{request_id}")
    def generated(campaign_id: str, request_id: str):
        return generation.get(campaign_id, request_id)

    @router.post(path + "/generation/{request_id}/start")
    def start(campaign_id: str, request_id: str, data: Start | None = None):
        return generation.transition(campaign_id, request_id, start=True, external_confirmation=data.external_confirmation if data else None)

    @router.post(path + "/generation/{request_id}/cancel")
    def cancel(campaign_id: str, request_id: str):
        return generation.transition(campaign_id, request_id, start=False)

    @router.post(path + "/generation/{request_id}/apply")
    def apply(campaign_id: str, request_id: str, data: ApplyProposal):
        return generation.apply(campaign_id, request_id, data.expected_revision_id, data.variant_index)

    return router
