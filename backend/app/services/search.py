import asyncio
import json
import math
import struct
from collections.abc import Awaitable, Callable
from pathlib import Path

import httpx

from app.db.catalog import Catalog
from app.db.database import connection, transaction
from app.db.documents import normalize

FORMAT_VERSION = 1
MODEL_ERRORS = (httpx.HTTPError, ValueError, KeyError, TypeError, OverflowError)
SOURCE_ROWS = """
    SELECT r.id AS revision_id, r.text, r.normalized, r.locator, r.needs_review, r.revision, r.method,
           b.id AS block_id, b.unit_key, v.id AS version_id, v.version, v.filename,
           d.id AS document_id, d.campaign_id, d.title AS document_title, c.title AS campaign_title,
           e.label AS edition, bk.title AS book_title, v.approved, r.external_allowed
    FROM source_revisions r JOIN source_blocks b ON b.current_revision_id = r.id
    JOIN document_versions v ON v.id = b.version_id JOIN documents d ON d.id = v.document_id
    JOIN campaigns c ON c.id = d.campaign_id JOIN editions e ON e.id = c.edition_id
    JOIN books bk ON bk.id = e.book_id WHERE d.deleted_at IS NULL AND c.deleted_at IS NULL
"""
SOURCE_SELECT = SOURCE_ROWS + " AND v.approved = 1"


def unit_vector(values: list[float]) -> tuple[float, ...]:
    magnitude = math.sqrt(math.fsum(value * value for value in values))
    if not math.isfinite(magnitude) or magnitude <= 0 or len(values) > 8192:
        raise ValueError("Invalid embedding vector")
    return tuple(value / magnitude for value in values)


def _fts_query(text: str) -> str:
    def phrase(word: str) -> str:
        return '"' + word.replace('"', '""') + '"'

    words = [word for word in text.split() if len(word) >= 3]
    return " OR ".join(phrase(word) for word in dict.fromkeys([text, *words]))


def evidence_hit(row) -> dict:
    value = {key: row[key] for key in (
        "revision_id", "text", "revision", "block_id", "unit_key", "version_id", "version", "filename", "method",
        "campaign_id", "document_title", "campaign_title", "edition", "book_title",
    )}
    value["locator"] = json.loads(row["locator"])
    value["needs_review"] = bool(row["needs_review"])
    return value


class Search:
    def __init__(self, database: Path, model: str, embed: Callable[[list[str]], Awaitable[list[list[float]]]]) -> None:
        self.database = database
        self.catalog = Catalog(database)
        self.model = model
        self.embed = embed
        self.last_error = False

    def _eligible(self, campaign_id: str, include_editions: bool, version_id: str | None):
        campaign = self.catalog.campaign(campaign_id)
        sql = SOURCE_SELECT
        params = [campaign_id]
        if include_editions and not campaign["quick"]:
            sql += " AND (d.campaign_id = ? OR (c.quick = 0 AND e.book_id = ? AND e.id <> ?))"
            params.extend((campaign["book_id"], campaign["edition_id"]))
        else:
            sql += " AND d.campaign_id = ?"
        if version_id:
            sql += " AND v.id = ?"
            params.append(version_id)
        else:
            sql += " AND v.id = d.active_version_id"
        return sql, params

    def _generation(self, db):
        return db.execute(
            "SELECT id, dimensions FROM embedding_generations WHERE model = ? AND format_version = ?",
            (self.model, FORMAT_VERSION),
        ).fetchone()

    def index_status(self, campaign_id: str) -> dict:
        scope, params = self._eligible(campaign_id, False, None)
        with connection(self.database) as db:
            generation = self._generation(db)
            total = db.execute(f"SELECT count(*) FROM ({scope})", params).fetchone()[0]
            embedded = 0
            if generation:
                embedded = db.execute(
                    f"SELECT count(*) FROM ({scope}) s JOIN evidence_embeddings x ON x.revision_id = s.revision_id WHERE x.generation_id = ?",
                    [*params, generation["id"]],
                ).fetchone()[0]
        return {"model": self.model, "total": total, "embedded": embedded, "unavailable": self.last_error and embedded < total}

    async def index_next(self) -> bool:
        with connection(self.database) as db:
            generation = self._generation(db)
        if generation is None:
            with transaction(self.database) as db:
                db.execute(
                    "INSERT INTO embedding_generations (model, format_version) VALUES (?, ?) ON CONFLICT DO NOTHING",
                    (self.model, FORMAT_VERSION),
                )
                generation = self._generation(db)
        with connection(self.database) as db:
            pending = db.execute(
                f"""SELECT s.* FROM ({SOURCE_SELECT}) s
                    LEFT JOIN evidence_embeddings x ON x.revision_id = s.revision_id AND x.generation_id = ?
                    WHERE x.revision_id IS NULL ORDER BY s.revision_id DESC LIMIT 12""", (generation["id"],),
            ).fetchall()
        if not pending:
            return False
        passages = []
        for row in pending:
            locator = json.loads(row["locator"])
            passages.append("\n".join(part for part in (locator.get("heading"), locator.get("header"), row["text"]) if part))

        raw = await self.embed(passages)
        if len(raw) != len(pending):
            raise ValueError("Embedding count differs from source count")
        vectors = [unit_vector(vector) for vector in raw]
        dimensions = len(vectors[0])
        if any(len(vector) != dimensions for vector in vectors):
            raise ValueError("Inconsistent embedding dimensions")
        with transaction(self.database) as db:
            current = self._generation(db)
            if current["dimensions"] not in (None, dimensions):
                raise ValueError("An embedding generation cannot mix vector dimensions")
            db.execute("UPDATE embedding_generations SET dimensions = ? WHERE id = ?", (dimensions, current["id"]))
            db.executemany(
                "INSERT INTO evidence_embeddings VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
                ((current["id"], row["revision_id"], struct.pack(f"<{dimensions}f", *vector)) for row, vector in zip(pending, vectors)),
            )
        self.last_error = False
        return True

    async def run(self) -> None:
        while True:
            try:
                if not await self.index_next():
                    await asyncio.sleep(1)
            except MODEL_ERRORS:
                self.last_error = True
                await asyncio.sleep(15)

    def _keywords(self, scope: str, params: list, query: str, limit: int):
        with connection(self.database) as db:
            matches = []
            if len(query) >= 3:
                matches = db.execute(
                    f"""SELECT s.* FROM evidence_fts JOIN ({scope}) s ON s.revision_id = evidence_fts.rowid
                        WHERE evidence_fts MATCH ? ORDER BY bm25(evidence_fts), s.revision_id LIMIT ?""",
                    [*params, _fts_query(query), limit],
                ).fetchall()
            if len(matches) < limit:
                fallback = db.execute(
                    f"""SELECT * FROM ({scope})
                        WHERE instr(normalized, ?) > 0 OR instr(lower(book_title), ?) > 0 OR instr(lower(filename), ?) > 0
                        ORDER BY CASE WHEN instr(normalized, ?) > 0 THEN 0 ELSE 1 END, revision_id LIMIT ?""",
                    [*params, query, query, query, query, limit],
                )
                known = {row["revision_id"] for row in matches}
                matches.extend(row for row in fallback if row["revision_id"] not in known)
        return matches[:limit]

    async def find(self, campaign_id: str, text: str, include_editions: bool, version_id: str | None, semantic: bool) -> dict:
        query = normalize(text)
        scope, params = self._eligible(campaign_id, include_editions, version_id)
        keywords = await asyncio.to_thread(self._keywords, scope, params, query, 30)
        semantic_rows = []
        mode = "keywords"
        if semantic:
            with connection(self.database) as db:
                generation = self._generation(db)
                if generation and generation["dimensions"]:
                    semantic_rows = db.execute(
                        f"""SELECT s.*, x.vector FROM ({scope}) s JOIN evidence_embeddings x ON x.revision_id = s.revision_id
                            WHERE x.generation_id = ?""", [*params, generation["id"]],
                    ).fetchall()
            if semantic_rows:
                try:
                    value = await self.embed([f"Instruct: Retrieve Korean educational publishing passages that answer the query\nQuery: {text}"])
                    vector = unit_vector(value[0])
                    if len(vector) != generation["dimensions"]:
                        raise ValueError("Query and index use different dimensions")
                    semantic_rows.sort(key=lambda row: -math.fsum(a * b for a, b in zip(vector, struct.unpack(f"<{len(vector)}f", row["vector"]))))
                    semantic_rows = semantic_rows[:30]
                    mode = "hybrid"
                except MODEL_ERRORS + (IndexError,):
                    semantic_rows = []
                    mode = "keywords_fallback"
            else:
                mode = "keywords_fallback"

        scores: dict[int, float] = {}
        results = {}
        for label, rows in (("keyword", keywords), ("semantic", semantic_rows)):
            for rank, row in enumerate(rows, 1):
                revision_id = row["revision_id"]
                scores[revision_id] = scores.get(revision_id, 0.0) + 1 / (60 + rank)
                if revision_id not in results:
                    results[revision_id] = {**evidence_hit(row), "matched_by": []}
                results[revision_id]["matched_by"].append(label)
        ranked = sorted(results, key=lambda key: -scores[key])[:15]
        return {"mode": mode, "hits": [results[key] for key in ranked]}
