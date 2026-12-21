import io
import re
import unicodedata
from zipfile import ZIP_DEFLATED, ZipFile

from app.db.documents import Conflict
from app.services.channels import CHANNELS, DEFAULT_BLOCKED, PRESS_COPY_FIELDS, PRESS_REQUEST, numeric_claims, validate_fields
from app.services.facts import FULL_DATE, agent_review_blocker
from app.services.press_requests import garbled_text, unsupported_quote

REQUEST_DETAILS = ("department", "contact", "press_schedule", "attachments", "asset_note")
RELEASE_WORD = re.compile(r"출간|출시|발행|발매")
RELEASE_DATE = re.compile(rf"(?<!\d){FULL_DATE}(?!\d)")
SHORT_DATE = re.compile(r"(?<!\d)(\d{1,2})\s*월\s*(\d{1,2})\s*일")


def handoff_checklist(files, details, facts, questions=(), *, include_request=True):
    pending = [f"{row['label']} — {row['question'] or '사용할 값을 원문에서 확인해 주세요.'}" for row in facts if not row["confirmed"]]
    lines = ["출간 홍보 검토 전달", "", "묶음에 포함된 파일", *(f"- {name}" for name in files)]
    if include_request:
        pending.extend(f"{CHANNELS[PRESS_REQUEST].fields[field]} 입력" for field in REQUEST_DETAILS[:-1] if not details.get(field))
        lines.extend(("", "별도로 전달할 첨부 이미지·파일", details.get("attachments") or "확인 필요",
                      "", "보도 희망일 및 당부사항", details.get("press_schedule") or "확인 필요"))
    lines.extend(("", "확인이 남은 항목"))
    pending = list(dict.fromkeys([*pending, *questions]))
    lines.extend(f"- {item}" for item in pending or ["기록된 확인 항목 없음"])
    return ("\n".join(lines) + "\n").encode("utf-8-sig")


def zip_outputs(files):
    output = io.BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return output.getvalue()


def request_details(fields, details):
    return {**fields, **{key: details[key] or ("확인 필요" if key != "asset_note" else "") for key in REQUEST_DETAILS}}


def launch_archive(entries, details, facts, handoff, render_docx, *, require_request=True):
    files = {}
    questions = []
    for channel, fields, pending in entries:
        filename = CHANNELS[channel].name
        if channel in {PRESS_REQUEST, "press"}:
            if channel == PRESS_REQUEST:
                fields = request_details(fields, details)
            filename += ".docx"
            data = render_docx(channel, fields)
        else:
            filename += ".txt"
            data = (fields["copy"] + "\n").encode("utf-8-sig")
        if filename in files:
            raise Conflict("채널별로 내려받을 결과를 하나씩 선택해 주세요.")
        files[filename] = data
        questions.extend(pending)
    if handoff:
        has_request = f"{CHANNELS[PRESS_REQUEST].name}.docx" in files
        if require_request and not has_request:
            raise Conflict("전달용 묶음에 넣을 보도자료 요청서를 선택해 주세요.")
        files["검토 전달 목록.txt"] = handoff_checklist(files, details, facts, questions, include_request=has_request)
    return zip_outputs(files)


def confirmed_claim_warning(channel, fields, facts):
    values = {fact["field"]: fact for fact in facts}
    keys = (*PRESS_COPY_FIELDS, "closing") if channel == PRESS_REQUEST else ("copy",)
    text = unicodedata.normalize("NFKC", "\n".join(fields.get(key, "") for key in keys))
    items = {claim for claim in numeric_claims(text, channel=channel) if claim[1] == "문항"}
    expected_items = numeric_claims(values.get("items", {}).get("value", ""), items=True)
    if items - expected_items:
        return "문구의 문항 수가 이번 교재의 확정값과 일치하는지 확인해 주세요. 교재 정보에서 문항 수를 확정하거나 문구를 수정해 주세요."

    expected_value = values.get("release", {}).get("value", "")
    expected = tuple(map(int, re.findall(r"\d+", expected_value))) if RELEASE_DATE.fullmatch(expected_value) else ()
    for sentence in re.split(r"\n|[?!。]+|(?<!\d)\.\s+", text):
        if not RELEASE_WORD.search(sentence):
            continue
        full = {tuple(map(int, re.findall(r"\d+", date))) for date in RELEASE_DATE.findall(sentence)}
        short = {tuple(map(int, date)) for date in SHORT_DATE.findall(RELEASE_DATE.sub(" ", sentence))}
        if (full or short) and (not expected or full - {expected} or short - {expected[1:]}):
            return "문구의 출간일이 이번 교재의 확정값과 일치하는지 확인해 주세요. 교재 정보에서 출간일을 확정하거나 문구를 수정해 주세요."
    return ""


def delivery_issue(channel, fields, rules, facts, citations, evidence):
    if not citations or set(citations) - evidence.keys():
        return "활성 자료에서 인용 근거를 찾을 수 없습니다. 원문을 다시 확인해 주세요."
    if any(evidence[ref]["needs_review"] or garbled_text(evidence[ref]["text"], evidence[ref]["method"]) for ref in citations):
        return "인용한 발췌 중 원문 대조가 필요한 부분이 있습니다. 확인한 발췌를 선택해 주세요."
    if warning := confirmed_claim_warning(channel, fields, facts):
        return warning
    if channel == PRESS_REQUEST:
        fields = request_details(fields, dict.fromkeys(REQUEST_DETAILS, ""))
    excerpts = tuple(evidence[revision]["text"] for revision in citations)
    cited_facts = [fact for fact in facts if fact["revision_id"] in citations]
    errors = validate_fields(channel, fields, rules, cited_facts, citations, cited_text=excerpts)["errors"]
    if errors:
        return errors[0]
    if channel == PRESS_REQUEST and unsupported_quote({key: fields.get(key, "") for key in (*PRESS_COPY_FIELDS, "closing")}, excerpts):
        return "요청서에 인용한 발언을 원문에서 다시 확인해 주세요."
    return ""


def agent_context_issue(context, launch, active_revisions):
    cited = {source["revision_id"] for source in context["sources"]}
    if cited - active_revisions:
        return "제안에 사용한 원문이 교체되었거나 근거 승인이 해제되었습니다. 최신 자료로 다시 제안해 주세요."
    confirmed = {row["confirmed"]["id"] for row in launch["facts"] if row["confirmed"]}
    if {fact["id"] for fact in context["facts"]} != confirmed or cited.intersection(launch["excluded_source_ids"]) or agent_review_blocker(launch):
        return "작업 계획의 확정 사실 또는 판본이 바뀌었습니다. 교재 정보와 제안 입력을 다시 확인해 주세요."
    return ""


def agent_proposal_issue(run, result, launch, evidence, rules=None):
    context = run["context"]
    if issue := agent_context_issue(context, launch, evidence.keys()):
        return issue
    if rules is None:
        rules = {"limits": context["limits"], "blocked": context.get("banner_blocked", DEFAULT_BLOCKED)}
    return delivery_issue(context["channel"], result["fields"], rules, context["facts"], result["citations"], evidence)
