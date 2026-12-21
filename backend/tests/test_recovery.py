import io
import json
import sqlite3
import tempfile
import unittest
import uuid
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from fastapi.testclient import TestClient

from app.api.sessions import Sessions
from app.config import Settings
from app.db import database
from app.db.catalog import Catalog
from app.db.recovery import Recovery
from app.db.workspace import Workspace
from app.main import create_app
from app.services.drafts import Drafts
from app.services.facts import Facts

ORIGIN = "http://127.0.0.1:8765"


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def app(self, directory):
        return create_app(Settings(ORIGIN, directory, self.root / "web", "http://127.0.0.1:1", "demo", "embedding"))

    def login(self, client, directory):
        ticket = Sessions(Workspace(directory).database).issue_ticket()
        response = client.post("/api/session", headers={"Origin": ORIGIN}, json={"ticket": ticket})
        self.assertEqual(response.status_code, 200)
        return {"Origin": ORIGIN, "X-CSRF-Token": response.json()["csrfToken"]}

    def test_complete_browser_backup_and_restore_to_another_workspace(self):
        source, target = self.root / "source", self.root / "target"
        with TestClient(self.app(source), base_url=ORIGIN) as browser:
            self.assertEqual(browser.get("/api/workspace/backup").status_code, 401)
            headers = self.login(browser, source)
            campaign = browser.post("/api/demo", headers=headers).json()["id"]
            campaign_path = f"/api/campaigns/{campaign}"
            draft = browser.post(f"{campaign_path}/content", headers=headers, json={"channel": "press"}).json()["id"]
            ads = f"{campaign_path}/ads"
            browser.put(f"{ads}/settings", headers=headers, json={"enabled": True}).raise_for_status()
            file = browser.post(f"{ads}/samples/advertising.csv", headers=headers).json()
            inputs = {"sha": file["sha"], "filename": file["filename"], "options": {"currency": "KRW"}}
            preview = browser.post(f"{ads}/preview", headers=headers, json=inputs).json()
            confirmed = browser.post(f"{ads}/confirm", headers=headers,
                                     json={**inputs, "request_id": str(uuid.uuid4()), "fingerprint": preview["fingerprint"]})
            self.assertEqual(confirmed.status_code, 200)
            browser.put(f"{ads}/settings", headers=headers, json={"enabled": False}).raise_for_status()
            source_files = browser.get(f"{campaign_path}/documents").json()
            original_version = source_files[0]["versions"][0]["id"]
            original_path = f"{campaign_path}/versions/{original_version}/original"
            original = browser.get(original_path).content
            result = browser.get("/api/workspace/backup")
            self.assertEqual(result.status_code, 200, result.text if result.is_error else "")
            archive = result.content
            old_cookie = browser.cookies.get("marketing_ai_session")
        with ZipFile(io.BytesIO(archive)) as backup:
            manifest = json.loads(backup.read("manifest.json"))
            self.assertEqual(manifest["schema"], database.SCHEMA_VERSION)
            self.assertGreaterEqual(len(manifest["files"]), 4)
            snapshot = self.root / "snapshot.sqlite3"
            snapshot.write_bytes(backup.read("workspace.sqlite3"))
        with closing(sqlite3.connect(snapshot)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM browser_sessions").fetchone()[0], 0)

        with TestClient(self.app(target), base_url=ORIGIN) as browser:
            headers = self.login(browser, target)
            upload = "/api/workspace/restore"
            self.assertEqual(browser.put(upload, content=archive, headers={"Origin": ORIGIN, "Content-Type": "application/zip"}).status_code, 403)
            restored = browser.put(upload, content=archive, headers={**headers, "Content-Type": "application/zip"})
            self.assertEqual(restored.status_code, 202, restored.text)
            self.assertEqual(browser.get(campaign_path).status_code, 404)
            self.assertTrue(browser.get("/api/workspace/recovery").json()["pending"])
        with TestClient(self.app(target), base_url=ORIGIN, cookies={"marketing_ai_session": old_cookie}) as browser:
            self.assertEqual(browser.get("/api/session").status_code, 401)
            browser.cookies.clear()
            self.login(browser, target)
            restored_campaign = browser.get(campaign_path).json()
            self.assertEqual((restored_campaign["id"], restored_campaign["ads_enabled"]), (campaign, 0))
            self.assertEqual(browser.get(f"{campaign_path}/content/{draft}").status_code, 200)
            self.assertEqual(browser.get(f"{ads}/overview").json()["rows"], 4)
            restored_original = browser.get(original_path)
            self.assertEqual(restored_original.status_code, 200)
            self.assertEqual(restored_original.content, original)
            self.assertEqual(browser.get("/api/workspace/recovery").json()["lastRestore"]["state"], "restored")

    def test_invalid_or_cancelled_restore_keeps_current_data(self):
        path = self.root / "workspace"
        with TestClient(self.app(path), base_url=ORIGIN) as browser:
            headers = self.login(browser, path)
            archived = browser.get("/api/workspace/backup").content
            demo = browser.post("/api/demo", headers=headers).json()["id"]
            upload = "/api/workspace/restore"
            bad = io.BytesIO(archived)
            with ZipFile(bad, "a") as archive:
                archive.writestr("unexpected.txt", "extra entry")
            changed_digest = io.BytesIO()
            with ZipFile(io.BytesIO(archived)) as source, ZipFile(changed_digest, "w") as writer:
                manifest = json.loads(source.read("manifest.json"))
                manifest["files"]["workspace.sqlite3"]["sha256"] = "0" * 64
                writer.writestr("manifest.json", json.dumps(manifest))
                writer.writestr("workspace.sqlite3", source.read("workspace.sqlite3"))
            headers["Content-Type"] = "application/zip"
            for contents in (b"invalid", bad.getvalue(), changed_digest.getvalue()):
                response = browser.put(upload, headers=headers, content=contents)
                self.assertEqual(response.status_code, 409)
            self.assertFalse(browser.get("/api/workspace/recovery").json()["pending"])
            response = browser.put(upload, headers=headers, content=archived)
            self.assertEqual(response.status_code, 202, response.text)
            self.assertEqual(browser.put(upload, headers=headers, content=archived).status_code, 409)
            self.assertEqual(browser.delete(upload, headers=headers).status_code, 204)
        with TestClient(self.app(path), base_url=ORIGIN) as browser:
            self.login(browser, path)
            self.assertEqual(browser.get(f"/api/campaigns/{demo}").status_code, 200)
            headers = self.login(browser, path)
            response = browser.put(upload, headers={**headers, "Content-Type": "application/zip"}, content=archived)
            self.assertEqual(response.status_code, 202)
        with patch("app.db.recovery._restore_sqlite", side_effect=sqlite3.OperationalError("simulated copy failure")):
            with TestClient(self.app(path), base_url=ORIGIN) as browser:
                self.login(browser, path)
                self.assertEqual(browser.get("/api/workspace/recovery").json()["lastRestore"]["state"], "failed")
                self.assertEqual(browser.get(f"/api/campaigns/{demo}").status_code, 200)

    def test_failed_update_migrates_a_copy_and_leaves_previous_workspace_openable(self):
        workspace = Workspace(self.root / "upgrade")
        with database.connection(self.root / "seed.sqlite3") as db, db:
            database.migrate(db, 3)
            db.execute("INSERT INTO books VALUES ('b', '이전 교재')")
        workspace.directory.mkdir()
        (self.root / "seed.sqlite3").replace(workspace.database)
        recovery = Recovery(workspace)
        with recovery.exclusive_workspace():
            with patch("app.db.recovery.initialize", side_effect=sqlite3.OperationalError("simulated migration failure")):
                with self.assertRaises(sqlite3.OperationalError):
                    recovery.start()
            with database.connection(workspace.database) as db:
                self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 3)
                self.assertEqual(db.execute("SELECT title FROM books").fetchone()[0], "이전 교재")
            self.assertTrue(recovery.previous.is_file())
            recovery.start()
        with database.connection(workspace.database) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], database.SCHEMA_VERSION)
        self.assertEqual(recovery.restore_previous(), 3)

    def test_schema_13_workspace_and_backup_upgrade_to_14_and_can_roll_back(self):
        old = Workspace(self.root / "version-13")
        old.directory.mkdir()
        with database.connection(old.database) as db, db:
            database.migrate(db, 13)
        work = Catalog(old.database).create_quick("보존할 빠른 작업")
        drafts = Drafts(old.database, Facts(old.database))
        draft = drafts.create(work["id"], "banner15")
        revision = draft["revision"]
        saved = drafts.save(work["id"], draft["id"], revision["id"], {"copy": "기존 배너"}, revision["rules"], [], "기존 편집")
        recovery = Recovery(old)
        archive = self.root / "version-13.zip"
        archive.write_bytes(recovery.backup().read_bytes())
        with recovery.exclusive_workspace():
            recovery.start()
        restored = Workspace(self.root / "restored-14")
        restore = Recovery(restored)
        restore.queue(archive)
        with restore.exclusive_workspace():
            restore.start()
        for workspace in (old, restored):
            with database.connection(workspace.database) as db:
                self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 14)
                self.assertEqual(db.execute("SELECT count(*) FROM agent_runs").fetchone()[0], 0)
                self.assertIsNone(db.execute("PRAGMA foreign_key_check").fetchone())
            draft_store = Drafts(workspace.database, Facts(workspace.database))
            self.assertEqual(draft_store.detail(work["id"], draft["id"])["revision"], saved["revision"])
        self.assertEqual(recovery.restore_previous(), 13)
        with database.connection(old.database) as db:
            database.migrate(db, 13)
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 13)
        self.assertEqual(drafts.detail(work["id"], draft["id"])["revision"], saved["revision"])


if __name__ == "__main__":
    unittest.main()
