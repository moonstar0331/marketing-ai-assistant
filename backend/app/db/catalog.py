from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from .database import connection, transaction

CAMPAIGN_SELECT = """
    SELECT c.*, e.book_id, e.label AS edition, e.release_date, b.title AS book_title
    FROM campaigns c JOIN editions e ON e.id = c.edition_id JOIN books b ON b.id = e.book_id
"""


def now() -> str:
    return datetime.now(UTC).isoformat()


class Catalog:
    def __init__(self, database: Path) -> None:
        self.database = database

    def campaigns(self, *, quick: bool = False) -> list[dict]:
        with connection(self.database) as db:
            return [dict(row) for row in db.execute(
                CAMPAIGN_SELECT + " WHERE c.deleted_at IS NULL AND c.quick = ? ORDER BY last_opened DESC, created_at DESC",
                (quick,),
            )]

    def campaign(self, campaign_id: str) -> dict:
        with connection(self.database) as db:
            row = db.execute(CAMPAIGN_SELECT + " WHERE c.id = ? AND c.deleted_at IS NULL", (campaign_id,)).fetchone()
            if row is None:
                raise KeyError(campaign_id)
            return dict(row)

    def create_quick(self, title: str) -> dict:
        # Each batch has its own edition so it cannot reuse another batch's reviewed drafts.
        return self.create("", str(uuid4()), title, "", None, None, quick=True)

    @staticmethod
    def _edition(db, book_title, edition, release_date):
        db.execute("INSERT INTO books VALUES (?, ?) ON CONFLICT(title) DO NOTHING", (str(uuid4()), book_title))
        book_id = db.execute("SELECT id FROM books WHERE title = ?", (book_title,)).fetchone()[0]
        db.execute(
            "INSERT INTO editions VALUES (?, ?, ?, ?) ON CONFLICT(book_id, label) DO NOTHING",
            (str(uuid4()), book_id, edition, release_date),
        )
        edition_id = db.execute("SELECT id FROM editions WHERE book_id = ? AND label = ?", (book_id, edition)).fetchone()[0]
        if release_date:
            db.execute("UPDATE editions SET release_date = coalesce(release_date, ?) WHERE id = ?", (release_date, edition_id))
        return edition_id

    def create(self, book_title: str, edition: str, title: str, notes: str, release_date: str | None, deadline: str | None,
               *, quick: bool = False) -> dict:
        campaign_id = str(uuid4())
        with transaction(self.database) as db:
            edition_id = self._edition(db, book_title, edition, release_date)
            db.execute(
                "INSERT INTO campaigns (id, edition_id, title, notes, deadline, created_at, quick) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (campaign_id, edition_id, title, notes, deadline, now(), quick),
            )
        return self.campaign(campaign_id)

    def promote_quick(self, work_id, book_title, edition, title, notes, release_date, deadline):
        with transaction(self.database) as db:
            if not db.execute("SELECT 1 FROM campaigns WHERE id = ? AND quick = 1 AND deleted_at IS NULL", (work_id,)).fetchone():
                raise KeyError(work_id)
            edition_id = self._edition(db, book_title, edition, release_date)
            db.execute(
                """UPDATE campaigns SET quick = 0, edition_id = ?, title = ?, notes = ?,
                   external_memo_sha = NULL, deadline = ?, last_opened = ? WHERE id = ?""",
                (edition_id, title, notes, deadline, now(), work_id),
            )
        return self.campaign(work_id)

    def update(self, campaign_id: str, title: str, notes: str, deadline: str | None) -> dict:
        with transaction(self.database) as db:
            changed = db.execute(
                """UPDATE campaigns SET title = ?, external_memo_sha = CASE WHEN notes = ? THEN external_memo_sha END,
                   notes = ?, deadline = ? WHERE id = ? AND deleted_at IS NULL""",
                (title, notes, notes, deadline, campaign_id),
            ).rowcount
            if not changed:
                raise KeyError(campaign_id)
        return self.campaign(campaign_id)

    def open(self, campaign_id: str) -> None:
        with transaction(self.database) as db:
            if not db.execute("UPDATE campaigns SET last_opened = ? WHERE id = ? AND deleted_at IS NULL", (now(), campaign_id)).rowcount:
                raise KeyError(campaign_id)

    def set_ads_enabled(self, campaign_id: str, enabled: bool) -> dict:
        with transaction(self.database) as db:
            changed = db.execute(
                "UPDATE campaigns SET ads_enabled = ? WHERE id = ? AND deleted_at IS NULL AND quick = 0",
                (enabled, campaign_id),
            ).rowcount
            if not changed:
                raise KeyError(campaign_id)
        return self.campaign(campaign_id)
