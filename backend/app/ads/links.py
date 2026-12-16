import json


def draft_ad_context(db, draft_id: str) -> dict | None:
    """The analysis a draft was started from, plus whether its source rows changed since then."""
    link = db.execute("SELECT * FROM draft_ad_links WHERE draft_id = ?", (draft_id,)).fetchone()
    if link is None:
        return None
    sources = json.loads(link["sources"])
    row_ids = sorted({row_id for source in sources for row_id in source["row_ids"]})
    current = {row["id"]: row["import_id"] for row in db.execute(
        "SELECT id, import_id FROM ad_rows WHERE id IN (SELECT value FROM json_each(?))", (json.dumps(row_ids),))}
    seen = {row_id: source["import_id"] for source in sources for row_id in source["row_ids"]}
    return {"label": link["creative"], "current": {"start": link["current_start"], "end": link["current_end"]},
            "previous": {"start": link["compare_start"], "end": link["compare_end"]}, "snapshot": json.loads(link["snapshot"]),
            "sources": sources, "created_at": link["created_at"], "source_changed": any(current.get(row_id) != seen[row_id] for row_id in row_ids)}
