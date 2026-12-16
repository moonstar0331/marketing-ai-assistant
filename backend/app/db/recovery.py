"""Portable workspace backups and recovery before workers start."""
import hashlib
import json
import logging
import os
import re
import shutil
import sqlite3
import tempfile
import threading
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from .database import SCHEMA_VERSION, connection, initialize, migrate

ARCHIVE_LIMIT = 8 * 1024**3
MANIFEST_LIMIT = 8 * 1024**2
FILE_LIMIT = 25_000
DATABASE = "workspace.sqlite3"
DIGEST = re.compile(r"[a-f0-9]{64}")
MEMBER = re.compile(r"originals/[a-f0-9]{64}")
LOGGER = logging.getLogger(__name__)


class BackupError(ValueError):
    pass


def _version(db):
    return db.execute("PRAGMA user_version").fetchone()[0]


def _originals(db, version):
    names = set()
    if version >= 2:
        names.update(row[0] for row in db.execute("SELECT DISTINCT original_sha FROM document_versions"))
    if version >= 4:
        names.update(row[0] for row in db.execute("SELECT DISTINCT file_sha FROM ad_imports"))
    if any(not DIGEST.fullmatch(name) for name in names):
        raise BackupError("작업 데이터에 올바르지 않은 원본 해시가 있습니다.")
    return {f"originals/{name}" for name in names}


def _snapshot(source: Path, target: Path):
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as reader:
        with connection(target) as writer:
            reader.backup(writer)
            writer.execute("PRAGMA journal_mode = DELETE")


def _restore_sqlite(source: Path, target: Path):
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as reader:
        with connection(target) as writer:
            reader.backup(writer)


def _clear_browser_access(path: Path):
    with connection(path) as db, db:
        db.execute("PRAGMA secure_delete = ON")
        db.execute("DELETE FROM browser_tickets")
        db.execute("DELETE FROM browser_sessions")
        if _version(db) >= 6:
            db.execute("UPDATE external_settings SET enabled = 0")


def _check_database(path: Path, version: int) -> set[str]:
    if not 1 <= version <= SCHEMA_VERSION:
        raise BackupError("이 백업의 스키마 버전을 지원하는 앱이 필요합니다.")
    select = "SELECT type, name, tbl_name, sql FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%' ORDER BY name"
    with closing(sqlite3.connect(":memory:")) as reference:
        migrate(reference, version)
        expected = reference.execute(select).fetchall()
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA trusted_schema = OFF")
        if _version(db) != version or db.execute(select).fetchall() != expected:
            raise BackupError("백업의 데이터베이스 구조가 지원하는 작업실 스키마와 일치하지 않습니다.")
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():
            raise BackupError("백업 데이터베이스의 무결성을 확인할 수 없습니다.")
        return _originals(db, version)


def _copy(source, destination, limit: int) -> tuple[int, str]:
    checksum = hashlib.sha256()
    length = 0
    while block := source.read(1024 * 1024):
        length += len(block)
        if length > limit:
            raise BackupError("백업에 표시된 파일 크기를 초과했습니다.")
        checksum.update(block)
        destination.write(block)
    return length, checksum.hexdigest()


class Recovery:
    def __init__(self, workspace):
        self.workspace = workspace
        self.directory = workspace.directory / ".maintenance"
        self.pending = self.directory / "pending"
        self.previous = self.directory / "previous.sqlite3"
        self.last_restore = self.directory / "restore.json"
        self._queue_lock = threading.Lock()

    @contextmanager
    def exclusive_workspace(self):
        """One server owns a data directory, including its startup recovery."""
        self.directory.mkdir(parents=True, exist_ok=True)
        with (self.directory / "workspace.lock").open("a+b") as owner:
            owner.seek(0)
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(owner.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(owner.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as error:
                raise RuntimeError("This workspace is already open in another app process.") from error
            yield

    def status(self):
        last = json.loads(self.last_restore.read_text(encoding="utf-8")) if self.last_restore.is_file() else None
        originals = self.workspace.directory / "originals"
        original_bytes = sum(path.stat().st_size for path in originals.glob("*") if DIGEST.fullmatch(path.name))
        return {"pending": self.pending.is_dir(), "lastRestore": last, "schema": SCHEMA_VERSION,
                "archiveLimit": ARCHIVE_LIMIT, "previousSnapshot": self.previous.is_file(),
                "databaseBytes": self.workspace.database.stat().st_size, "originalBytes": original_bytes,
                "volume": os.environ.get("APP_DATA_VOLUME")}

    def backup(self) -> Path:
        self.directory.mkdir(parents=True, exist_ok=True)
        root = Path(tempfile.mkdtemp(prefix="backup-", dir=self.directory))
        try:
            db_path = root / DATABASE
            _snapshot(self.workspace.database, db_path)
            with connection(db_path) as db:
                version = _version(db)
                originals = _originals(db, version)
            _clear_browser_access(db_path)
            archive_path = root / "workspace-backup.zip"
            manifest = {"format": 1, "schema": version, "createdAt": datetime.now(UTC).isoformat(), "files": {}}
            size = 0
            with ZipFile(archive_path, "w") as archive:
                for member in [DATABASE, *sorted(originals)]:
                    path = db_path if member == DATABASE else self.workspace.directory / member
                    with path.open("rb") as source, archive.open(member, "w", force_zip64=True) as destination:
                        length, digest = _copy(source, destination, ARCHIVE_LIMIT - size)
                    if member != DATABASE and digest != path.name:
                        raise BackupError("원본 파일의 해시가 작업 데이터와 일치하지 않습니다.")
                    size += length
                    manifest["files"][member] = {"bytes": length, "sha256": digest}
                archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
            if len(manifest["files"]) > FILE_LIMIT or archive_path.stat().st_size > ARCHIVE_LIMIT:
                raise BackupError("작업 데이터가 백업 파일의 크기 또는 파일 개수 제한을 초과합니다.")
            db_path.unlink()
            return archive_path
        except BaseException:
            shutil.rmtree(root, ignore_errors=True)
            raise

    def queue(self, archive_path: Path):
        self.directory.mkdir(parents=True, exist_ok=True)
        with self._queue_lock, tempfile.TemporaryDirectory(prefix="restore-", dir=self.directory) as scratch:
            if self.pending.exists():
                raise BackupError("이미 재시작을 기다리는 복원이 있습니다. 기존 복원 요청을 먼저 취소해 주세요.")
            staged = Path(scratch) / "dataset"
            staged.mkdir()
            try:
                version, count = self._unpack(archive_path, staged)
                _clear_browser_access(staged / DATABASE)
                initialize(staged / DATABASE)
            except (BadZipFile, OSError, sqlite3.Error, RuntimeError, ValueError, TypeError, RecursionError) as error:
                if isinstance(error, BackupError):
                    raise
                LOGGER.warning("Backup could not be staged (%s)", type(error).__name__)
                raise BackupError("백업을 읽거나 업데이트할 수 없습니다. 원본 작업 데이터는 계속 사용할 수 있습니다.") from error
            staged.rename(self.pending)
            return {"schema": version, "originals": count}

    @staticmethod
    def _unpack(archive_path: Path, staged: Path) -> tuple[int, int]:
        if archive_path.stat().st_size > ARCHIVE_LIMIT:
            raise BackupError("백업 파일 크기 제한을 초과했습니다.")
        with ZipFile(archive_path) as archive:
            entries = {entry.filename: entry for entry in archive.infolist()}
            if ("manifest.json" not in entries or len(entries) != len(archive.infolist())
                    or entries["manifest.json"].file_size > MANIFEST_LIMIT or len(entries) > FILE_LIMIT + 1):
                raise BackupError("백업의 파일 목록을 확인할 수 없습니다.")
            manifest = json.loads(archive.read("manifest.json"))
            if not isinstance(manifest, dict) or manifest.get("format") != 1:
                raise BackupError("지원하지 않는 백업 형식입니다.")
            version, files = manifest.get("schema"), manifest.get("files")
            if type(version) is not int or not 1 <= version <= SCHEMA_VERSION:
                raise BackupError("이 백업의 스키마 버전을 지원하는 앱이 필요합니다.")
            if not isinstance(files, dict) or DATABASE not in files or entries.keys() - {"manifest.json"} != files.keys():
                raise BackupError("백업 목록과 실제 파일이 일치하지 않습니다.")
            if sum(entries[name].file_size for name in files) > ARCHIVE_LIMIT:
                raise BackupError("압축을 푼 백업의 크기 제한을 초과했습니다.")
            for name, description in files.items():
                if name != DATABASE and not MEMBER.fullmatch(name):
                    raise BackupError("백업에 허용되지 않는 파일 경로가 있습니다.")
                if not isinstance(description, dict) or description.get("bytes") != entries[name].file_size:
                    raise BackupError("백업의 파일 크기가 일치하지 않습니다.")
                output = staged / name
                output.parent.mkdir(exist_ok=True)
                with archive.open(name) as source, output.open("xb") as destination:
                    length, digest = _copy(source, destination, entries[name].file_size)
                if length != entries[name].file_size or digest != description.get("sha256") or (name != DATABASE and output.name != digest):
                    raise BackupError("백업의 파일 해시가 일치하지 않습니다.")
        originals = _check_database(staged / DATABASE, version)
        if originals != files.keys() - {DATABASE}:
            raise BackupError("데이터베이스가 참조하는 원본 파일이 백업에 모두 들어 있어야 합니다.")
        return version, len(originals)

    def cancel(self):
        with self._queue_lock:
            if self.pending.exists():
                shutil.rmtree(self.pending)

    def start(self):
        for path in self.directory.iterdir():
            if path.is_dir() and not path.is_symlink() and path.name.startswith(("backup-", "upload-", "restore-", "upgrade-")):
                shutil.rmtree(path, ignore_errors=True)
        self._activate_pending()
        database = self.workspace.database
        if database.is_file():
            with connection(database) as db:
                version = _version(db)
            if 0 < version < SCHEMA_VERSION:
                self._upgrade()
        self.workspace.initialize()

    def _upgrade(self):
        with tempfile.TemporaryDirectory(prefix="upgrade-", dir=self.directory) as scratch:
            candidate = Path(scratch) / DATABASE
            _snapshot(self.workspace.database, candidate)
            self._save_previous(candidate)
            initialize(candidate)
            _restore_sqlite(candidate, self.workspace.database)

    def _save_previous(self, source: Path):
        snapshot = self.directory / "previous.tmp"
        shutil.copyfile(source, snapshot)
        snapshot.replace(self.previous)

    def _activate_pending(self):
        if not self.pending.is_dir():
            return
        try:
            candidate = self.pending / DATABASE
            with connection(candidate) as db:
                version = _version(db)
            originals = _check_database(candidate, version)
            if version < SCHEMA_VERSION:
                initialize(candidate)
                originals = _check_database(candidate, SCHEMA_VERSION)
            for member in originals:
                with (self.pending / member).open("rb") as source:
                    self.workspace.store_original(source, max_bytes=ARCHIVE_LIMIT, expected_digest=Path(member).name)
            previous = self.pending / "previous.sqlite3"
            if not previous.exists() and self.workspace.database.exists():
                _snapshot(self.workspace.database, previous)
            if previous.exists():
                self._save_previous(previous)
            _restore_sqlite(candidate, self.workspace.database)
            result = "restored"
        except (OSError, sqlite3.Error, ValueError, RuntimeError) as error:
            LOGGER.warning("Workspace restore could not be activated (%s)", type(error).__name__)
            result = "failed"
        record = self.directory / "restore.tmp"
        record.write_text(json.dumps({"state": result, "at": datetime.now(UTC).isoformat()}), encoding="utf-8")
        record.replace(self.last_restore)
        shutil.rmtree(self.pending)

    def restore_previous(self):
        with self.exclusive_workspace():
            if self.pending.exists():
                raise BackupError("대기 중인 복원 요청을 먼저 취소해 주세요.")
            if not self.previous.is_file():
                raise BackupError("되돌릴 이전 스냅샷이 없습니다.")
            with connection(self.previous) as db:
                version = _version(db)
            originals = _check_database(self.previous, version)
            if any(not (self.workspace.directory / member).is_file() for member in originals):
                raise BackupError("이전 스냅샷의 원본 파일이 없습니다. ZIP 백업으로 복원해 주세요.")
            if self.workspace.database.is_file():
                _snapshot(self.workspace.database, self.directory / "before-rollback.sqlite3")
            with tempfile.TemporaryDirectory(prefix="restore-", dir=self.directory) as scratch:
                candidate = Path(scratch) / DATABASE
                _snapshot(self.previous, candidate)
                _clear_browser_access(candidate)
                _restore_sqlite(candidate, self.workspace.database)
            return version
