from app.db.documents import Conflict
from app.services.channels import PRESS_REQUEST
from app.services.facts import active_evidence
from app.services.generation import selected_result
from app.services.review_handoff import agent_proposal_issue, launch_archive


class AgentDelivery:
    def __init__(self, workflow, db, campaign_id):
        self.workflow = workflow
        self.db = db
        self.campaign_id = campaign_id
        self.launch = workflow.launch_context(campaign_id, db)
        self.evidence = {item["revision_id"]: item for item in active_evidence(db, campaign_id)}

    def describe(self, run):
        result = run["result"]
        indexes = range(len(result["variants"])) if result.get("variants") else [None]
        variants = [{"index": index, "issue": self._issue(run, selected_result(result, index))} for index in indexes]
        return {"id": run["id"], "variants": variants, "edited": self._edited(run)}

    def _issue(self, run, result, rules=None):
        if issue := agent_proposal_issue(run, result, self.launch, self.evidence, rules):
            return issue
        if set(result["citations"]).intersection(self.launch["excluded_source_ids"]):
            return "다른 판본이거나 확정값과 다른 발췌를 포함합니다. 인용 근거를 다시 선택해 주세요."
        return ""

    def _edited(self, run):
        if not run["applied_revision_id"]:
            return None
        drafts = self.workflow.drafts
        draft = drafts.get_row(self.db, self.campaign_id, run["draft_id"])
        revision = drafts.revision(self.db, draft["id"], draft["current_revision_id"])
        origin = self.db.execute("""WITH RECURSIVE ancestry(id) AS (
            SELECT id FROM draft_revisions WHERE id = ? AND draft_id = ?
            UNION
            SELECT previous.id FROM ancestry a JOIN draft_revisions current ON current.id = a.id
            JOIN draft_revisions previous ON previous.id = json_extract(current.external_inputs, '$.previous')
            AND previous.draft_id = current.draft_id
        ) SELECT g.id FROM ancestry a JOIN generation_requests g ON g.applied_revision_id = a.id
          ORDER BY a.id DESC LIMIT 1""", (revision["id"], draft["id"])).fetchone()
        if not origin or origin["id"] != run["id"] or draft["state"] not in {"reviewed", "exported"}:
            return None
        return {"revision_id": revision["id"], "version": revision["version"], "fields": revision["fields"],
                "issue": self._issue(run, revision, revision["rules"])}

    def archive(self, choices, proposals, details):
        results = {}
        for proposal in proposals:
            run = proposal["run"]
            if not run or run["status"] != "succeeded":
                run = proposal["previous"]
            if run:
                results[run["id"]] = (run, proposal["delivery"])
        entries = []
        for choice in choices:
            if choice.id not in results:
                raise Conflict("이 실행에서 검토할 수 있는 최신 결과만 선택해 주세요.")
            run, delivery = results[choice.id]
            channel = run["context"]["channel"]
            if choice.revision_id is not None:
                edited = delivery["edited"]
                if not edited or edited["revision_id"] != choice.revision_id or choice.variant_index is not None:
                    raise Conflict("편집본이 바뀌었거나 검토 완료 상태가 아닙니다. 현재 편집본을 다시 확인해 주세요.")
                if edited["issue"]:
                    raise Conflict(edited["issue"])
                fields = edited["fields"]
            else:
                variant = next((item for item in delivery["variants"] if item["index"] == choice.variant_index), None)
                if variant is None:
                    raise Conflict("검토한 배너 후보를 다시 선택해 주세요.")
                if variant["issue"]:
                    raise Conflict(variant["issue"])
                fields = selected_result(run["result"], choice.variant_index)["fields"]
            entries.append((channel, fields, run["result"]["questions"]))
        return launch_archive(entries, details, self.launch["facts"], True, self.workflow.drafts.proposal_docx, require_request=False)
