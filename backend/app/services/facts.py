import hashlib
import re
from collections import defaultdict
from datetime import date
from pathlib import Path
from sqlite3 import Connection

from app.book_metadata import FIELDS, IDENTITY_FIELDS, LABELS, LAUNCH_FIELDS
from app.db.catalog import now
from app.db.database import connection, transaction
from app.db.documents import Conflict, normalize
from app.services.press_requests import garbled_text
from app.services.search import SOURCE_ROWS, SOURCE_SELECT, evidence_hit

LINES = {key: re.compile(rf"(?:^|[\n。]|\s/\s)\s*(?:{pattern})\s*[:：]\s*([^\n。]+)") for key, (_, pattern) in FIELDS.items()}
AGENT_REVIEW_FIELDS = {"book_title", "edition", "release", "items"}
COUNT = r"(?<![\d.,])([0-9]+(?:,[0-9]{3})*)(?![\d.,])"
ITEMS = re.compile(rf"{COUNT}\s*(?:문항|문제)|(?:문항|문제)(?:\s*수)?(?:은|는|이|가)?\s*{COUNT}\s*개")
FULL_DATE = r"\d{4}\s*(?:[./-]|년)\s*\d{1,2}\s*(?:[./-]|월)\s*\d{1,2}\s*(?:일|\.)?"
UNLABELED = {
    "grade": re.compile(r"(?:초등학교|중학교|고등학교)\s*[1-6]\s*학년"),
    "curriculum": re.compile(r"\b\d{4}\s*(?:년\s*)?개정\s*교육\s*과정"),
    "release": re.compile(rf"(?:출시|출간|발행)\s*(?:예정\s*)?(?:일)?\s*[:：]?\s*({FULL_DATE})"),
}


def active_evidence(db: Connection, campaign_id: str) -> list[dict]:
    rows = db.execute(
        SOURCE_SELECT + " AND d.campaign_id = ? AND v.id = d.active_version_id ORDER BY r.id", (campaign_id,),
    )
    return [evidence_hit(row) for row in rows]


def _candidates(evidence: list[dict]) -> dict[str, list[dict]]:
    candidates: dict[str, list[dict]] = {key: [] for key in FIELDS}
    contents_cells = set()
    for source in evidence:
        locator = source["locator"]
        text, header = source["text"], locator.get("header", "")
        for field, label in LABELS.items():
            values = [text.strip()] if label.fullmatch(header.strip()) else LINES[field].findall(text)
            if locator["kind"] == "xlsx_cell" and not header and " / " in text:
                left, right = text.split(" / ", 1)
                if label.fullmatch(left):
                    values = [right]
            if field == "contents" and header.strip() == "목차" and locator["kind"] == "xlsx_cell":
                # A long contents cell is split for search. Its paragraphs describe the same book.
                cell = (source["version_id"], locator["sheet"], locator["cell"])
                if cell in contents_cells:
                    continue
                contents_cells.add(cell)
                values = [text.strip()[:297].rstrip() + "…" if len(text.strip()) > 300 else text.strip()]
            unit = ""
            if field == "items":
                counts = [first or second for value in values or [text] for first, second in ITEMS.findall(value)]
                counts.extend(match[1] for value in values if (match := re.fullmatch(rf"{COUNT}\s*(?:개)?", value.strip())))
                values, unit = [count.replace(",", "") for count in counts], "문항"
            elif not values and field in UNLABELED:
                values = UNLABELED[field].findall(text)
            elif not values and field == "book_title" and source["locator"]["kind"] in {"docx_heading", "heading"}:
                if source["book_title"] and source["book_title"] in text:
                    values = [source["book_title"]]
            for value in dict.fromkeys(value.strip() for value in values):
                if value and len(value) <= 300:
                    digest = hashlib.sha256(f"{field}:{source['revision_id']}:{value}".encode()).hexdigest()
                    candidates[field].append({"id": digest, "value": value, "unit": unit, "source": source})
    return candidates


def _value_key(field, item):
    value = normalize(item["value"])
    if field == "release" and re.fullmatch(FULL_DATE, value):
        try:
            value = date(*(int(part) for part in re.findall(r"\d+", value))).isoformat()
        except ValueError:
            pass
    return value, item["unit"]


def _scope(candidates):
    return hashlib.sha256("|".join(item["id"] for item in candidates).encode()).hexdigest()


def _record(source):
    locator = source["locator"]
    return source["version_id"], locator.get("sheet"), locator.get("record")


def _identity_conflicts(sources, candidates, chosen):
    identities = defaultdict(set)
    groups = defaultdict(set)
    alternatives = {field: {_value_key(field, item) for item in candidates[field]} for field in chosen}
    for field in IDENTITY_FIELDS:
        for item in candidates[field]:
            key = _record(item["source"])
            value = _value_key(field, item)
            identities[key, field].add(value)
            groups[key[:2], field].add(value)
    incompatible = set()
    for source in sources:
        key = _record(source)
        for field, expected in chosen.items():
            values = identities[key, field] or groups[key[:2], field]
            if (values and values != {expected}) or (not values and len(alternatives[field]) > 1):
                incompatible.add(source["revision_id"])
    return incompatible


def agent_review_blocker(launch):
    if launch["identity_unresolved"]:
        return "자료에 서로 다른 교재명이나 판본이 있습니다. 교재 정보 확인에서 이번 작업에 사용할 원문을 골라 주세요."
    for fact in launch["facts"]:
        if fact["field"] in AGENT_REVIEW_FIELDS and not fact["confirmed"] and (
                fact["field"] == "book_title" or fact["selection_required"] or fact["needs_ocr"]
                or (fact["field"] == "edition" and fact["candidates"])):
            return fact["question"] or f"사용할 {fact['label']}과 해당 원문을 확인해 주세요."
    return ""


class Facts:
    def __init__(self, database: Path):
        self.database = database

    def table(self, campaign_id: str, db: Connection | None = None) -> list[dict]:
        return self.inspect(campaign_id, db)["facts"]

    def launch_context(self, campaign_id: str, db: Connection) -> dict:
        payload = self.inspect(campaign_id, db)
        facts = [row for row in payload["facts"] if row["field"] in LAUNCH_FIELDS]
        confirmed_sources = {row["confirmed"]["source"]["revision_id"] for row in facts if row["confirmed"]}
        differing_sources = {item["source"]["revision_id"] for row in facts if row["field"] in {"items", "release"}
                             for item in row["candidates"] if item.get("differs")} - confirmed_sources
        return {"facts": facts, "excluded_source_ids": sorted(differing_sources.union(payload["excluded_source_ids"])),
                "identity_unresolved": any(row["selection_required"] for row in facts if row["field"] in IDENTITY_FIELDS)}

    def inspect(self, campaign_id: str, db: Connection | None = None) -> dict:
        if db is None:
            with connection(self.database) as reader:
                return self.inspect(campaign_id, reader)
        if not db.execute("SELECT 1 FROM campaigns WHERE id = ? AND deleted_at IS NULL", (campaign_id,)).fetchone():
            raise KeyError(campaign_id)
        rows = db.execute(SOURCE_ROWS + " AND d.campaign_id = ? AND v.id = d.active_version_id ORDER BY r.id", (campaign_id,))
        sources = [dict(evidence_hit(row), approved=bool(row["approved"]),
                        external_allowed=bool(row["external_allowed"]),
                        garbled=garbled_text(row["text"], row["method"])) for row in rows]
        candidates = _candidates(sources)
        reviews = {}
        for row in db.execute("SELECT * FROM fact_reviews WHERE campaign_id = ? ORDER BY id DESC", (campaign_id,)):
            reviews.setdefault(row["field"], dict(row))
        table = []
        chosen = {}
        incompatible = set()
        needs_identity = False
        for field, (label, _) in FIELDS.items():
            found = candidates[field]
            scope = _scope(found)
            review = reviews.get(field)
            selected = next((item for item in found if review and item["id"] == review["candidate_id"]), None)
            values = {_value_key(field, item) for item in found}
            approved = [item for item in found if item["source"]["approved"]]
            # Older reviews covered approved excerpts only. Preserve them when the added candidates agree.
            legacy_scope = _scope(approved) if values == {_value_key(field, item) for item in approved} else None
            changed = review is not None and review["candidate_scope"] not in {scope, legacy_scope}
            conflict = len(values) > 1
            for item in found:
                item["other_edition"] = item["source"]["revision_id"] in incompatible
            relevant_values = {_value_key(field, item) for item in found if not item["other_edition"]}
            dependency_missing = needs_identity and bool(found)
            confirmed = (selected is not None and not changed and selected["source"]["approved"]
                         and not selected["other_edition"] and not dependency_missing)
            if confirmed:
                expected = _value_key(field, selected)
                for item in found:
                    item["differs"] = _value_key(field, item) != expected
            question = ""
            if not found:
                question = f"{label}의 근거가 되는 자료는 무엇인가요?"
            elif dependency_missing:
                question = "이번 작업에 사용할 교재명과 판본을 먼저 확인해 주세요."
            elif changed or conflict or (review and not confirmed):
                question = f"{label}에 사용할 값과 원문을 확인해 주세요."
            needs_ocr = any(item["source"]["needs_review"] or item["source"]["garbled"] for item in found)
            if not question and needs_ocr:
                question = f"{label}의 추출값을 원문과 대조해 주세요."
            state = "confirmed" if confirmed else "needs_review" if question else "unreviewed"
            table.append({
                "field": field, "label": label, "candidates": found, "scope": scope, "state": state,
                "confirmed": selected if confirmed else None, "review": review, "question": "" if confirmed else question,
                "conflict": conflict, "needs_ocr": needs_ocr,
                "selection_required": len(relevant_values) > 1 and not confirmed,
                "requires_identity": dependency_missing,
            })
            if field in IDENTITY_FIELDS:
                if confirmed:
                    chosen[field] = _value_key(field, selected)
                    incompatible = _identity_conflicts(sources, candidates, chosen)
                elif len(relevant_values) > 1:
                    needs_identity = True
        return {"facts": table, "excluded_source_ids": sorted(incompatible)}

    def confirm(self, campaign_id, field, candidate_id, scope, reviewer, reason):
        with transaction(self.database) as db:
            item = next((row for row in self.table(campaign_id, db) if row["field"] == field), None)
            if item is None:
                raise KeyError(field)
            candidate = next((row for row in item["candidates"] if row["id"] == candidate_id), None)
            if scope != item["scope"] or candidate is None:
                raise Conflict("자료가 바뀌었습니다. 사실표를 다시 열어 확인해 주세요.")
            if candidate["other_edition"] or item["requires_identity"]:
                raise Conflict("선택한 후보의 교재명 또는 판본이 다릅니다. 교재명과 판본을 먼저 확인해 주세요.")
            db.execute("UPDATE document_versions SET approved = 1 WHERE id = ?", (candidate["source"]["version_id"],))
            db.execute(
                """INSERT INTO fact_reviews (campaign_id, field, candidate_id, candidate_scope, source_revision_id,
                   value, unit, reviewer, reason, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (campaign_id, field, candidate_id, scope, candidate["source"]["revision_id"], candidate["value"],
                 candidate["unit"], reviewer, reason, now()),
            )
            return next(row for row in self.table(campaign_id, db) if row["field"] == field)
