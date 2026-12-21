import hashlib
import json
import re
from collections import defaultdict

from app.book_metadata import IDENTITY_FIELDS, LAUNCH_FIELDS
from app.db.database import connection, transaction
from app.db.documents import Conflict
from app.services.channels import CHANNELS, DATES, INSTAGRAM
from app.services.facts import _candidates, _identity_conflicts, _value_key, active_evidence
from app.services.search import SOURCE_ROWS, evidence_hit

HISTORIC_SOURCES = SOURCE_ROWS.replace("b.current_revision_id = r.id", "b.id = r.block_id")
ITEM_COUNT = re.compile(r"(?<![\d,.])([\d,]+)\s*(?:문항|문제)")
SHORT_DATE = re.compile(r"(?<![\d.])(?<!년 )(?<!년)(\d{1,2})\s*월\s*(\d{1,2})\s*일(?!\d)")
COPY_FIELDS = {"title", "lead", "body", "closing", "copy"}


def _revise(text, field, before, after):
    old = _value_key(field, before)[0]
    new = _value_key(field, after)[0]
    if field == "items":
        def replace_count(match):
            digits = match[1]
            if digits.replace(",", "") != old:
                return match[0]
            replacement = f"{int(new):,}" if "," in digits else new
            return replacement + match[0][len(digits):]
        return ITEM_COUNT.sub(replace_count, text)
    if field != "release" or not all(re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) for value in (old, new)):
        return text
    old_date = tuple(map(int, old.split("-")))
    year, month, day = map(int, new.split("-"))

    def replace_date(match):
        value = match[0]
        if full := DATES.fullmatch(value):
            if tuple(map(int, full.groups())) != old_date:
                return value
            if "년" in value:
                return f"{year}년 {month}월 {day}일"
            separator = next(char for char in value if char in "-./")
            return separator.join(str(part).zfill(len(full[index])) for index, part in enumerate((year, month, day), 1))
        if tuple(map(int, SHORT_DATE.fullmatch(value).groups())) == old_date[1:]:
            return f"{year}년 {month}월 {day}일"
        return value

    # Treat a full date as one token so its month/day cannot be changed a second time.
    combined = re.compile(f"{DATES.pattern}|{SHORT_DATE.pattern}")
    return combined.sub(replace_date, text)


class FactChanges:
    def __init__(self, drafts):
        self.drafts = drafts
        self.database = drafts.database

    def report(self, campaign_id):
        with connection(self.database) as db:
            return self._report(db, campaign_id)

    def _report(self, db, campaign_id):
        reviews = defaultdict(list)
        sources = {}
        source_documents = {}
        for row in db.execute("SELECT * FROM fact_reviews WHERE campaign_id = ? ORDER BY id DESC", (campaign_id,)):
            reviews[row["field"]].append(dict(row))
        if reviews:
            rows = db.execute(HISTORIC_SOURCES + """
                AND d.campaign_id = ? AND r.id IN (SELECT source_revision_id FROM fact_reviews WHERE campaign_id = ?)
            """, (campaign_id, campaign_id))
            for row in rows:
                sources[row["revision_id"]] = evidence_hit(row)
                source_documents[row["revision_id"]] = row["document_id"]
        facts = self.drafts.facts.table(campaign_id, db)
        incoming = self._incoming(db, campaign_id, facts, source_documents) if sources else {}
        changes, transitions = [], []
        for fact in facts:
            field = fact["field"]
            history = reviews[field]
            if field not in LAUNCH_FIELDS or not history:
                continue
            confirmed = fact["confirmed"]
            latest = history[0]
            if confirmed:
                target = _value_key(field, confirmed)
                different = [row for row in history if _value_key(field, row) != target]
                if different:
                    old = different[0]
                    changes.append(self._change(fact, old, [confirmed], sources))
                    transitions.extend((field, row, confirmed) for row in different)
            else:
                alternatives = [item for item in fact["candidates"] if not item["other_edition"]
                                and _value_key(field, item) != _value_key(field, latest)]
                if alternatives or not any(item["id"] == latest["candidate_id"] for item in fact["candidates"]):
                    changes.append(self._change(fact, latest, alternatives, sources))
                    # Locate impacted wording while the proposed value still awaits confirmation.
                    transitions.extend((field, old, None) for old in history)
            next_candidates = [item for item in incoming.get((source_documents.get(latest["source_revision_id"]), field), [])
                               if _value_key(field, item) != _value_key(field, latest)]
            if next_candidates:
                changes.append(self._change(fact, latest, next_candidates, sources, awaiting_activation=True))
                transitions.append((field, latest, None))
        impacts = self._impacts(db, campaign_id, transitions)
        return {"changes": changes, "impacts": impacts}

    @staticmethod
    def _incoming(db, campaign_id, facts, source_documents):
        rows = db.execute(SOURCE_ROWS + """ AND d.campaign_id = ?
            AND v.version = (
                SELECT max(other.version) FROM document_versions other JOIN jobs j ON j.id = other.job_id
                WHERE other.document_id = d.id AND j.status IN ('completed', 'partial')
            ) AND v.version > (SELECT active.version FROM document_versions active WHERE active.id = d.active_version_id)
        """, (campaign_id,))
        sources, documents = [], {}
        identities = {fact["field"]: _value_key(fact["field"], fact["confirmed"]) for fact in facts
                      if fact["field"] in IDENTITY_FIELDS and fact["confirmed"]}
        visible = set(source_documents.values())
        for row in rows:
            if row["document_id"] in visible:
                sources.append(evidence_hit(row))
                documents[row["revision_id"]] = row["document_id"]
        candidates = _candidates(sources)
        excluded = _identity_conflicts(sources, candidates, identities)
        grouped = defaultdict(list)
        for field, items in candidates.items():
            for item in items:
                revision_id = item["source"]["revision_id"]
                if revision_id not in excluded or field in IDENTITY_FIELDS:
                    grouped[documents[revision_id], field].append(item)
        return grouped

    @staticmethod
    def _change(fact, old, alternatives, sources, awaiting_activation=False):
        return {"field": fact["field"], "label": fact["label"], "confirmed": bool(fact["confirmed"]) and not awaiting_activation,
                "awaiting_activation": awaiting_activation,
                "previous": {"value": old["value"], "unit": old["unit"], "source": sources.get(old["source_revision_id"])},
                "candidates": alternatives}

    def _impacts(self, db, campaign_id, transitions):
        if not transitions:
            return []
        impacts = []
        drafts = db.execute("SELECT * FROM drafts WHERE campaign_id = ? AND channel != ? AND deleted_at IS NULL ORDER BY created_at",
                            (campaign_id, INSTAGRAM))
        for draft in drafts:
            revision = self.drafts.revision(db, draft["id"], draft["current_revision_id"])
            inputs = json.loads(revision["external_inputs"] or "{}")
            asset = {"draft_id": draft["id"], "revision_id": revision["id"], "channel": draft["channel"],
                     "run_id": None, "variant_index": None}
            refs = set(revision["citations"]) | set(inputs.get("sources", []))
            if impact := self._impact(asset, revision["fields"], refs, transitions):
                impacts.append(impact)
            run = db.execute("""SELECT g.* FROM generation_requests g JOIN campaign_proposal_drafts w ON w.draft_id = g.draft_id
                WHERE w.campaign_id = ? AND g.draft_id = ? AND g.status = 'succeeded'
                  AND json_extract(g.context, '$.workflow') = 1 ORDER BY g.rowid DESC LIMIT 1""",
                             (campaign_id, draft["id"])).fetchone()
            if not run or run["applied_revision_id"] or run["base_revision_id"] != revision["id"]:
                continue
            result, context = json.loads(run["result"]), json.loads(run["context"])
            fact_sources = {item["revision_id"] for item in context["facts"]}
            variants = result.get("variants")
            for index, variant in enumerate(variants or [None]):
                fields = {"copy": variant["copy"]} if variant else result["fields"]
                citations = variant["citations"] if variant else result["citations"]
                asset = {**asset, "run_id": run["id"], "variant_index": index if variants else None}
                if impact := self._impact(asset, fields, set(citations) | fact_sources, transitions):
                    impacts.append(impact)
        return impacts

    @staticmethod
    def _impact(asset, fields, references, transitions):
        related = [(field, old, after) for field, old, after in transitions if old["source_revision_id"] in references]
        if not related:
            return None
        blocks = []
        for key, text in fields.items():
            if key not in COPY_FIELDS:
                continue
            for line, before in enumerate(text.split("\n")):
                if not before.strip():
                    continue
                updated, applied = before, []
                for field, old, after in related:
                    replacement = _revise(updated, field, old, after) if after else updated
                    if updated != replacement:
                        applied.append({"field": field, "old": old["source_revision_id"], "new": after["source"]["revision_id"]})
                        updated = replacement
                if applied:
                    blocks.append({"field": key, "label": CHANNELS[asset["channel"]].fields[key], "line": line,
                                   "before": before, "after": updated, "citations": applied})
        digest = hashlib.sha256(json.dumps([asset, blocks], ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        return {**asset, "label": CHANNELS[asset["channel"]].name, "key": digest, "blocks": blocks,
                "affected_fields": list(dict.fromkeys(field for field, _, _ in related))}

    def apply(self, campaign_id, key, block_indices):
        with transaction(self.database) as db:
            report = self._report(db, campaign_id)
            impact = next((item for item in report["impacts"] if item["key"] == key), None)
            if not impact or not block_indices or not set(block_indices) <= set(range(len(impact["blocks"]))):
                raise Conflict("자료나 편집본이 바뀌었습니다. 변경 검토 화면에서 최신 제안을 다시 확인해 주세요.")
            draft = self.drafts.get_row(db, campaign_id, impact["draft_id"])
            revision = self.drafts.revision(db, draft["id"], impact["revision_id"])
            fields, citations = revision["fields"], revision["citations"]
            if run_id := impact["run_id"]:
                run = db.execute("SELECT result FROM generation_requests WHERE id = ?", (run_id,)).fetchone()
                result = json.loads(run["result"])
                if impact["variant_index"] is not None:
                    variant = result["variants"][impact["variant_index"]]
                    result = {"fields": {"copy": variant["copy"]}, "citations": variant["citations"]}
                fields.update(result["fields"])
                citations = list(dict.fromkeys([*citations, *result["citations"]]))
            selected, remaining = [], []
            for index, block in enumerate(impact["blocks"]):
                if index in block_indices:
                    lines = fields[block["field"]].split("\n")
                    lines[block["line"]] = block["after"]
                    fields[block["field"]] = "\n".join(lines)
                    selected.extend(block["citations"])
                else:
                    remaining.extend(block["citations"])
            active = {source["revision_id"] for source in active_evidence(db, campaign_id)}
            replaced = {row["old"] for row in selected} - {row["old"] for row in remaining} - active
            citations = list(dict.fromkeys([*(ref for ref in citations if ref not in replaced), *(row["new"] for row in selected)]))
            revision_id = self.drafts.append(db, draft, fields, revision["rules"], citations, "변경된 교재 사실 수정", revision["reused_from"])
            if run_id:
                if impact["variant_index"] is None:
                    db.execute("UPDATE generation_requests SET applied_revision_id = ? WHERE id = ?", (revision_id, run_id))
                else:
                    db.execute("""UPDATE generation_requests SET applied_revision_id = ?,
                               result = json_set(result, '$.applied_variant_index', ?) WHERE id = ?""",
                               (revision_id, impact["variant_index"], run_id))
        return {"draft_id": draft["id"], "revision_id": revision_id}
