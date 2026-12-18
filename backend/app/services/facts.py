import hashlib
import re
from pathlib import Path
from sqlite3 import Connection

from app.db.catalog import now
from app.db.database import connection, transaction
from app.db.documents import Conflict, normalize
from app.services.search import SOURCE_SELECT, evidence_hit

FIELDS = {
    "book_title": ("교재명", r"교재명|도서명|책 제목"),
    "subject": ("과목", r"과목|교과"),
    "grade": ("학년", r"대상 학년|학년|대상"),
    "exam": ("시험", r"대상 시험|시험|평가"),
    "curriculum": ("교육과정", r"교육과정|교육 과정"),
    "release": ("출시일", r"출시일|출간일|발행일|출간예정일"),
    "contents": ("구성", r"교재 구성|구성|목차"),
    "benefits": ("특장점", r"특장점|특징|강점"),
    "items": ("수록 문항 수", r"수록 문항 수|수록 문항|문항 수|문제 수|문항"),
}
LABELS = {key: re.compile(rf"^(?:{pattern})\s*$") for key, (_, pattern) in FIELDS.items()}
LINES = {key: re.compile(rf"(?:^|[\n。])\s*(?:{pattern})\s*[:：]\s*([^\n。]+)") for key, (_, pattern) in FIELDS.items()}
COUNT = r"(?<![\d.,])([0-9]+(?:,[0-9]{3})*)(?![\d.,])"
ITEMS = re.compile(rf"{COUNT}\s*(?:문항|문제)|(?:문항|문제)(?:\s*수)?(?:은|는|이|가)?\s*{COUNT}\s*개")
UNLABELED = {
    "grade": re.compile(r"(?:초등학교|중학교|고등학교)\s*[1-6]\s*학년"),
    "curriculum": re.compile(r"\b\d{4}\s*(?:년\s*)?개정\s*교육\s*과정"),
    "release": re.compile(r"(?:출시|출간|발행)\s*(?:예정|일)?\s*[:：]?\s*(\d{4}[-.]\d{1,2}[-.]\d{1,2})"),
}


def active_evidence(db: Connection, campaign_id: str) -> list[dict]:
    rows = db.execute(
        SOURCE_SELECT + " AND d.campaign_id = ? AND v.id = d.active_version_id ORDER BY r.id", (campaign_id,),
    )
    return [evidence_hit(row) for row in rows]


def _candidates(evidence: list[dict]) -> dict[str, list[dict]]:
    candidates: dict[str, list[dict]] = {key: [] for key in FIELDS}
    for source in evidence:
        text, header = source["text"], source["locator"].get("header", "")
        for field, label in LABELS.items():
            values = [text.strip()] if label.fullmatch(header.strip()) else LINES[field].findall(text)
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


class Facts:
    def __init__(self, database: Path):
        self.database = database

    def table(self, campaign_id: str, db: Connection | None = None) -> list[dict]:
        if db is None:
            with connection(self.database) as reader:
                return self.table(campaign_id, reader)
        if not db.execute("SELECT 1 FROM campaigns WHERE id = ? AND deleted_at IS NULL", (campaign_id,)).fetchone():
            raise KeyError(campaign_id)
        candidates = _candidates(active_evidence(db, campaign_id))
        reviews = {}
        for row in db.execute("SELECT * FROM fact_reviews WHERE campaign_id = ? ORDER BY id DESC", (campaign_id,)):
            reviews.setdefault(row["field"], dict(row))
        table = []
        for field, (label, _) in FIELDS.items():
            found = candidates[field]
            scope = hashlib.sha256("|".join(item["id"] for item in found).encode()).hexdigest()
            review = reviews.get(field)
            selected = next((item for item in found if review and item["id"] == review["candidate_id"]), None)
            conflict = len({(normalize(item["value"]), item["unit"]) for item in found}) > 1
            changed = review is not None and scope != review["candidate_scope"]
            confirmed = selected is not None and not changed
            question = ""
            if not found:
                question = f"{label}의 근거가 되는 자료는 무엇인가요?"
            elif changed or conflict:
                question = f"{label}에 사용할 값과 원문을 확인해 주세요."
            if not question and any(item["source"]["needs_review"] for item in found):
                question = f"{label}의 추출값을 원문과 대조해 주세요."
            state = "confirmed" if confirmed else "needs_review" if question else "unreviewed"
            table.append({
                "field": field, "label": label, "candidates": found, "scope": scope, "state": state,
                "confirmed": selected if confirmed else None, "review": review, "question": "" if confirmed else question,
            })
        return table

    def confirm(self, campaign_id, field, candidate_id, scope, reviewer, reason):
        with transaction(self.database) as db:
            item = next((row for row in self.table(campaign_id, db) if row["field"] == field), None)
            if item is None:
                raise KeyError(field)
            candidate = next((row for row in item["candidates"] if row["id"] == candidate_id), None)
            if scope != item["scope"] or candidate is None:
                raise Conflict("자료가 바뀌었습니다. 사실표를 다시 열어 확인해 주세요.")
            db.execute(
                """INSERT INTO fact_reviews (campaign_id, field, candidate_id, candidate_scope, source_revision_id,
                   value, unit, reviewer, reason, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (campaign_id, field, candidate_id, scope, candidate["source"]["revision_id"], candidate["value"],
                 candidate["unit"], reviewer, reason, now()),
            )
            return next(row for row in self.table(campaign_id, db) if row["field"] == field)
