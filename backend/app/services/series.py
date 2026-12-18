import json
import re

from app.db.catalog import now
from app.db.database import connection, transaction
from app.db.documents import Conflict, normalize
from app.services.channels import CHANNELS, numeric_claims

WORD_SCHEDULE = re.compile(
    r"(?:이번|다음|지난|오는|금주|차주|금월|당월|내달|올해|내년|당일|익일|금일|오늘|내일|어제|"
    r"상반기|하반기|첫\s*(?:주|날)|[월화수목금토일]요일|[일이삼사오육칠팔구십]{1,4}\s*월|"
    r"(?:판매|출간|발행|출시|공개)\s*(?:예정|일정))"
)
WORD_COUNT = re.compile(r"(?<![가-힣])(?:[한두세네]|[일이삼사오육칠팔구십백천만]{2,})\s*(?:문항|문제|권|회|종)")
COPY_FIELDS = {"title", "lead", "body", "closing", "copy", "variant", "plan"}


class Series:
    def __init__(self, drafts):
        self.drafts = drafts
        self.database = drafts.database

    @staticmethod
    def campaign(db, campaign_id):
        row = db.execute("""SELECT c.edition_id, c.quick, s.series_key FROM campaigns c
                            LEFT JOIN campaign_series s ON s.campaign_id = c.id WHERE c.id = ? AND c.deleted_at IS NULL""",
                         (campaign_id,)).fetchone()
        if row is None:
            raise KeyError(campaign_id)
        return row

    @staticmethod
    def require_series(campaign):
        if not campaign["series_key"]:
            raise Conflict("이 작업의 제품군을 먼저 지정해 주세요.")
        return campaign["series_key"]

    def select(self, campaign_id, label):
        with transaction(self.database) as db:
            self.campaign(db, campaign_id)
            if label:
                key = normalize(label)
                db.execute("INSERT INTO product_series VALUES (?, ?) ON CONFLICT DO NOTHING", (key, label))
                db.execute("""INSERT INTO campaign_series VALUES (?, ?) ON CONFLICT(campaign_id)
                              DO UPDATE SET series_key = excluded.series_key""", (campaign_id, key))
            else:
                db.execute("DELETE FROM campaign_series WHERE campaign_id = ?", (campaign_id,))
        return self.references(campaign_id)

    def references(self, campaign_id):
        with connection(self.database) as db:
            campaign = self.campaign(db, campaign_id)
            series = [dict(row) for row in db.execute("SELECT * FROM product_series ORDER BY label")]
            key = campaign["series_key"]
            guidelines = [dict(row, blocked=json.loads(row["blocked"])) for row in db.execute(
                "SELECT * FROM series_guidelines WHERE series_key = ? ORDER BY channel", (key,))]
            snippets = []
            for row in db.execute("""
                SELECT a.revision_id, a.field, a.created_at, r.version, r.fields, d.channel, d.id AS draft_id,
                       c.id AS campaign_id, c.edition_id, c.title, c.quick
                FROM approved_copy a JOIN draft_revisions r ON r.id = a.revision_id
                JOIN drafts d ON d.id = r.draft_id JOIN campaigns c ON c.id = d.campaign_id
                WHERE a.series_key = ? AND c.deleted_at IS NULL AND d.deleted_at IS NULL
                  AND (r.id != d.current_revision_id OR d.state IN ('reviewed', 'exported'))
                ORDER BY a.created_at DESC LIMIT 60
            """, (key,)):
                text = json.loads(row["fields"])[row["field"]]
                same_edition = row["edition_id"] == campaign["edition_id"]
                protected = bool(numeric_claims(text) or WORD_SCHEDULE.search(text) or WORD_COUNT.search(text))
                # Keep mutable details in the historical source. A reference card is intended for wording only.
                snippets.append({name: row[name] for name in (
                    "revision_id", "version", "field", "draft_id", "campaign_id", "title", "channel", "quick", "created_at",
                )} | {"text": "" if protected else text, "requires_fact_review": protected, "same_edition": same_edition,
                      "field_label": CHANNELS[row["channel"]].fields[row["field"]]})
            return {"series_key": key, "series": series, "guidelines": guidelines, "snippets": snippets,
                    "channels": {channel: template.name for channel, template in CHANNELS.items()}}

    def save_guidelines(self, campaign_id, channel, brand, blocked, preference):
        if channel not in CHANNELS and channel != "all":
            raise KeyError(channel)
        with transaction(self.database) as db:
            key = self.require_series(self.campaign(db, campaign_id))
            db.execute("""
                INSERT INTO series_guidelines VALUES (?, ?, ?, ?, ?) ON CONFLICT(series_key, channel)
                DO UPDATE SET brand = excluded.brand, blocked = excluded.blocked, preference = excluded.preference
            """, (key, channel, brand, json.dumps(list(dict.fromkeys(blocked)), ensure_ascii=False), preference))
        return self.references(campaign_id)

    def save_copy(self, campaign_id, draft_id, revision_id, field):
        with transaction(self.database) as db:
            key = self.require_series(self.campaign(db, campaign_id))
            draft = self.drafts.get_row(db, campaign_id, draft_id)
            self.drafts.require_current(draft, revision_id)
            revision = self.drafts.revision(db, draft_id, revision_id)
            if (draft["state"] not in {"reviewed", "exported"} or field not in COPY_FIELDS
                    or not revision["fields"].get(field, "").strip() or self.drafts._check(db, draft, revision)["errors"]):
                raise Conflict("현재 편집본을 검토 완료로 저장하고 비어 있지 않은 문구를 선택해 주세요.")
            db.execute("INSERT INTO approved_copy VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING", (key, revision_id, field, now()))
        return self.references(campaign_id)

    def remove_copy(self, campaign_id, revision_id, field):
        with transaction(self.database) as db:
            key = self.require_series(self.campaign(db, campaign_id))
            db.execute("DELETE FROM approved_copy WHERE series_key = ? AND revision_id = ? AND field = ?", (key, revision_id, field))
        return self.references(campaign_id)
