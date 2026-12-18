import json
import sqlite3
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from app.ads.samples import SAMPLES, sample_bytes
from app.api.sessions import Sessions
from app.config import Settings
from app.db.database import connection
from app.main import create_app
from app.services.ads import Ads

ORIGIN = "http://127.0.0.1:8765"
ROOT = Path(__file__).resolve().parents[2]
WEEK = {"start": "2026-11-02", "end": "2026-11-08"}
BASELINE = {"impressions": 3000, "clicks": 130, "cost": 30000, "conversions": 13, "revenue": 90000}
CORRECTED = {"impressions": 3000, "clicks": 140, "cost": 32000, "conversions": 14, "revenue": 93000}


async def embed(texts):
    return [[1.0, 0.0] for _ in texts]


class AdsTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.data = root / "data"
        settings = Settings(ORIGIN, self.data, root / "static", "http://127.0.0.1:1", "local-test", "embed-test")
        self.client = self.enterContext(TestClient(create_app(settings, embedding_provider=embed), base_url=ORIGIN))
        self.headers = {"Origin": ORIGIN}
        ticket = Sessions(self.data / "workspace.sqlite3").issue_ticket()
        self.headers["X-CSRF-Token"] = self.client.post("/api/session", headers=self.headers, json={"ticket": ticket}).json()["csrfToken"]
        self.campaign = self.call("POST", "/api/campaigns", {"book_title": "한걸음 수학", "edition": "2026년판", "title": "광고 검증"}, 201)["id"]
        self.path = f"/api/campaigns/{self.campaign}/ads"
        self.enable_ads()

    def call(self, method, path, body=None, code=200, **kwargs):
        response = self.client.request(method, path, json=body, headers=self.headers, **kwargs)
        self.assertEqual(response.status_code, code, response.text)
        return response.json() if response.content else None

    def enable_ads(self):
        self.call("PUT", self.path + "/settings", {"enabled": True})

    def upload(self, name, data=None):
        content = data if data is not None else sample_bytes(name)
        response = self.client.post(self.path + "/files", headers=self.headers, files={"file": (name, content)})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def source(self, name, options=None, data=None):
        return {**self.upload(name, data), "options": {"currency": "KRW", "conversion_definition": "구매 완료", **(options or {})}}

    def preview(self, name, options=None, data=None):
        return self.call("POST", self.path + "/preview", self.source(name, options, data))

    def body(self, name, options=None, data=None, update_keys=()):
        """What the browser sends: the previewed source, its fingerprint and a fresh request ID."""
        source = self.source(name, options, data)
        fingerprint = self.call("POST", self.path + "/preview", source)["fingerprint"]
        return {**source, "fingerprint": fingerprint, "request_id": str(uuid.uuid4()), "update_keys": list(update_keys)}

    def confirm(self, name, options=None, update_keys=(), data=None, code=200):
        return self.call("POST", self.path + "/confirm", self.body(name, options, data, update_keys), code)

    def tables(self):
        with connection(self.data / "workspace.sqlite3") as db:
            return {name: db.execute(f"SELECT count(*) FROM {name}").fetchone()[0] for name in ("ad_rows", "ad_imports", "ad_row_versions")}

    def week(self, **extra):
        return self.call("GET", self.path + "/analysis?" + "&".join(f"{k}={v}" for k, v in {**WEEK, "group_by": "creative", **extra}.items()))

    def group(self, label, report=None, key="current"):
        report = report or self.week()
        return next(item for item in report["groups"] if item["label"] == label)[key]

    def test_preview_is_read_only_and_reports_each_row(self):
        before = self.tables()
        preview = self.preview("advertising.csv")
        self.assertEqual(self.tables(), before)
        self.assertFalse(preview["applied"])
        self.assertEqual((preview["file"]["format"], preview["file"]["encoding"], preview["file"]["delimiter"]), ("csv", "utf-8-sig", ","))
        self.assertEqual(preview["counts"], {"add": 4, "update": 0, "duplicate": 0, "conflict": 0, "error": 0})
        self.assertEqual(preview["period"], {"start": "2026-11-02", "end": "2026-11-03"})
        self.assertEqual(preview["missing"]["cost"], 1)
        self.assertEqual(preview["mapping"]["creative"], 1)
        self.assertEqual(preview["rows"][0]["raw"][:2], ["2026-11-02", "BANNER-A"])
        self.assertEqual(preview["rows"][0]["source_row"], 2)
        self.assertEqual(preview["profile"]["conversion_definition"], "구매 완료")

    def test_cp949_semicolon_and_bad_rows(self):
        cp949 = self.preview("advertising-cp949.csv")
        self.assertEqual((cp949["file"]["encoding"], cp949["counts"]["add"]), ("cp949", 4))
        self.assertEqual(cp949["rows"][0]["values"]["creative"], "BANNER-A")
        text = "날짜;소재;노출;클릭;광고비\n2026/11/05;배너 가;100;10;1,000원\n2026-13-45;배너 나;1;2;3\n2026-11-06;배너 다;abc;1;1\n2026-11-06;배너 라;5;9;1\n"
        semicolon = self.preview("semicolon.csv", data=text.encode("cp949"))
        self.assertEqual(semicolon["file"]["delimiter"], ";")
        self.assertEqual(semicolon["counts"]["add"], 1)
        self.assertEqual(semicolon["counts"]["error"], 3)
        errors = [row for row in semicolon["rows"] if row["status"] == "error"]
        self.assertTrue(all(row["messages"] and row["values"] is None for row in errors))
        added = next(row for row in semicolon["rows"] if row["status"] == "add")
        self.assertEqual((added["values"]["start"], added["values"]["cost"]), ("2026-11-05", "1000"))
        self.call("POST", self.path + "/preview", {**self.source("x.csv", {"encoding": "cp949"}, data="가".encode()), "options": {"encoding": "cp949"}}, 409)

    def test_xlsx_sheets_and_period_profile(self):
        daily = self.preview("advertising.xlsx")
        self.assertEqual(daily["file"]["sheets"], ["일자별", "기간 집계"])
        self.assertEqual((daily["file"]["sheet"], daily["profile"]["grain"], daily["counts"]["add"]), ("일자별", "daily", 4))
        period = self.preview("advertising.xlsx", {"sheet": "기간 집계"})
        self.assertEqual((period["profile"]["grain"], period["counts"]["add"]), ("period", 1))
        self.assertEqual(period["period"], {"start": "2026-11-02", "end": "2026-11-03"})
        self.call("POST", self.path + "/preview", {**self.source("advertising.xlsx"), "options": {"sheet": "없는 시트"}}, 409)
        self.call("POST", self.path + "/preview", {**self.source("broken.xlsx", data=b"not a zip"), "options": {"currency": "KRW"}}, 409)

    def test_expected_baseline_duplicate_update_and_missing_values(self):
        first = self.confirm("advertising.csv")
        self.assertEqual(first["counts"], {"add": 4, "update": 0, "duplicate": 0, "conflict": 0, "error": 0})
        report = self.week()
        a = self.group("BANNER-A", report)
        self.assertEqual(a["summary"]["totals"], BASELINE)
        self.assertEqual(a["summary"]["ratios"], {"ctr": "4.33", "cpc": "230.77", "conversion_rate": "10.00", "roas": "300.00"})
        self.assertEqual(a["units"], "일별 2행")
        b = self.group("BANNER-B", report)["summary"]
        self.assertEqual(b["ratios"], {"ctr": None, "cpc": None, "conversion_rate": None, "roas": None})
        self.assertTrue(all("분모가 0" in why for why in b["reasons"].values()))
        c = self.group("BANNER-C", report)["summary"]
        self.assertEqual((c["totals"]["impressions"], c["totals"]["cost"], c["ratios"]["ctr"]), (500, None, "0.00"))
        self.assertEqual((c["ratios"]["cpc"], c["ratios"]["conversion_rate"], c["ratios"]["roas"]), (None, None, None))
        self.assertIn("누락", c["reasons"]["cpc"])

        # The same performance under another file name and encoding is not added twice.
        for name in ("advertising-duplicate.csv", "advertising-cp949.csv"):
            counts = self.confirm(name)["counts"]
            self.assertEqual(counts, {"add": 0, "update": 0, "duplicate": 4, "conflict": 0, "error": 0})
        self.assertEqual(self.group("BANNER-A")["summary"]["totals"], BASELINE)
        self.assertEqual(self.tables()["ad_rows"], 4)

        # The corrected file is previewed first; only the selected row changes.
        preview = self.preview("advertising-updated.csv")
        self.assertEqual(preview["counts"], {"add": 0, "update": 1, "duplicate": 3, "conflict": 0, "error": 0})
        update = next(row for row in preview["rows"] if row["status"] == "update")
        self.assertEqual((update["previous"]["clicks"], update["values"]["clicks"]), ("80", "90"))
        self.assertEqual(self.group("BANNER-A")["summary"]["totals"], BASELINE)
        skipped = self.confirm("advertising-updated.csv")
        self.assertEqual((skipped["counts"]["update"], skipped["counts"]["duplicate"]), (0, 4))
        self.assertEqual(self.group("BANNER-A")["summary"]["totals"], BASELINE)
        self.call("POST", self.path + "/confirm", self.body("advertising-updated.csv", update_keys=["없는 키"]), 409)
        applied = self.confirm("advertising-updated.csv", update_keys=[update["key"]])
        self.assertEqual(applied["counts"]["update"], 1)
        self.assertEqual(self.group("BANNER-A")["summary"]["totals"], CORRECTED)
        # A retry after the correction does not apply it twice.
        again = self.confirm("advertising-updated.csv", update_keys=[])
        self.assertEqual((again["counts"]["update"], again["counts"]["add"]), (0, 0))
        self.assertEqual(self.group("BANNER-A")["summary"]["totals"], CORRECTED)
        self.assertEqual(self.tables()["ad_row_versions"], 5)

    def test_failed_import_rolls_back_and_retry_applies_once(self):
        real = Ads._write_row
        calls = []

        def flaky(*args, **kwargs):
            calls.append(1)
            if len(calls) == 3:
                raise sqlite3.OperationalError("disk full")
            return real(*args, **kwargs)

        with mock.patch.object(Ads, "_write_row", staticmethod(flaky)), self.assertRaises(sqlite3.OperationalError):
            self.client.post(self.path + "/confirm", headers=self.headers, json=self.body("advertising.csv"))
        self.assertEqual(self.tables(), {"ad_rows": 0, "ad_imports": 0, "ad_row_versions": 0})
        self.confirm("advertising.csv")
        self.assertEqual(self.group("BANNER-A")["summary"]["totals"], BASELINE)
        self.assertEqual(self.tables()["ad_rows"], 4)

    def test_failed_update_leaves_previous_values(self):
        self.confirm("advertising.csv")
        key = next(row["key"] for row in self.preview("advertising-updated.csv")["rows"] if row["status"] == "update")
        before = self.tables()

        def failing(*args, **kwargs):
            raise sqlite3.OperationalError("interrupted")

        with mock.patch.object(Ads, "_write_row", staticmethod(failing)), self.assertRaises(sqlite3.OperationalError):
            self.client.post(self.path + "/confirm", headers=self.headers, json=self.body("advertising-updated.csv", update_keys=[key]))
        self.assertEqual(self.tables(), before)
        self.assertEqual(self.group("BANNER-A")["summary"]["totals"], BASELINE)

    def test_media_row_id_and_in_file_conflicts(self):
        text = "행ID,날짜,소재,노출,클릭,광고비\nA1,2026-11-02,배너,100,10,1000\nA2,2026-11-02,배너,200,20,2000\n"
        self.assertIsNone(self.preview("ids.csv", data=text.encode())["mapping"]["row_id"])  # never guessed
        self.assertEqual(self.confirm("ids.csv", {"mapping": {"row_id": 0, "date": 1, "creative": 2, "impressions": 3, "clicks": 4, "cost": 5}},
                                      data=text.encode())["counts"]["add"], 2)
        # Same media row IDs on another date are a conflict, not a second row.
        moved = text.replace("2026-11-02", "2026-11-09")
        mapped = {"mapping": {"row_id": 0, "date": 1, "creative": 2, "impressions": 3, "clicks": 4, "cost": 5}}
        self.assertEqual(self.preview("moved.csv", mapped, data=moved.encode())["counts"]["conflict"], 2)
        # Without an ID the same date/creative twice with different values is a conflict; identical repeats are duplicates.
        plain = "날짜,소재,노출,클릭\n2026-11-04,배너,10,1\n2026-11-04,배너,10,2\n2026-11-05,배너,10,1\n2026-11-05,배너,10,1\n"
        counts = self.preview("plain.csv", data=plain.encode())["counts"]
        self.assertEqual((counts["conflict"], counts["add"], counts["duplicate"]), (2, 1, 1))
        self.assertEqual(self.week(start="2026-11-02", end="2026-11-02", compare_start="2026-10-26", compare_end="2026-11-01")["groups"][0]["current"]["summary"]["totals"]["clicks"], 30)

    def test_overlap_holds_summation_until_basis_is_chosen(self):
        self.confirm("advertising.xlsx")
        self.assertEqual(self.call("GET", self.path + "/overlaps"), [])
        preview = self.preview("advertising.xlsx", {"sheet": "기간 집계"})
        self.assertEqual((preview["counts"]["add"], preview["new_overlaps"]), (1, 1))
        self.confirm("advertising.xlsx", {"sheet": "기간 집계"})
        found = self.call("GET", self.path + "/overlaps")
        self.assertEqual(len(found), 1)
        overlap = found[0]
        self.assertEqual((overlap["creative"], overlap["start"], overlap["end"], overlap["state"]), ("BANNER-A", "2026-11-02", "2026-11-03", "choose"))
        self.assertEqual(overlap["options"], ["daily", "period"])
        self.assertEqual(overlap["totals"]["daily"]["totals"], BASELINE)
        self.assertEqual(overlap["totals"]["period"]["totals"], BASELINE)
        held = self.group("BANNER-A")
        self.assertEqual((held["status"], held["summary"]), ("pending", None))
        self.assertEqual(self.group("BANNER-B")["status"], "ok")
        # Work suggestions mention the pending choice.
        titles = [item["title"] for item in self.call("GET", "/api/workspace")["suggestions"]]
        self.assertIn("광고 집계 기준 선택", titles)
        self.call("POST", self.path + "/overlaps", {"key": "none", "basis": "daily"}, 409)
        for basis in ("daily", "period"):
            self.call("POST", self.path + "/overlaps", {"key": overlap["key"], "basis": basis})
            chosen = self.group("BANNER-A")
            self.assertEqual((chosen["status"], chosen["summary"]["totals"]), ("ok", BASELINE), basis)
            self.assertEqual(chosen["units"], "일별 2행" if basis == "daily" else "기간 집계 1행")
        self.assertNotIn("광고 집계 기준 선택", [item["title"] for item in self.call("GET", "/api/workspace")["suggestions"]])

    def test_partial_period_never_produces_a_weekly_figure(self):
        self.confirm("advertising.xlsx", {"sheet": "기간 집계"})
        inside = self.group("BANNER-A")
        self.assertEqual((inside["status"], inside["summary"]["totals"]), ("ok", BASELINE))
        shifted = self.week(start="2026-11-03", end="2026-11-09")
        partial = self.group("BANNER-A", shifted)
        self.assertEqual((partial["status"], partial["summary"]), ("partial", None))
        self.assertIn("경계", partial["note"])
        compared = self.week(start="2026-11-09", end="2026-11-15", compare_start="2026-11-02", compare_end="2026-11-08")
        self.assertEqual(self.group("BANNER-A", compared, "previous")["status"], "ok")
        self.assertEqual(self.group("BANNER-A", compared)["status"], "empty")
        weekly = self.call("GET", self.path + "/weekly?week_of=2026-11-04")
        self.assertEqual((weekly["overall"]["current"], weekly["overall"]["previous"]),
                         ({"start": "2026-11-02", "end": "2026-11-08"}, {"start": "2026-10-26", "end": "2026-11-01"}))
        self.assertEqual(weekly["overall"]["groups"][0]["previous"]["status"], "empty")

    def test_currency_and_conversion_definitions_are_kept_apart(self):
        self.confirm("advertising.csv")
        self.confirm("advertising-usd.csv", data=sample_bytes("advertising.csv").replace(b"KRW", b"USD"))
        self.confirm("advertising.csv", {"conversion_definition": "회원 가입"})
        report = self.week()
        banner = [item for item in report["groups"] if item["label"] == "BANNER-A"]
        self.assertEqual(len(banner), 3)
        self.assertEqual({(item["currency"], item["conversion_definition"]) for item in banner},
                         {("KRW", "구매 완료"), ("USD", "구매 완료"), ("KRW", "회원 가입")})
        self.assertTrue(all(item["current"]["summary"]["totals"] == BASELINE for item in banner))
        overall = self.week(group_by="all")["groups"]
        self.assertEqual(len(overall), 3)

    def test_book_scope_channel_grouping_and_comparison(self):
        text = "날짜,소재,채널,노출,클릭,광고비,전환,매출\n2026-10-27,B1,검색,1000,20,2000,2,6000\n2026-11-03,B1,검색,1000,40,3000,4,9000\n2026-11-03,B2,배너,1000,10,1000,1,2000\n"
        self.confirm("channels.csv", data=text.encode())
        by_channel = self.week(group_by="channel")
        search = self.group("검색", by_channel)
        self.assertEqual(search["summary"]["ratios"]["ctr"], "4.00")
        previous = self.group("검색", by_channel, "previous")
        self.assertEqual((previous["start"], previous["end"], previous["summary"]["ratios"]["ctr"]), ("2026-10-26", "2026-11-01", "2.00"))
        self.assertEqual(next(item for item in by_channel["groups"] if item["label"] == "검색")["change"]["ctr"], "2.00")
        other = self.call("POST", "/api/campaigns", {"book_title": "한걸음 수학", "edition": "2025년판", "title": "지난 판"}, 201)["id"]
        self.assertEqual(other == self.campaign, False)
        by_book = self.week(group_by="edition", scope="book")
        self.assertEqual([item["label"] for item in by_book["groups"]], ["2026년판"])

    def test_book_scope_counts_copies_once_and_keeps_confirmed_correction(self):
        self.confirm("advertising.csv")
        first_path = self.path
        key = self.preview("advertising-updated.csv")["update_keys"][0]
        self.confirm("advertising-updated.csv", update_keys=[key])

        second = self.call("POST", "/api/campaigns", {"book_title": "한걸음 수학", "edition": "2026년판", "title": "두 번째 캠페인"}, 201)["id"]
        self.path = f"/api/campaigns/{second}/ads"
        self.enable_ads()
        self.assertEqual(self.call("GET", self.path + "/overview?scope=book")["rows"], 4)
        self.confirm("advertising-duplicate.csv")
        self.assertEqual(self.group("BANNER-A")["summary"]["totals"], BASELINE)
        self.assertEqual(self.group("BANNER-A", self.week(scope="book"))["summary"]["totals"], CORRECTED)

        # A separate report with only the same creative label must still contribute.
        second_report = b"date,creative,impressions,clicks,cost,conversions,revenue\n2026-11-03,BANNER-A,100,8,100,2,900\n"
        self.confirm("other.csv", {"account": "별도 계정"}, data=second_report)
        result = self.group("BANNER-A", self.week(scope="book"))["summary"]["totals"]
        self.assertEqual((result["impressions"], result["clicks"]), (3100, 148))
        self.path = first_path
        self.assertEqual(self.group("BANNER-A")["summary"]["totals"], CORRECTED)

    def test_external_ids_are_scoped_to_channel_and_ad_account(self):
        text = "ID,날짜,소재,광고 계정 ID,노출,클릭\nrow-1,2026-11-03,A,1,100,10\nrow-1,2026-11-03,A,2,200,20\n"
        data = text.encode()
        mapping = {**self.preview("accounts.csv", data=data)["mapping"], "row_id": 0}
        naver = {"mapping": mapping, "channel": "네이버"}
        meta = {"mapping": mapping, "channel": "메타"}
        self.assertEqual(self.confirm("accounts.csv", naver, data=data)["counts"]["add"], 2)
        self.assertEqual(self.confirm("accounts.csv", meta, data=data)["counts"]["add"], 2)
        self.assertEqual(self.preview("accounts.csv", naver, data=data)["counts"]["duplicate"], 2)

        second = self.call("POST", "/api/campaigns", {"book_title": "한걸음 수학", "edition": "2026년판", "title": "두 번째 캠페인"}, 201)["id"]
        self.path = f"/api/campaigns/{second}/ads"
        self.enable_ads()
        self.confirm("accounts-cp949.csv", naver, data=text.encode("cp949"))
        self.assertEqual(self.group("A", self.week(scope="book"))["summary"]["totals"]["impressions"], 600)

    def test_book_scope_applies_overlap_choice_to_copied_daily_rows(self):
        self.confirm("advertising.csv")
        second = self.call("POST", "/api/campaigns", {"book_title": "한걸음 수학", "edition": "2026년판", "title": "두 번째 캠페인"}, 201)["id"]
        self.path = f"/api/campaigns/{second}/ads"
        self.enable_ads()
        self.confirm("advertising-duplicate.csv")
        self.confirm("advertising.xlsx", {"sheet": "기간 집계"})
        self.assertEqual(self.group("BANNER-A", self.week(scope="book"))["status"], "pending")
        overlap = self.call("GET", self.path + "/overlaps")[0]
        self.call("POST", self.path + "/overlaps", {"key": overlap["key"], "basis": "period"})
        report = self.group("BANNER-A", self.week(scope="book"))
        self.assertEqual(report["units"], "기간 집계 1행")
        self.assertEqual(report["summary"]["totals"], BASELINE)

    def test_follow_up_writing_keeps_target_sources_and_period(self):
        self.confirm("advertising.csv")
        body = {"label": "BANNER-A", "group_by": "creative", "currency": "KRW", "conversion_definition": "구매 완료",
                "start": WEEK["start"], "end": WEEK["end"]}
        self.call("POST", self.path + "/improve", {**body, "label": "BANNER-B", "currency": "USD"}, 409)
        draft = self.call("POST", self.path + "/improve", body, 201)
        self.assertEqual((draft["channel"], draft["revision"]["fields"]["title"]), ("ad", "BANNER-A"))
        context = draft["ad_context"]
        self.assertEqual((context["current"], context["previous"]), (WEEK, {"start": "2026-10-26", "end": "2026-11-01"}))
        self.assertEqual(context["snapshot"]["current"]["summary"]["totals"], BASELINE)
        self.assertEqual(context["sources"][0]["filename"], "advertising.csv")
        self.assertEqual(context["sources"][0]["rows"], [2, 3])
        self.assertFalse(context["source_changed"])
        reread = self.call("GET", f"/api/campaigns/{self.campaign}/content/{draft['id']}")
        self.assertEqual(reread["ad_context"]["snapshot"], context["snapshot"])
        key = next(row["key"] for row in self.preview("advertising-updated.csv")["rows"] if row["status"] == "update")
        self.confirm("advertising-updated.csv", update_keys=[key])
        self.assertTrue(self.call("GET", f"/api/campaigns/{self.campaign}/content/{draft['id']}")["ad_context"]["source_changed"])
        self.assertEqual(self.call("GET", f"/api/campaigns/{self.campaign}/content/{draft['id']}")["ad_context"]["snapshot"]["current"]["summary"]["totals"], BASELINE)

    def test_demo_campaign_offers_the_synthetic_samples(self):
        self.assertEqual(self.call("GET", self.path + "/samples"), [])
        self.call("POST", self.path + "/samples/advertising.csv", None, 409)
        demo = self.call("POST", "/api/demo", None, 201)["id"]
        demo_path = f"/api/campaigns/{demo}/ads"
        self.assertEqual(self.call("GET", demo_path + "/samples"), [])
        self.call("PUT", demo_path + "/settings", {"enabled": True})
        self.assertEqual([item["name"] for item in self.call("GET", demo_path + "/samples")], list(SAMPLES))
        self.call("POST", demo_path + "/samples/unknown.csv", None, 404)
        loaded = self.call("POST", demo_path + "/samples/advertising-updated.csv", None, 201)
        preview = self.call("POST", demo_path + "/preview", {**loaded, "options": {"currency": "KRW"}})
        self.assertEqual(preview["counts"]["add"], 4)

    def test_ads_opt_in_hides_reminders_and_preserves_records_and_draft_references(self):
        other = self.call("POST", "/api/campaigns", {
            "book_title": "다른 교재", "edition": "초판", "title": "광고 없이 출간",
        }, 201)
        self.assertEqual(other["ads_enabled"], 0)
        off_path = f"/api/campaigns/{other['id']}/ads"
        denied = self.client.post(off_path + "/files", headers=self.headers, files={"file": ("advertising.csv", sample_bytes("advertising.csv"))})
        self.assertEqual(denied.status_code, 409)

        self.confirm("advertising.csv")
        improve = {"label": "BANNER-A", "currency": "KRW", "conversion_definition": "구매 완료", **WEEK}
        draft = self.call("POST", self.path + "/improve", improve, 201)
        draft_path = f"/api/campaigns/{self.campaign}/content/{draft['id']}"
        self.confirm("advertising.xlsx", {"sheet": "기간 집계"})
        overlap = self.call("GET", self.path + "/overlaps")[0]
        history = self.call("GET", self.path + "/imports")
        overview = self.call("GET", self.path + "/overview")
        analysis = self.week()
        preview = self.body("advertising-duplicate.csv")

        def ad_reminders():
            return [item["campaign_id"] for item in self.call("GET", "/api/workspace")["suggestions"] if item["tab"] == "ads"]

        self.assertEqual(ad_reminders(), [self.campaign])
        self.assertEqual(self.call("PUT", self.path + "/settings", {"enabled": False})["ads_enabled"], 0)
        self.assertEqual(ad_reminders(), [])
        self.assertEqual(self.call("GET", self.path + "/imports"), history)
        self.assertEqual(self.call("GET", self.path + "/overview"), overview)
        self.assertEqual(self.week(), analysis)
        self.assertEqual(self.call("GET", draft_path)["ad_context"], draft["ad_context"])
        self.call("POST", self.path + "/confirm", preview, 409)
        self.call("POST", self.path + "/overlaps", {"key": overlap["key"], "basis": "period"}, 409)
        self.call("POST", self.path + "/improve", improve, 409)
        self.enable_ads()
        self.assertEqual(ad_reminders(), [self.campaign])
        self.assertEqual(self.call("GET", self.path + "/imports"), history)

    def test_generated_fixtures_match_the_demo_samples(self):
        generated = ROOT / "fixtures" / "generated"
        if not (generated / "advertising.csv").is_file():
            self.skipTest("run scripts/generate-fixtures.py first")
        for name in SAMPLES:
            if name.endswith(".csv"):
                self.assertEqual((generated / name).read_bytes(), sample_bytes(name), name)
        expected = json.loads((ROOT / "fixtures" / "expected.json").read_text(encoding="utf-8"))["ads"]
        self.assertEqual(expected["baseline"]["clicks"], BASELINE["clicks"])
        self.assertEqual(expected["after_update"]["cost"], CORRECTED["cost"])
        report = self.confirm("advertising.xlsx", data=(generated / "advertising.xlsx").read_bytes())
        self.assertEqual(report["counts"]["add"], 4)

    def test_requests_need_a_session_and_matching_origin(self):
        anonymous = TestClient(self.client.app, base_url=ORIGIN)
        self.assertEqual(anonymous.get(self.path + "/overview").status_code, 401)
        self.assertEqual(self.client.post(self.path + "/preview", json={}, headers={"X-CSRF-Token": self.headers["X-CSRF-Token"]}).status_code, 403)
        wrong = self.client.post(self.path + "/files", headers=self.headers, files={"file": ("a.pdf", b"x")})
        self.assertEqual(wrong.status_code, 422)
        self.call("POST", self.path + "/preview", {"sha": "../../etc/passwd", "filename": "x.csv"}, 422)


    def test_confirm_needs_the_previewed_profile_and_is_idempotent(self):
        body = self.body("advertising.csv")
        changed = {**body, "options": {**body["options"], "conversion_definition": "회원 가입"}}
        self.call("POST", self.path + "/confirm", changed, 409)
        self.assertEqual(self.tables()["ad_rows"], 0)
        first = self.call("POST", self.path + "/confirm", body)
        again = self.call("POST", self.path + "/confirm", body)
        self.assertEqual((first["counts"], again["counts"], again["repeated"]), (again["counts"], first["counts"], True))
        self.call("POST", self.path + "/confirm", changed, 409)
        self.assertEqual(self.tables()["ad_imports"], 1)

    def test_confirmation_rejects_a_preview_of_a_previous_row_version(self):
        self.confirm("advertising.csv")
        key = self.preview("advertising-updated.csv")["update_keys"][0]
        old_preview = self.body("advertising-updated.csv", update_keys=[key])
        newer = sample_bytes("advertising-updated.csv").replace(b",90,22000,", b",100,24000,")
        self.confirm("later.csv", update_keys=[key], data=newer)
        before = self.tables()
        self.call("POST", self.path + "/confirm", old_preview, 409)
        self.assertEqual(self.tables(), before)
        self.assertEqual(self.group("BANNER-A")["summary"]["totals"]["clicks"], 150)

    def test_ad_id_headers_and_duplicate_columns(self):
        text = "Day,Ad ID,Ad name,Impressions,Clicks,노출\n2026-11-02,77,배너,10,1,99\n2026-11-03,77,배너,20,2,99\n"
        preview = self.preview("export.csv", data=text.encode())
        self.assertIsNone(preview["mapping"]["row_id"])
        self.assertEqual(preview["counts"]["add"], 2)
        header = preview["file"]["header"]
        self.assertEqual(len(set(header)), len(header))

    def test_update_keys_are_listed_beyond_the_display_limit(self):
        self.confirm("advertising.csv")
        broken = "\n".join(f"bad-{n},BANNER-Z,1,1,1,1,1,KRW" for n in range(600))
        text = sample_bytes("advertising-updated.csv").decode("utf-8-sig") + broken + "\n"
        preview = self.preview("big.csv", data=text.encode())
        self.assertEqual((preview["counts"]["error"], preview["shown"], len(preview["update_keys"])), (600, 500, 1))
        self.assertFalse(any(row["status"] == "update" for row in preview["rows"]))

    def test_overlapping_period_summaries_are_resolved_by_picking_rows(self):
        text = "시작일,종료일,소재,노출,클릭\n2026-11-02,2026-11-08,배너,700,70\n2026-11-02,2026-11-15,배너,1400,140\n"
        self.confirm("periods.csv", data=text.encode())
        overlap = self.call("GET", self.path + "/overlaps")[0]
        self.assertEqual((overlap["options"], overlap["needs_rows"]), (["period"], ["period"]))
        self.call("POST", self.path + "/overlaps", {"key": overlap["key"], "basis": "period"}, 409)
        both = [row["id"] for row in overlap["rows"]]
        self.call("POST", self.path + "/overlaps", {"key": overlap["key"], "basis": "period", "keep": both}, 409)
        weekly_row = next(row["id"] for row in overlap["rows"] if row["end"] == "2026-11-08")
        chosen = self.call("POST", self.path + "/overlaps", {"key": overlap["key"], "basis": "period", "keep": [weekly_row]})[0]
        self.assertEqual((chosen["state"], chosen["kept"]), ("resolved", [weekly_row]))
        self.assertEqual(self.group("배너")["summary"]["totals"]["clicks"], 70)
        # A row arriving inside the same range after a row-level choice asks again.
        self.confirm("more.csv", data="시작일,종료일,소재,노출,클릭\n2026-11-09,2026-11-15,배너,700,70\n".encode())
        self.assertEqual(self.call("GET", self.path + "/overlaps")[0]["state"], "choose")

    def test_out_of_range_dates_are_rejected_cleanly(self):
        self.call("GET", self.path + "/analysis?start=0001-01-01&end=0001-01-02", code=409)


class AdsMigrationTests(unittest.TestCase):
    def test_existing_workspace_upgrades_without_losing_data(self):
        from app.db import database

        root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(root, ignore_errors=True))
        path = root / "workspace.sqlite3"
        migrations = Path(database.__file__).with_name("migrations")
        with sqlite3.connect(path) as db:
            for version in (1, 2, 3):
                db.executescript((migrations / f"{version:03}.sql").read_text(encoding="utf-8"))
            db.execute("INSERT INTO books VALUES ('b', '기존 교재')")
            db.execute("INSERT INTO editions VALUES ('e', 'b', '2025', NULL)")
            db.execute("INSERT INTO campaigns (id, edition_id, title, created_at) VALUES ('c', 'e', '기존 캠페인', 'now')")
            db.execute("PRAGMA user_version = 3")
        database.initialize(path)
        with connection(path) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], database.SCHEMA_VERSION)
            self.assertEqual(tuple(db.execute("SELECT title, ads_enabled FROM campaigns").fetchone()), ("기존 캠페인", 0))
            self.assertEqual(db.execute("SELECT count(*) FROM ad_rows").fetchone()[0], 0)
        database.initialize(path)  # idempotent

    def test_v4_ad_rows_keep_their_identity_and_versions(self):
        from app.db import database

        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "workspace.sqlite3"
        with mock.patch.object(database, "SCHEMA_VERSION", 4):
            database.initialize(path)
        with database.transaction(path) as db:
            db.execute("INSERT INTO books VALUES ('b', '교재')")
            db.execute("INSERT INTO editions VALUES ('e', 'b', '2026', NULL)")
            db.execute("INSERT INTO campaigns (id, edition_id, title, created_at) VALUES ('c', 'e', '캠페인', 'now')")
            db.execute("""INSERT INTO ad_imports (id, campaign_id, filename, file_sha, format, profile, added, updated,
                         duplicates, conflicts, errors, created_at) VALUES ('i', 'c', 'old.csv', 'sha', 'csv', '{}', 1, 0, 0, 0, 0, 'now')""")
            db.execute("""INSERT INTO ad_rows (id, campaign_id, row_key, external_id, grain, period_start, period_end, creative,
                         channel, currency, conversion_definition, timezone, clicks, import_id, source_row, created_at, updated_at)
                         VALUES (1, 'c', 'id␟row-1', 'row-1', 'daily', '2026-11-03', '2026-11-03', '소재', '네이버', 'KRW',
                         '', 'Asia/Seoul', '10', 'i', 2, 'now', 'now')""")
            db.execute("""INSERT INTO ad_row_versions (row_id, import_id, source_row, action, metrics, raw, created_at)
                         VALUES (1, 'i', 2, 'add', '{"clicks":"10"}', '{}', 'now')""")
        database.initialize(path)
        with connection(path) as db:
            self.assertEqual(db.execute("SELECT ads_enabled FROM campaigns WHERE id = 'c'").fetchone()[0], 1)
            row = db.execute("SELECT * FROM ad_rows").fetchone()
            self.assertEqual((row["id"], row["account"], row["clicks"]), (1, "", "10"))
            self.assertEqual(json.loads(row["row_key"]), ["media", "네이버", "", "row-1"])
            self.assertEqual(db.execute("SELECT import_id FROM ad_row_versions WHERE row_id = 1").fetchone()[0], "i")


if __name__ == "__main__":
    unittest.main()
