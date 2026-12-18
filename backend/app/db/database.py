import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SCHEMA_VERSION = 13


@contextmanager
def connection(path: Path) -> Iterator[sqlite3.Connection]:
    db = sqlite3.connect(path, timeout=5.0)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys = ON")
        yield db
    finally:
        db.close()


@contextmanager
def transaction(path: Path) -> Iterator[sqlite3.Connection]:
    with connection(path) as db, db:
        db.execute("BEGIN IMMEDIATE")
        yield db


def check_fts(db: sqlite3.Connection) -> None:
    db.execute("CREATE VIRTUAL TABLE temp.check_fts USING fts5(content, tokenize='trigram')")
    db.execute("INSERT INTO temp.check_fts VALUES ('교육과정')")
    matched = db.execute("SELECT count(*) FROM temp.check_fts WHERE content MATCH '교육과'").fetchone()[0]
    if matched != 1:
        raise RuntimeError("SQLite FTS5 trigram query failed")


def migrate(db: sqlite3.Connection, target_version: int = SCHEMA_VERSION) -> None:
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version > target_version:
        raise RuntimeError("The workspace database is newer than this application")
    for target in range(version + 1, target_version + 1):
        sql_path = Path(__file__).with_name("migrations") / f"{target:03}.sql"
        statement = ""
        for line in sql_path.read_text(encoding="utf-8").splitlines(keepends=True):
            statement += line
            if sqlite3.complete_statement(statement):
                db.execute(statement)
                statement = ""
        if statement.strip():
            raise RuntimeError(f"Incomplete migration {sql_path.name}")
        db.execute(f"PRAGMA user_version = {target}")


def initialize(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with connection(path) as db:
        mode = db.execute("PRAGMA journal_mode = WAL").fetchone()[0]
        if mode != "wal":
            raise RuntimeError("SQLite workspace requires WAL support")
        check_fts(db)
        db.rollback()
        with db:
            db.execute("BEGIN IMMEDIATE")
            migrate(db, SCHEMA_VERSION)
