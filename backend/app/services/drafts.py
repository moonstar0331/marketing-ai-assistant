import io
import json
from pathlib import Path
from sqlite3 import Connection
from uuid import uuid4

from docx import Document
from docx.oxml.ns import qn
from docx.shared import Mm, Pt

from app.db.catalog import now
from app.db.database import connection, transaction
from app.db.documents import Conflict
from app.ads.links import draft_ad_context
from app.services.channels import CHANNELS, DEFAULT_BLOCKED, PRESS_COPY_FIELDS, PRESS_REQUEST, TEMPLATE_VERSION, validate_fields
from app.services.facts import Facts, active_evidence
from app.services.press_requests import press_starter, recommended_press_sources


def _loads_revision(row) -> dict:
    result = dict(row)
    for key in ("fields", "rules", "citations"):
        result[key] = json.loads(result[key])
    return result


class Drafts:
    def __init__(self, database: Path, facts: Facts):
        self.database = database
        self.facts = facts

    @staticmethod
    def get_row(db: Connection, campaign_id: str, draft_id: str):
        row = db.execute("""SELECT d.* FROM drafts d JOIN campaigns c ON c.id = d.campaign_id
                            WHERE d.id = ? AND c.id = ? AND d.deleted_at IS NULL AND c.deleted_at IS NULL""",
                         (draft_id, campaign_id)).fetchone()
        if row is None:
            raise KeyError(draft_id)
        return row

    @staticmethod
    def revision(db: Connection, draft_id: str, revision_id: int) -> dict:
        row = db.execute("SELECT * FROM draft_revisions WHERE id = ? AND draft_id = ?", (revision_id, draft_id)).fetchone()
        if row is None:
            raise KeyError(revision_id)
        return _loads_revision(row)

    def append(self, db: Connection, draft, fields, rules, citations, reason, reused_from=None, *,
               previous_revision=None, generation_context=None) -> int:
        context = generation_context or {}
        related = context.get("related")
        memo = context.get("external_memo")
        inputs = {
            "previous": previous_revision or draft["current_revision_id"],
            "sources": list(dict.fromkeys([*citations, *(source["revision_id"] for source in context.get("sources", []))])),
            "references": [value for value in (reused_from, related["id"] if related else None) if value is not None],
            "memo": memo["sha"] if memo else None,
        }
        earlier = db.execute("SELECT coalesce(max(version), 0) FROM draft_revisions WHERE draft_id = ?", (draft["id"],)).fetchone()[0]
        revision_id = db.execute(
            """INSERT INTO draft_revisions (draft_id, version, template_version, fields, rules, citations, reused_from, reason, created_at, external_inputs)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id""",
            (draft["id"], earlier + 1, TEMPLATE_VERSION, json.dumps(fields, ensure_ascii=False), json.dumps(rules, ensure_ascii=False),
             json.dumps(list(dict.fromkeys(citations))), reused_from, reason, now(), json.dumps(inputs)),
        ).fetchone()[0]
        db.execute("UPDATE drafts SET current_revision_id = ?, state = 'writing', exported_at = NULL WHERE id = ?", (revision_id, draft["id"]))
        return revision_id

    def create(self, campaign_id: str, channel: str) -> dict:
        with transaction(self.database) as db:
            draft_id = self.create_in(db, campaign_id, channel)
        return self.detail(campaign_id, draft_id)

    def create_in(self, db: Connection, campaign_id: str, channel: str) -> str:
        template = CHANNELS.get(channel)
        if template is None:
            raise KeyError(channel)
        draft_id = str(uuid4())
        if not db.execute("SELECT 1 FROM campaigns WHERE id = ? AND deleted_at IS NULL", (campaign_id,)).fetchone():
            raise KeyError(campaign_id)
        db.execute("INSERT INTO drafts (id, campaign_id, channel, created_at) VALUES (?, ?, ?, ?)", (draft_id, campaign_id, channel, now()))
        self.append(db, self.get_row(db, campaign_id, draft_id), dict.fromkeys(template.fields, ""),
                    {"limits": template.limits, "blocked": DEFAULT_BLOCKED}, [], "새 산출물")
        return draft_id

    def list(self, campaign_id: str) -> list[dict]:
        with connection(self.database) as db:
            rows = db.execute(
                """SELECT d.*, r.fields, r.external_allowed, r.created_at AS updated_at FROM drafts d JOIN draft_revisions r ON d.current_revision_id = r.id
                   WHERE d.campaign_id = ? AND d.deleted_at IS NULL ORDER BY r.id DESC""", (campaign_id,),
            ).fetchall()
        return [{**dict(item), "fields": json.loads(item["fields"])} for item in rows]

    def publications(self, campaign_id: str) -> list[dict]:
        with connection(self.database) as db:
            return [dict(row) for row in db.execute(
                """SELECT p.* FROM publication_records p JOIN drafts d ON d.id = p.draft_id
                   WHERE d.campaign_id = ? AND d.deleted_at IS NULL ORDER BY p.id DESC""", (campaign_id,),
            )]

    @staticmethod
    def require_current(draft, expected: int) -> None:
        if draft["current_revision_id"] != expected:
            raise Conflict("다른 화면에서 먼저 편집했습니다. 작성 중인 내용을 복사한 뒤 최신 버전을 열어 주세요.")

    def _check(self, db: Connection, draft, revision: dict) -> dict:
        eligible = {source["revision_id"]: source["text"] for source in active_evidence(db, draft["campaign_id"])}
        facts = [dict(item["confirmed"], field=item["field"]) for item in self.facts.table(draft["campaign_id"], db)
                 if item["confirmed"] and item["confirmed"]["source"]["revision_id"] in revision["citations"]]
        cited_text = tuple(eligible[key] for key in revision["citations"] if key in eligible) if draft["channel"] == PRESS_REQUEST else ()
        result = validate_fields(draft["channel"], revision["fields"], revision["rules"], facts, revision["citations"], cited_text=cited_text)
        if set(revision["citations"]) - eligible.keys():
            result["errors"].append("보정되거나 검색 범위에서 제외된 근거가 있습니다. 최신 근거를 선택해 주세요.")
        return result

    def detail(self, campaign_id: str, draft_id: str) -> dict:
        with connection(self.database) as db:
            draft = self.get_row(db, campaign_id, draft_id)
            revision = self.revision(db, draft_id, draft["current_revision_id"])
            history = [dict(row) for row in db.execute(
                "SELECT id, version, reason, created_at FROM draft_revisions WHERE draft_id = ? ORDER BY version DESC", (draft_id,),
            )]
            publications = [dict(row) for row in db.execute(
                "SELECT * FROM publication_records WHERE draft_id = ? ORDER BY id DESC", (draft_id,),
            )]
            origin = db.execute(
                """SELECT d.id AS draft_id, d.campaign_id, c.title, r.id AS revision_id, r.version FROM draft_revisions r
                   JOIN drafts d ON d.id = r.draft_id JOIN campaigns c ON c.id = d.campaign_id
                   WHERE r.id = ? AND d.deleted_at IS NULL AND c.deleted_at IS NULL""",
                (revision["reused_from"],),
            ).fetchone()
            return {**dict(draft), "revision": revision, "history": history, "publications": publications,
                    "validation": self._check(db, draft, revision), "reuse_origin": dict(origin) if origin else None,
                    "ad_context": draft_ad_context(db, draft_id)}

    def save(self, campaign_id, draft_id, expected, fields, rules, citations, reason):
        with transaction(self.database) as db:
            draft = self.get_row(db, campaign_id, draft_id)
            self.require_current(draft, expected)
            template = CHANNELS[draft["channel"]]
            if set(fields) != set(template.fields) or set(rules["limits"]) != set(template.limits):
                raise Conflict("채널의 입력 항목을 확인해 주세요.")
            current = self.revision(db, draft_id, expected)
            eligible = {source["revision_id"] for source in active_evidence(db, campaign_id)}
            if set(citations) - eligible - set(current["citations"]):
                raise Conflict("이 캠페인의 활성 승인 자료에서 근거를 선택해 주세요.")
            if (fields, rules, citations) != (current["fields"], current["rules"], current["citations"]):
                self.append(db, draft, fields, rules, citations, reason, current["reused_from"])
        return self.detail(campaign_id, draft_id)

    def restore(self, campaign_id, draft_id, expected, revision_id):
        with transaction(self.database) as db:
            draft = self.get_row(db, campaign_id, draft_id)
            self.require_current(draft, expected)
            selected = self.revision(db, draft_id, revision_id)
            self.append(db, draft, selected["fields"], selected["rules"], selected["citations"],
                        f"{selected['version']}차 편집본 복원", selected["reused_from"], previous_revision=selected["id"])
        return self.detail(campaign_id, draft_id)

    def start_press_request(self, campaign_id, draft_id, expected):
        with transaction(self.database) as db:
            draft = self.get_row(db, campaign_id, draft_id)
            self.require_current(draft, expected)
            if draft["channel"] != PRESS_REQUEST:
                raise Conflict("보도자료 요청서에서 기본안을 만들 수 있습니다.")
            current = self.revision(db, draft_id, expected)
            available = active_evidence(db, campaign_id)
            recommended = recommended_press_sources(available)
            if not recommended:
                raise Conflict("교재 자료에서 도서명과 교재 구성이 담긴 파일을 등록하고 근거로 사용해 주세요.")
            sources = {item["revision_id"]: item for item in available}
            selected = [sources[key] for key in recommended]
            fields = current["fields"]
            populated = {key: value for key, value in press_starter(selected[0]["book_title"], selected).items() if not fields[key].strip() and value}
            if populated:
                citations = list(dict.fromkeys([*current["citations"], *recommended]))
                self.append(db, draft, {**fields, **populated}, current["rules"], citations, "참고자료로 요청서 기본안 채우기", current["reused_from"])
        return self.detail(campaign_id, draft_id)

    def review(self, campaign_id, draft_id, expected, state, note, review_on):
        with transaction(self.database) as db:
            draft = self.get_row(db, campaign_id, draft_id)
            self.require_current(draft, expected)
            if state == "reviewed" and self._check(db, draft, self.revision(db, draft_id, expected))["errors"]:
                raise Conflict("검수 항목을 모두 해결한 뒤 검토 완료로 표시해 주세요.")
            db.execute("UPDATE drafts SET state = ?, review_note = ?, review_on = ? WHERE id = ?", (state, note, review_on, draft_id))
        return self.detail(campaign_id, draft_id)

    def reusable(self, campaign_id: str, db: Connection | None = None) -> list[dict]:
        if db is None:
            with connection(self.database) as reader:
                return self.reusable(campaign_id, reader)
        rows = db.execute(
            """SELECT r.id, r.fields, d.channel, d.campaign_id, c.title, d.id AS draft_id
               FROM drafts d JOIN campaigns c ON c.id = d.campaign_id JOIN draft_revisions r ON r.id = d.current_revision_id
               WHERE d.state IN ('reviewed', 'exported') AND d.deleted_at IS NULL AND c.deleted_at IS NULL
               AND c.edition_id = (SELECT edition_id FROM campaigns WHERE id = ?) ORDER BY r.id DESC""", (campaign_id,),
        )
        return [{**dict(row), "fields": {key: text for key, text in json.loads(row["fields"]).items()
                                        if text and key != "link" and (row["channel"] != PRESS_REQUEST or key in PRESS_COPY_FIELDS)}}
                for row in rows]

    def reuse(self, campaign_id, draft_id, expected, source_id, source_field, target_field):
        with transaction(self.database) as db:
            draft = self.get_row(db, campaign_id, draft_id)
            self.require_current(draft, expected)
            current = self.revision(db, draft_id, expected)
            source = next((value for value in self.reusable(campaign_id, db) if value["id"] == source_id), None)
            if not source or source["draft_id"] == draft_id or source_field not in source["fields"] or target_field not in current["fields"] or target_field == "link":
                raise Conflict("재사용할 승인 문구와 적용 위치를 확인해 주세요.")
            origin = self.get_row(db, source["campaign_id"], source["draft_id"])
            if self._check(db, origin, self.revision(db, source["draft_id"], source_id))["errors"]:
                raise Conflict("원본 산출물의 근거가 변경되었습니다. 원본을 다시 검토해 주세요.")
            current["fields"][target_field] = source["fields"][source_field]
            self.append(db, draft, current["fields"], current["rules"], current["citations"], f"{source['title']} 문구 재사용", source_id)
        return self.detail(campaign_id, draft_id)

    def publication(self, campaign_id, draft_id, expected, outcome, url, occurred_at, note):
        with transaction(self.database) as db:
            draft = self.get_row(db, campaign_id, draft_id)
            self.require_current(draft, expected)
            db.execute(
                "INSERT INTO publication_records (draft_id, revision_id, outcome, publication_url, occurred_at, note) VALUES (?, ?, ?, ?, ?, ?)",
                (draft_id, expected, outcome, url, occurred_at, note),
            )

    def export(self, campaign_id: str, draft_id: str, expected: int, kind: str):
        with transaction(self.database) as db:
            draft = self.get_row(db, campaign_id, draft_id)
            self.require_current(draft, expected)
            revision = self.revision(db, draft_id, expected)
            if draft["state"] not in {"reviewed", "exported"} or self._check(db, draft, revision)["errors"]:
                raise Conflict("현재 편집본을 검토 완료로 표시한 뒤 내보내 주세요.")
            if kind == "docx" and draft["channel"] not in {"press", PRESS_REQUEST}:
                raise Conflict("Word 내보내기는 보도자료 요청서와 보도자료에서 사용할 수 있습니다.")
            sections = [(label, revision["fields"][key]) for key, label in CHANNELS[draft["channel"]].fields.items() if revision["fields"][key]]
            document = _render_export(sections, kind, channel=draft["channel"], fields=revision["fields"])
            db.execute("UPDATE drafts SET state = 'exported', exported_at = ? WHERE id = ?", (now(), draft_id))
        return document


def _request_layout(document, fields: dict[str, str]) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement

    template = CHANNELS[PRESS_REQUEST]
    section = document.sections[0]
    section.left_margin = section.right_margin = section.top_margin = section.bottom_margin = Mm(25.4)
    table = document.add_table(rows=4, cols=4)
    table.style = "Table Grid"
    table.autofit = False
    for column, width in zip(table.columns, (36, 48, 25, 50)):
        column.width = Mm(width)
        for cell in column.cells:
            cell.width = column.width

    title = table.cell(0, 0).merge(table.cell(0, 3)).paragraphs[0]
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = title.add_run("언론 보도자료 요청서")
    run.bold, run.font.size = True, Pt(16)
    for row, labels in ((1, ("department", "contact")), (2, ("press_schedule",)), (3, ("attachments",))):
        if len(labels) == 1:
            table.cell(row, 1).merge(table.cell(row, 3))
        for index, key in enumerate(labels):
            label = table.cell(row, index * 2)
            label.paragraphs[0].add_run(template.fields[key]).bold = True
            shading = OxmlElement("w:shd")
            shading.set(qn("w:fill"), "F2F2F2")
            label._tc.get_or_add_tcPr().append(shading)
            table.cell(row, index * 2 + 1).text = fields[key]
    for key in ("title", "lead", "body", "closing"):
        document.add_heading(f"[{template.fields[key]}]", level=1)
        for line in fields[key].splitlines() or [""]:
            document.add_paragraph(line)
        if key == "title" and fields["asset_note"]:
            document.add_paragraph(fields["asset_note"])


def _render_export(sections: list[tuple[str, str]], kind: str, *, channel: str, fields: dict[str, str]) -> bytes:
    if kind != "docx":
        if kind == "md":
            return "\n\n".join(f"## {label}\n\n{text}" for label, text in sections).encode()
        return "\n\n".join(text for _, text in sections).encode()
    document = Document()
    section = document.sections[0]
    section.page_width, section.page_height = Mm(210), Mm(297)
    section.top_margin = section.bottom_margin = section.left_margin = section.right_margin = Mm(25)
    style = document.styles["Normal"]
    style.font.name = "맑은 고딕"
    style.font.size = Pt(11)
    style.element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), "맑은 고딕")
    if channel == PRESS_REQUEST:
        _request_layout(document, fields)
    else:
        for label, text in sections:
            if label == "제목":
                document.add_heading(text, 0)
            else:
                document.add_heading(label, level=1)
                for paragraph in text.splitlines():
                    document.add_paragraph(paragraph)
    dest = io.BytesIO()
    document.save(dest)
    return dest.getvalue()
