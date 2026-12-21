import json
import re
import unicodedata
from typing import Literal
from uuid import uuid4

from app.db import agent_runs
from app.db.catalog import now
from app.db.database import connection, transaction
from app.db.documents import Conflict, Documents
from app.services.agent_delivery import AgentDelivery
from app.services.campaign_workflow import CampaignWorkflow
from app.services.channels import BANNER_CHANNELS, CHANNELS, PRESS_REQUEST
from app.services.external_policy import text_digest
from app.services.facts import AGENT_REVIEW_FIELDS, agent_review_blocker
from app.services.generation import PENDING

Output = Literal["press_request", "banner15", "banner21"]
Provider = Literal["local", "openai"]
OUTPUTS = (PRESS_REQUEST, *BANNER_CHANNELS)
REQUEST = re.compile(r"(?:보도\s*자료|보도|언론\s*보도)\s*요청\s*서|(?<!\S)요청\s*서")
LENGTHS = r"\d{1,3}\s*자?(?:\s*(?:[,/·와과]|및|또는)\s*\d{1,3}\s*자?)*"
BANNER = re.compile(rf"배너(?:\s*문구)?(?:를|는|로|의)?\s*({LENGTHS})(?!\d)|"
                    rf"(?<!\d)({LENGTHS})\s*(?:이내\s*)?(?:의\s*)?배너")
CHOICE_WORDS = re.compile(r"말고|빼고|제외|대신|또는|아니면")
OTHER_WORK = re.compile(r"보도\s*자료|인터뷰|뉴스레터|앱\s*푸시|프로모션|경쟁\s*교재|성과\s*보고서|마케팅\s*전략")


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
            versions = self._active_versions(campaign_id, db)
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
                "facts": [_fact_preview(fact) for fact in launch["facts"] if fact["field"] in AGENT_REVIEW_FIELDS]}

    def _active_versions(self, campaign_id, db):
        return [version for document in self.documents.list(campaign_id, db)
                for version in document["versions"] if version["active"]]

    def models(self, campaign_id: str, outputs: list[Output], local_status: dict) -> dict:
        generation = self.workflow.generation
        with connection(self.documents.database) as db:
            db.execute("PRAGMA query_only = ON")
            db.execute("BEGIN")
            launch = self.workflow.launch_context(campaign_id, db)
            external = generation.external.settings(db)
            placeholders = ",".join("?" for _ in outputs)
            recent = db.execute(f"""SELECT g.provider FROM generation_requests g JOIN drafts d ON d.id = g.draft_id
                                  WHERE g.campaign_id = ? AND d.deleted_at IS NULL AND g.status = 'succeeded'
                                  AND json_extract(g.context, '$.agent_workflow') = 1 AND d.channel IN ({placeholders})
                                  AND ((g.provider = 'local' AND g.model = ?) OR (g.provider = 'openai' AND g.model = ?))
                                  GROUP BY g.provider HAVING count(DISTINCT d.channel) = ? ORDER BY max(g.rowid) DESC""",
                                (campaign_id, *outputs, generation.model, external["model"], len(set(outputs)))).fetchall()
        blocker = agent_review_blocker(launch)
        required = [fact["confirmed"]["source"] for fact in launch["facts"] if fact["confirmed"]]
        if any(source["needs_review"] or source["garbled"] for source in required):
            blocker = "확정 사실의 원문을 대조한 뒤 교재 정보를 다시 확인해 주세요."
        local_reason = blocker
        if not local_reason:
            if local_status["state"] == "unavailable":
                local_reason = "Ollama 연결을 확인해 주세요."
            elif generation.model in local_status["missing"]:
                local_reason = "설정에 표시된 로컬 생성 모델을 설치해 주세요."
        gpt_reason = blocker
        if not gpt_reason:
            if not external["available"]:
                gpt_reason = "설정에서 GPT 연결과 외부 처리 허용을 확인해 주세요."
            elif any(not source["external_allowed"] for source in required):
                gpt_reason = "확정 교재 정보에 GPT 전송이 허용되지 않은 발췌가 있습니다."

        models = [{"id": "local", "label": "PC 로컬 모델", "model": generation.model,
                   "available": not local_reason, "reason": local_reason},
                  {"id": "openai", "label": "GPT", "model": external["model"],
                   "available": not gpt_reason, "reason": gpt_reason}]
        available = [model["id"] for model in models if model["available"]]
        if len(available) == 1:
            recommended, reason = available[0], "현재 연결 상태와 자료 사용 조건에 맞는 모델입니다."
        elif not available:
            recommended, reason = None, "지금 사용할 수 있는 모델이 없습니다. 아래 연결과 자료 상태를 확인해 주세요."
        else:
            recommended = next((row["provider"] for row in recent if row["provider"] in available), None)
            reason = ("이 작업에서 요청한 산출물을 이전에 작성한 모델입니다." if recommended
                      else "두 모델을 사용할 수 있습니다. 이번에 사용할 실행 방식을 골라 주세요.")
        return {"models": models, "recommended": recommended, "reason": reason}

    def preview(self, campaign_id: str, outputs: list[Output], provider: Provider, source_ids: list[int]):
        with transaction(self.documents.database) as db:
            self._preview(db, campaign_id, outputs, provider, source_ids)
        return self.workflow.proposals(campaign_id, launch_package=True, agent_workflow=True)

    def _preview(self, db, campaign_id, outputs, provider, source_ids):
        launch = self.workflow.launch_context(campaign_id, db)
        if message := agent_review_blocker(launch):
            raise Conflict(message)
        if any(version["status"] in {"queued", "running"} for version in self._active_versions(campaign_id, db)):
            raise Conflict("참고자료 처리가 끝나면 업무 계획과 사용할 원문을 다시 확인해 주세요.")
        return self.workflow.preview(campaign_id, outputs, provider, source_ids, False, launch_package=True,
                                     agent_workflow=True, db=db)

    @staticmethod
    def _require_quick(db, campaign_id):
        if not db.execute("SELECT 1 FROM campaigns WHERE id = ? AND quick = 1 AND deleted_at IS NULL", (campaign_id,)).fetchone():
            raise KeyError(campaign_id)

    @staticmethod
    def _link_step(db, run_id, request_key, attempt, generated):
        db.execute("""INSERT INTO agent_run_steps (run_id, channel, attempt, request_key, generation_request_id)
                      VALUES (?, ?, ?, ?, ?)""",
                   (run_id, generated["context"]["channel"], attempt, request_key, generated["id"]))

    def create_run(self, campaign_id, request_key, goal, outputs, provider, source_ids):
        outputs, question = _outputs(goal, outputs)
        if question:
            raise Conflict(question)
        source_ids = list(dict.fromkeys(source_ids))
        signature = text_digest(json.dumps([goal, outputs, provider, source_ids], ensure_ascii=False))
        with transaction(self.documents.database) as db:
            self._require_quick(db, campaign_id)
            existing = db.execute("SELECT * FROM agent_runs WHERE campaign_id = ? AND request_key = ?",
                                  (campaign_id, request_key)).fetchone()
            if existing:
                if existing["input_signature"] != signature:
                    raise Conflict("요청 내용이 바뀌었습니다. 업무 계획을 다시 확인해 주세요.")
                return self._run_detail(db, existing)
            active = agent_runs.active_run(db, campaign_id)
            if active:
                if active["input_signature"] == signature:
                    return self._run_detail(db, active)
                raise Conflict("이 빠른 작업에 진행 중인 실행이 있습니다. 최근 실행을 이어서 열어 확인해 주세요.")
            run_id = str(uuid4())
            db.execute("INSERT INTO agent_runs (id, campaign_id, request_key, input_signature, goal, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                       (run_id, campaign_id, request_key, signature, goal, now()))
            for generated in self._preview(db, campaign_id, outputs, provider, source_ids):
                self._link_step(db, run_id, request_key, 1, generated)
            return self._run_detail(db, agent_runs.get_run(db, campaign_id, run_id))

    @staticmethod
    def _run_summary(row, steps):
        statuses = {step["status"] if not step["deleted_at"] else "unavailable" for step in steps}
        if row["cancelled_at"]:
            status = "cancelled"
        elif statuses.intersection({"running", "queued"}):
            status = "running"
        elif "preview" in statuses:
            status = "preview"
        else:
            status = "review_ready" if statuses == {"succeeded"} else "needs_attention"
        return {"id": row["id"], "goal": row["goal"], "created_at": row["created_at"], "status": status,
                "outputs": [channel for channel in OUTPUTS if any(step["channel"] == channel for step in steps)]}

    def _run_detail(self, db, row, delivery=None):
        steps = agent_runs.latest_steps(db, row["id"])
        campaign_id = row["campaign_id"]
        proposals = []
        for step in sorted(steps, key=lambda step: OUTPUTS.index(step["channel"])):
            channel = step["channel"]
            run = None if step["deleted_at"] else self.workflow.generation.row(db, campaign_id, step["generation_request_id"])
            previous = None
            if not run or run["status"] != "succeeded":
                prior = db.execute("""SELECT g.id FROM agent_run_steps s JOIN generation_requests g ON g.id = s.generation_request_id
                                      JOIN drafts d ON d.id = g.draft_id WHERE s.run_id = ? AND s.channel = ?
                                      AND d.deleted_at IS NULL AND g.status = 'succeeded' ORDER BY s.attempt DESC LIMIT 1""",
                                   (row["id"], channel)).fetchone()
                if prior:
                    previous = self.workflow.generation.row(db, campaign_id, prior["id"])
            result = run if run and run["status"] == "succeeded" else previous
            if result and delivery is None:
                delivery = AgentDelivery(self.workflow, db, campaign_id)
            proposals.append({"channel": channel, "label": CHANNELS[channel].name, "fields": CHANNELS[channel].fields,
                              "run": run, "previous": previous, "revision_id": step["current_revision_id"] if run else None,
                              "attempt": step["attempt"], "local_retried": step["local_retried_at"] is not None,
                              "delivery": delivery.describe(result) if result else None})
        return {**self._run_summary(row, steps), "proposals": proposals}

    def runs(self, campaign_id):
        with connection(self.documents.database) as db:
            db.execute("BEGIN")
            self._require_quick(db, campaign_id)
            rows = db.execute("SELECT * FROM agent_runs WHERE campaign_id = ? ORDER BY created_at DESC, rowid DESC LIMIT 20",
                              (campaign_id,)).fetchall()
            return [self._run_summary(row, agent_runs.latest_steps(db, row["id"])) for row in rows]

    def run(self, campaign_id, run_id):
        with connection(self.documents.database) as db:
            db.execute("BEGIN")
            self._require_quick(db, campaign_id)
            return self._run_detail(db, agent_runs.get_run(db, campaign_id, run_id))

    def handoff(self, campaign_id, run_id, choices, details, review_confirmed):
        if not review_confirmed:
            raise Conflict("내려받기 전에 선택한 요청서와 배너를 검토했다고 확인해 주세요.")
        with connection(self.documents.database) as db:
            db.execute("BEGIN")
            self._require_quick(db, campaign_id)
            row = agent_runs.get_run(db, campaign_id, run_id)
            delivery = AgentDelivery(self.workflow, db, campaign_id)
            execution = self._run_detail(db, row, delivery)
            return delivery.archive(choices, execution["proposals"], details)

    def confirm(self, campaign_id, run_id, requests):
        with transaction(self.documents.database) as db:
            self._require_quick(db, campaign_id)
            row = agent_runs.get_run(db, campaign_id, run_id)
            if row["cancelled_at"]:
                raise Conflict("취소한 실행입니다. 새 계획에서 초안을 요청해 주세요.")
            steps = {step["generation_request_id"]: step for step in agent_runs.latest_steps(db, run_id)}
            pending = {}
            for request in requests:
                step = steps.get(request.id)
                if step is None or step["deleted_at"]:
                    raise Conflict("이 실행에서 현재 미리 본 제안을 선택해 주세요.")
                if step["status"] == "preview":
                    pending.setdefault(request.id, request)
                elif step["status"] not in {"queued", "running", "succeeded"}:
                    raise Conflict("미리보기를 다시 만든 뒤 요청해 주세요.")
            if pending:
                self.workflow.start(campaign_id, pending.values(), True, agent_workflow=True, db=db)
            return self._run_detail(db, row)

    def retry(self, campaign_id, run_id, channel, request_key, request_id, feedback=None, variant_index=None):
        with transaction(self.documents.database) as db:
            self._require_quick(db, campaign_id)
            row = agent_runs.get_run(db, campaign_id, run_id)
            if row["cancelled_at"]:
                raise Conflict("취소한 실행입니다. 새 계획에서 초안을 요청해 주세요.")
            if db.execute("SELECT 1 FROM agent_run_steps WHERE run_id = ? AND channel = ? AND request_key = ?",
                          (run_id, channel, request_key)).fetchone():
                return self._run_detail(db, row)
            active = agent_runs.active_run(db, campaign_id)
            if active and active["id"] != run_id:
                raise Conflict("이 빠른 작업에 다른 실행이 진행 중입니다. 현재 실행을 먼저 확인해 주세요.")
            step = next((item for item in agent_runs.latest_steps(db, run_id) if item["channel"] == channel), None)
            allowed = {"succeeded"} if feedback else {"failed", "cancelled"}
            if not step or step["generation_request_id"] != request_id or step["status"] not in allowed or step["deleted_at"]:
                raise Conflict("현재 실행 상태를 다시 확인한 뒤 이 채널을 요청해 주세요.")
            previous = self.workflow.generation.row(db, campaign_id, request_id)
            if feedback:
                generated = self.workflow.feedback(campaign_id, channel, request_id, feedback, variant_index, db=db)
            else:
                source_ids = [source["revision_id"] for source in previous["context"]["sources"]]
                generated, = self._preview(db, campaign_id, [channel], previous["provider"], source_ids)
            self._link_step(db, run_id, request_key, step["attempt"] + 1, generated)
            return self._run_detail(db, row)

    def cancel(self, campaign_id, run_id):
        with transaction(self.documents.database) as db:
            self._require_quick(db, campaign_id)
            row = agent_runs.get_run(db, campaign_id, run_id)
            if not row["cancelled_at"]:
                for step in agent_runs.latest_steps(db, run_id):
                    if not step["deleted_at"] and step["status"] in PENDING:
                        self.workflow.generation.transition(campaign_id, step["generation_request_id"], False, db=db)
                db.execute("UPDATE agent_runs SET cancelled_at = ? WHERE id = ?", (now(), run_id))
                row = agent_runs.get_run(db, campaign_id, run_id)
            return self._run_detail(db, row)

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
        if message := agent_review_blocker(launch):
            return message, "needs_review"
        return "업무 계획을 확인할 수 있습니다.", "ready"
