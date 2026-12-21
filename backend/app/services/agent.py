import re
import unicodedata
from typing import Literal

from app.db.database import connection
from app.db.documents import Documents
from app.services.campaign_workflow import CampaignWorkflow
from app.services.channels import BANNER_CHANNELS, CHANNELS, PRESS_REQUEST

Output = Literal["press_request", "banner15", "banner21"]
OUTPUTS = (PRESS_REQUEST, *BANNER_CHANNELS)
REQUEST = re.compile(r"(?:보도\s*자료|보도|언론\s*보도)\s*요청\s*서|(?<!\S)요청\s*서")
LENGTHS = r"\d{1,3}\s*자?(?:\s*(?:[,/·와과]|및|또는)\s*\d{1,3}\s*자?)*"
BANNER = re.compile(rf"배너(?:\s*문구)?(?:를|는|로|의)?\s*({LENGTHS})(?!\d)|"
                    rf"(?<!\d)({LENGTHS})\s*(?:이내\s*)?(?:의\s*)?배너")
CHOICE_WORDS = re.compile(r"말고|빼고|제외|대신|또는|아니면")
OTHER_WORK = re.compile(r"보도\s*자료|인터뷰|뉴스레터|앱\s*푸시|프로모션|경쟁\s*교재|성과\s*보고서|마케팅\s*전략")
REVIEW_FIELDS = {"book_title", "edition", "release", "items"}


def _outputs(goal: str, selected: list[Output]) -> tuple[list[str], str]:
    text = unicodedata.normalize("NFKC", goal)
    requested = {PRESS_REQUEST} if REQUEST.search(text) else set()
    lengths = {int(value) for match in BANNER.finditer(text)
               for value in re.findall(r"\d+", match[1] or match[2])}
    supported = {CHANNELS[channel].limits["copy"]: channel for channel in BANNER_CHANNELS}
    requested.update(supported[length] for length in lengths if length in supported)
    choices = set(selected)
    if (OTHER_WORK.search(REQUEST.sub("", text)) or lengths - supported.keys()
            or (requested and CHOICE_WORDS.search(text))):
        question = "이 계획에서는 보도자료 요청서와 15자·21자 배너를 준비할 수 있어요. 만들 결과만 다시 적거나, 목표를 비우고 아래에서 골라 주세요."
    elif (choices and requested - choices) or ("배너" in text and not (lengths or choices.intersection(BANNER_CHANNELS))):
        question = "목표에서 만들 결과를 한 가지로 확인하기 어려워요. 목표와 아래 선택을 맞추거나 원하는 배너 글자 수를 골라 주세요."
    elif not (choices or requested):
        question = "어떤 결과를 준비할까요? 예를 들어 ‘보도자료 요청서와 21자 배너’를 적거나 아래에서 골라 주세요."
    else:
        question = ""
    return [output for output in OUTPUTS if output in (choices or requested)], question


def _fact_preview(fact: dict) -> dict:
    confirmed = fact["confirmed"]
    if confirmed:
        state, message = "confirmed", ""
    elif not fact["candidates"]:
        state, message = "missing", fact["question"]
    elif fact["selection_required"] or fact["requires_identity"]:
        state, message = "conflict", fact["question"]
    elif fact["needs_ocr"]:
        state, message = "ocr_review", fact["question"]
    else:
        state, message = "confirmation", fact["question"] or f"사용할 {fact['label']}을(를) 원문에서 확인해 주세요."

    examples = {}
    for item in ([confirmed] if confirmed else []) + fact["candidates"]:
        key = (item["value"], item["unit"], item["other_edition"])
        examples.setdefault(key, item)
    return {"field": fact["field"], "label": fact["label"], "state": state, "message": message,
            "candidates": list(examples.values())[:6], "confirmed_id": confirmed["id"] if confirmed else None}


def _steps(outputs: list[str]) -> list[dict]:
    steps = [
        {"id": "materials", "label": "참고자료 정리", "description": "원문 발췌와 핵심 단어를 살펴봅니다."},
        {"id": "facts", "label": "교재 정보 확인", "description": "교재명·판본과 출간일·문항 수의 원문을 확인합니다."},
    ]
    for output in outputs:
        channel = CHANNELS[output]
        description = ("언론보도 담당자에게 전달할 Word 요청서를 준비합니다." if output == PRESS_REQUEST
                       else f"공백과 문장부호를 포함해 {channel.limits['copy']}자 이내 후보를 준비합니다.")
        steps.append({"id": output, "label": channel.name, "description": description})
    steps.append({"id": "review", "label": "문구 검토와 전달 준비", "description": "근거와 채널 규격을 확인하고 사용할 결과를 고릅니다."})
    return steps


class Agent:
    def __init__(self, documents: Documents, workflow: CampaignWorkflow):
        self.documents = documents
        self.workflow = workflow

    def plan(self, campaign_id: str, goal: str, selected: list[Output]) -> dict:
        outputs, question = _outputs(goal, selected)
        with connection(self.documents.database) as db:
            db.execute("PRAGMA query_only = ON")
            db.execute("BEGIN")
            launch = self.workflow.launch_context(campaign_id, db)
            versions = [version for document in self.documents.list(campaign_id, db)
                        for version in document["versions"] if version["active"]]
            excluded = set(launch["excluded_source_ids"])
            overview = ({} if launch["identity_unresolved"]
                        else self.workflow.material_overview(db, campaign_id, excluded))

        processing = any(version["status"] in {"queued", "running"} for version in versions)
        current, status = self._next(question, versions, processing, launch, overview)
        return {"outputs": [{"id": output, "label": CHANNELS[output].name} for output in outputs],
                "status": status, "message": current, "steps": [] if question else _steps(outputs),
                "materials": [{key: version[key] for key in ("id", "filename", "status")} for version in versions],
                "highlights": [source for doc in overview.get("documents", []) for source in doc["highlights"]
                               if not source["needs_review"] and not source["garbled"]][:6],
                "keywords": overview.get("keywords", []), "excluded_sources": len(excluded),
                "facts": [_fact_preview(fact) for fact in launch["facts"] if fact["field"] in REVIEW_FIELDS]}

    @staticmethod
    def _next(question, versions, processing, launch, overview):
        if question:
            return question, "choose_outputs"
        if not versions:
            return "교재 소개서나 서지 등 참고자료를 먼저 올려 주세요.", "needs_materials"
        if processing:
            return "참고자료를 처리 중입니다. 처리가 끝나면 계획을 다시 확인해 주세요.", "processing_materials"
        if launch["identity_unresolved"]:
            return "자료에 서로 다른 교재명이나 판본이 있습니다. 교재 정보 확인에서 이번 작업에 사용할 원문을 골라 주세요.", "needs_review"
        if not overview["suggested_source_ids"]:
            return "사용할 수 있는 발췌가 없습니다. 자료 처리 결과를 확인하거나 교재 소개 자료를 더 올려 주세요.", "needs_materials"
        for fact in launch["facts"]:
            if fact["field"] in REVIEW_FIELDS and not fact["confirmed"] and (
                    fact["field"] == "book_title" or fact["selection_required"] or fact["needs_ocr"]
                    or (fact["field"] == "edition" and fact["candidates"])):
                return (fact["question"] or f"사용할 {fact['label']}과 해당 원문을 확인해 주세요."), "needs_review"
        return "업무 계획을 확인할 수 있습니다.", "ready"
