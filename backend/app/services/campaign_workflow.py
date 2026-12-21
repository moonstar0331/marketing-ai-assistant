import re
import unicodedata
from collections import Counter, defaultdict
from contextlib import nullcontext
from itertools import islice, zip_longest

from app.db.database import connection, transaction
from app.db.documents import Conflict
from app.services.channels import CHANNELS, PRESS_REQUEST
from app.services.followups import compact
from app.services.generation import PENDING, selected_result
from app.services.press_requests import (DETAILS, EXERCISE, PRESS_SOURCE_LIMIT, TOPICS, detailed_press_sources,
                                         garbled_text, recommended_press_sources)
from app.services.review_handoff import REQUEST_DETAILS, handoff_checklist, zip_outputs
from app.services.search import SOURCE_ROWS, evidence_hit

WORKFLOW_CHANNELS = (PRESS_REQUEST, "press", "banner15", "banner21")
DIRECTIONS = {
    PRESS_REQUEST: "유관부서의 참고자료로 언론보도 담당자에게 전달할 출간 요청서를 작성하세요.",
    "press": "출간 소식과 교재의 차별점을 전달하는 언론 배포용 보도자료 초안을 작성하세요. 발언이나 구매 정보를 지어내지 마세요.",
    "banner15": "교재의 핵심 장점이 드러나는 공백 포함 15자 이내 배너 문구를 제안하세요.",
    "banner21": "독자에게 전달할 핵심 장점이 드러나는 공백 포함 21자 이내 배너 문구를 제안하세요.",
}
TOKEN = re.compile(r"[가-힣]{2,}|[A-Za-z][A-Za-z0-9-]{1,}")
PARTICLE = re.compile(r"(?:입니다|합니다|됩니다|에서|으로|에게|까지|부터|처럼|만을|이란|과의|와의|에|의|은|는|이|가|를|을|과|와|도|로)$")
STOP = set("교재 자료 파일 소개 안내 내용 아래 이번 다음 통해 통해서 위한 하고 하는 있으며 경우 선택 사용 확인 학생들이 대상 책소개 그리고 또한 에서 다음과 입니다".split())
GUIDED_SOURCE_LIMIT = 7


def _key_terms(excerpts, limit):
    counts = Counter()
    for excerpt in excerpts:
        text = unicodedata.normalize("NFC", excerpt["text"])
        terms = set()
        for token in TOKEN.findall(text):
            root = PARTICLE.sub("", token) if len(token) >= 4 else token
            if root not in STOP and len(root) >= 2:
                terms.add(root.casefold() if not root.isupper() else root)
        terms.update(DETAILS.findall(text))
        terms.update(TOPICS.findall(text))
        for term in terms:
            counts[term] += 2 if DETAILS.search(term) else 1
    ranked = sorted(counts, key=lambda term: (-counts[term], not bool(DETAILS.search(term)), -len(term), term))
    return ranked[:limit]


class CampaignWorkflow:
    def __init__(self, generation, drafts):
        self.generation = generation
        self.drafts = drafts
        self.database = generation.database

    @staticmethod
    def _campaign(db, campaign_id):
        campaign = db.execute("SELECT is_demo, quick FROM campaigns WHERE id = ? AND deleted_at IS NULL", (campaign_id,)).fetchone()
        if campaign is None:
            raise KeyError(campaign_id)
        return campaign

    @staticmethod
    def _sources(db, campaign_id):
        rows = db.execute(SOURCE_ROWS + " AND d.campaign_id = ? AND v.id = d.active_version_id ORDER BY r.id", (campaign_id,))
        return ({**evidence_hit(row), "approved": bool(row["approved"]), "external_allowed": bool(row["external_allowed"]),
                 "garbled": garbled_text(row["text"], row["method"])}
                for row in rows if row["text"].strip())

    def overview(self, campaign_id):
        with connection(self.database) as db:
            campaign = self._campaign(db, campaign_id)
            return {**self.material_overview(db, campaign_id), "external": self.generation.external.settings(db),
                    "is_demo": bool(campaign["is_demo"])}

    def material_overview(self, db, campaign_id, excluded=()):
        by_document = defaultdict(list)
        for source in self._sources(db, campaign_id):
            if source["revision_id"] not in excluded:
                by_document[source["version_id"]].append(source)
        documents = []
        seen = []
        for sources in by_document.values():
            by_id = {item["revision_id"]: item for item in sources}
            recommended = recommended_press_sources(sources)
            ranked = [by_id[key] for key in recommended]
            if len(ranked) < 3:
                candidates = (item for item in sources if not item["needs_review"] and not item["garbled"]
                              and not EXERCISE.search(item["text"][:240]) and item["revision_id"] not in recommended)
                ranked.extend(islice(candidates, 12))
            merged = {}
            for item in ranked or sources[:3]:
                merged.setdefault(compact(item["text"], 260), item)
            highlights = [dict(item, text=text) for text, item in list(merged.items())[:3]]
            seen.append(highlights)
            documents.append({"version_id": sources[0]["version_id"], "title": sources[0]["document_title"],
                              "count": len(sources), "highlights": highlights, "keywords": _key_terms(highlights, 8)})
        candidates = [item for group in zip_longest(*seen) for item in group
                      if item and not item["needs_review"] and not item["garbled"]]
        by_id = {item["revision_id"]: item for sources in by_document.values() for item in sources}
        press_sources = [dict(by_id[key], text=compact(by_id[key]["text"], 260))
                         for key in detailed_press_sources(list(by_id.values()))]
        return {"documents": documents, "keywords": _key_terms(candidates, 12), "source_limit": GUIDED_SOURCE_LIMIT,
                "suggested_source_ids": [item["revision_id"] for item in candidates[:GUIDED_SOURCE_LIMIT]],
                "press_sources": press_sources, "press_source_limit": PRESS_SOURCE_LIMIT}

    @staticmethod
    def _linked_draft(db, campaign_id, channel):
        return db.execute("""SELECT d.* FROM campaign_proposal_drafts w JOIN drafts d ON d.id = w.draft_id
                             WHERE w.campaign_id = ? AND w.channel = ? AND d.deleted_at IS NULL""",
                          (campaign_id, channel)).fetchone()

    def proposals(self, campaign_id, launch_package=False, *, agent_workflow=False):
        with connection(self.database) as db:
            self._campaign(db, campaign_id)
            items = []
            for channel in WORKFLOW_CHANNELS:
                draft = self._linked_draft(db, campaign_id, channel)
                run = previous = None
                if draft:
                    query = "SELECT id FROM generation_requests WHERE draft_id = ? AND json_extract(context, '$.workflow') = 1"
                    if launch_package:
                        query += " AND json_extract(context, '$.launch_package') = 1"
                    if agent_workflow:
                        query += " AND json_extract(context, '$.agent_workflow') = 1"
                    last = db.execute(query + " ORDER BY rowid DESC LIMIT 1", (draft["id"],)).fetchone()
                    if last:
                        run = self.generation.row(db, campaign_id, last["id"])
                        if run["status"] != "succeeded":
                            succeeded = db.execute(query + " AND status = 'succeeded' ORDER BY rowid DESC LIMIT 1", (draft["id"],)).fetchone()
                            if succeeded:
                                previous = self.generation.row(db, campaign_id, succeeded["id"])
                items.append({"channel": channel, "label": CHANNELS[channel].name, "fields": CHANNELS[channel].fields,
                              "run": run, "previous": previous,
                              "revision_id": draft["current_revision_id"] if draft else None})
            return items

    def launch_context(self, campaign_id, db=None):
        if db is None:
            with connection(self.database) as reader:
                return self.launch_context(campaign_id, reader)
        if not self._campaign(db, campaign_id)["quick"]:
            raise KeyError(campaign_id)
        return self.generation.facts.launch_context(campaign_id, db)

    def _package_sources(self, db, campaign_id, source_ids):
        launch = self.launch_context(campaign_id, db)
        confirmed = [row["confirmed"] for row in launch["facts"] if row["confirmed"]]
        if launch["identity_unresolved"] or not confirmed:
            raise Conflict("교재 정보에서 이번 작업의 교재명·판본과 사용할 사실을 먼저 확인해 주세요.")
        ids = list(dict.fromkeys([*(item["source"]["revision_id"] for item in confirmed), *source_ids]))
        if set(ids).intersection(launch["excluded_source_ids"]):
            raise Conflict("다른 교재·판본 또는 확정값과 다른 원문이 포함되었습니다. 교재 정보와 원문 선택을 다시 확인해 주세요.")
        return ids, [item["id"] for item in confirmed]

    def preview(self, campaign_id, channels, provider, source_ids, authorize_sources, launch_package=False, *,
                agent_workflow=False, db=None):
        return_proposals = db is None
        generated = []
        with (nullcontext(db) if db is not None else transaction(self.database)) as db:
            self._campaign(db, campaign_id)
            facts = None
            if launch_package:
                source_ids, facts = self._package_sources(db, campaign_id, source_ids)
            limit = PRESS_SOURCE_LIMIT if provider == "openai" and PRESS_REQUEST in channels else GUIDED_SOURCE_LIMIT
            if len(source_ids) > limit:
                raise Conflict(f"사용할 원문을 {limit}개 이하로 선택해 주세요.")
            sources = {item["revision_id"]: item for item in self._sources(db, campaign_id) if item["revision_id"] in source_ids}
            if set(source_ids) - sources.keys():
                raise Conflict("선택한 발췌가 변경되었습니다. 최신 자료에서 다시 선택해 주세요.")
            if agent_workflow and any(source["needs_review"] or source["garbled"] for source in sources.values()):
                raise Conflict("원문 대조가 필요한 발췌가 있습니다. 교재 자료에서 발췌를 확인해 주세요.")
            if provider == "openai":
                self.generation.external.require_enabled(db)
            if authorize_sources:
                db.executemany("UPDATE document_versions SET approved = 1 WHERE id = ?",
                               ((value,) for value in {item["version_id"] for item in sources.values()}))
                if provider == "openai":
                    for key in sources:
                        self.generation.external.update_permission(campaign_id, "source", key, True, db=db)
            if provider == "openai":
                self.generation.external.require_sources(db, source_ids)
            elif not authorize_sources and any(not item["approved"] for item in sources.values()):
                raise Conflict("선택한 발췌를 초안 근거로 사용해도 되는지 확인해 주세요.")
            if facts is None:
                facts = self._fact_ids(db, campaign_id, source_ids)
            for channel in dict.fromkeys(channels):
                draft = self._linked_draft(db, campaign_id, channel)
                if draft:
                    draft_id = draft["id"]
                    self._replace_preview(db, draft_id)
                else:
                    draft_id = self.drafts.create_in(db, campaign_id, channel)
                    db.execute("""INSERT INTO campaign_proposal_drafts VALUES (?, ?, ?)
                                  ON CONFLICT(campaign_id, channel) DO UPDATE SET draft_id = excluded.draft_id""",
                               (campaign_id, channel, draft_id))
                generated.append(self.generation.preview(
                    campaign_id, "draft", provider, draft_id, DIRECTIONS[channel], facts, source_ids, None,
                    workflow=True, launch_package=launch_package, agent_workflow=agent_workflow, db=db,
                ))
        if return_proposals:
            return self.proposals(campaign_id, launch_package, agent_workflow=agent_workflow)
        return generated

    def feedback(self, campaign_id, channel, request_id, feedback, variant_index=None, *, db=None):
        with (nullcontext(db) if db is not None else transaction(self.database)) as db:
            draft = self._linked_draft(db, campaign_id, channel)
            run = self.generation.row(db, campaign_id, request_id)
            if not draft or run["draft_id"] != draft["id"] or run["status"] != "succeeded" or not run["context"].get("workflow"):
                raise Conflict("이 문구에서 완료한 제안을 골라 주세요.")
            self._replace_preview(db, draft["id"])
            source_ids = [item["revision_id"] for item in run["context"]["sources"]]
            package = bool(run["context"].get("launch_package")) and bool(self._campaign(db, campaign_id)["quick"])
            if package:
                source_ids, facts = self._package_sources(db, campaign_id, source_ids)
            else:
                facts = self._fact_ids(db, campaign_id, source_ids)
            return self.generation.preview(campaign_id, "draft", run["provider"], draft["id"], feedback, facts,
                                           source_ids, None, revised_from=request_id, revised_variant=variant_index,
                                           workflow=True, launch_package=package,
                                           agent_workflow=bool(run["context"].get("agent_workflow")), db=db)

    def download_proposal(self, campaign_id, request_id):
        with connection(self.database) as db:
            if not self._campaign(db, campaign_id)["quick"]:
                raise KeyError(campaign_id)
            run = self.generation.row(db, campaign_id, request_id)
            channel = run["context"]["channel"]
            if (run["status"] != "succeeded" or not run["context"].get("workflow")
                    or channel not in {PRESS_REQUEST, "press"}):
                raise Conflict("작성이 완료된 보도자료 요청서 또는 보도자료 초안을 골라 주세요.")
            return self.drafts.proposal_docx(channel, run["result"]["fields"])

    def launch_defaults(self):
        with connection(self.database) as db:
            row = db.execute("SELECT department, contact FROM launch_defaults WHERE id = 1").fetchone()
            return dict(row) if row else {"department": "", "contact": ""}

    def save_launch_defaults(self, department, contact):
        with transaction(self.database) as db:
            db.execute("""INSERT INTO launch_defaults VALUES (1, ?, ?) ON CONFLICT(id) DO UPDATE
                          SET department = excluded.department, contact = excluded.contact""", (department, contact))
        return {"department": department, "contact": contact}

    def download_launch(self, campaign_id, choices, details, handoff=False):
        with connection(self.database) as db:
            _, fact_ids = self._package_sources(db, campaign_id, [])
            files = {}
            channels = set()
            questions = []
            for choice in choices:
                run = self.generation.row(db, campaign_id, choice.id)
                context = run["context"]
                channel = context["channel"]
                if (run["status"] != "succeeded" or not context.get("launch_package") or channel not in WORKFLOW_CHANNELS
                        or {fact["id"] for fact in context["facts"]} != set(fact_ids)):
                    raise Conflict("현재 확정 사실을 사용해 완료한 출간 홍보 제안을 선택해 주세요.")
                filename = CHANNELS[channel].name
                if channel in {PRESS_REQUEST, "press"}:
                    result = selected_result(run["result"], choice.variant_index)["fields"]
                    fields = dict(result)
                    if channel == PRESS_REQUEST:
                        fields.update({key: details[key] or ("확인 필요" if key != "asset_note" else "") for key in REQUEST_DETAILS})
                    filename += ".docx"
                    data = self.drafts.proposal_docx(channel, fields)
                else:
                    if run["result"].get("variants") and choice.variant_index is None:
                        raise Conflict("내려받을 배너 후보를 선택해 주세요.")
                    data = (selected_result(run["result"], choice.variant_index)["fields"]["copy"] + "\n").encode("utf-8-sig")
                    filename += ".txt"
                if filename in files:
                    raise Conflict("채널별로 내려받을 결과를 하나씩 선택해 주세요.")
                files[filename] = data
                channels.add(channel)
                questions.extend(run["result"].get("questions", []))
            if handoff:
                if PRESS_REQUEST not in channels:
                    raise Conflict("전달용 묶음에 넣을 보도자료 요청서를 선택해 주세요.")
                launch = self.launch_context(campaign_id, db)
                files["검토 전달 목록.txt"] = handoff_checklist(files, details, launch["facts"], questions)
        return zip_outputs(files)

    def start(self, campaign_id, requests, launch_package=False, *, agent_workflow=False, db=None):
        return_proposals = db is None
        with (nullcontext(db) if db is not None else transaction(self.database)) as db:
            for request in requests:
                run = self.generation.row(db, campaign_id, request.id)
                draft = self._linked_draft(db, campaign_id, run["context"]["channel"])
                if not draft or run["draft_id"] != draft["id"] or not run["context"].get("workflow"):
                    raise Conflict("캠페인 화면에서 미리 본 제안만 시작할 수 있습니다.")
                if launch_package and not run["context"].get("launch_package"):
                    raise Conflict("출간 홍보 묶음에서 미리 본 제안을 선택해 주세요.")
                if agent_workflow and not run["context"].get("agent_workflow"):
                    raise Conflict("AI 작업 계획에서 미리 본 제안을 선택해 주세요.")
                if run["context"].get("launch_package") and self._campaign(db, campaign_id)["quick"]:
                    sources, facts = self._package_sources(db, campaign_id,
                                                           [item["revision_id"] for item in run["context"]["sources"]])
                    if (set(sources) != {item["revision_id"] for item in run["context"]["sources"]}
                            or set(facts) != {item["id"] for item in run["context"]["facts"]}):
                        raise Conflict("교재의 확정 사실이 바뀌었습니다. 제안 입력을 다시 미리 봐 주세요.")
                self.drafts.require_current(draft, run["base_revision_id"])
                self.generation.transition(campaign_id, request.id, True, request.confirmation, db=db)
        if return_proposals:
            return self.proposals(campaign_id, launch_package, agent_workflow=agent_workflow)

    def _fact_ids(self, db, campaign_id, source_ids):
        return [fact["confirmed"]["id"] for fact in self.generation.facts.table(campaign_id, db)
                if fact["confirmed"] and fact["confirmed"]["source"]["revision_id"] in source_ids]

    @staticmethod
    def _replace_preview(db, draft_id):
        pending = db.execute("""SELECT g.status, s.run_id FROM generation_requests g
                                LEFT JOIN agent_run_steps s ON s.generation_request_id = g.id
                                WHERE g.draft_id = ? AND g.status IN ('preview', 'queued', 'running')""", (draft_id,)).fetchall()
        if any(item["status"] in PENDING - {"preview"} or item["run_id"] is not None for item in pending):
            raise Conflict("이 문구의 제안이 진행 중입니다. 완료 후 다시 요청해 주세요.")
        db.execute("""UPDATE generation_requests SET status = 'cancelled'
                      WHERE draft_id = ? AND status = 'preview' AND json_extract(context, '$.workflow') = 1""", (draft_id,))
