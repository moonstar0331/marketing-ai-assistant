import asyncio
import io
import json
import tempfile
import time
import unittest
from pathlib import Path
from zipfile import ZipFile

import httpx
from fastapi.testclient import TestClient
from PIL import Image

from app.api.sessions import Sessions
from app.config import Settings
from app.main import create_app
from app.services.instagram import Crop, _fil_vocabulary_regions, _reading, _regions, _suggestion

ORIGIN = "http://127.0.0.1:8765"


def block(text, box):
    return {"text": text, "method": "ocr", "needs_review": True, "locator": {"kind": "page", "page": 1, "box": box}}


def comparison_lines():
    yield block("중 등 필 수", [.13, .19, .25, .20])
    yield block("중 등 심 화", [.44, .19, .56, .20])
    yield block("고 등 필 수", [.74, .19, .86, .20])
    yield block("7507H (25 개 ×30 일)", [.10, .21, .29, .22])
    yield block("750 개 (25 개 ×30 일)", [.40, .21, .59, .22])
    yield block("1,200 개 (30 개 ×40 일)", [.69, .21, .90, .22])
    yield block("본 문 예시", [.20, .30, .50, .32])
    yield block("워 크 북", [.20, .68, .50, .72])
    yield block("국 어 어 휘·사 고 도 구 어 익히기", [.18, .25, .80, .27])


class InstagramTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.sent = []
        self.local = []
        self.pause_scan = False
        self.key = root / "openai_api_key"
        self.key.write_text("sk-instagram-test-first-key", encoding="utf-8")

        async def extract(_path, _format, _unit):
            while self.pause_scan:
                await asyncio.sleep(.03)
            return {"blocks": list(comparison_lines())}

        async def embed(texts):
            return [[1.0, 0.0] for _ in texts]

        def result(schema):
            properties = schema["properties"]
            self.assertNotIn("layout", properties["fields"]["required"])
            fields = {key: "단계별 국어 어휘를 살펴보세요" for key in properties["fields"]["required"]}
            fields["hashtags"] = "#국어어휘 국어어휘 #중등국어 #필국어"
            return {"fields": fields, "citations": properties["citations"]["items"]["enum"][:1], "questions": []}

        async def generate(messages, schema):
            self.local.append(messages)
            return result(schema), {}

        def external(request):
            payload = json.loads(request.content)
            self.sent.append(payload)
            output = result(payload["text"]["format"]["schema"])
            return httpx.Response(200, json={"status": "completed", "usage": {"input_tokens": 10, "output_tokens": 5},
                "output": [{"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": json.dumps(output)}]}]})

        settings = Settings(ORIGIN, root / "data", root / "static", "http://127.0.0.1:1", "qwen-test", "embed-test",
                            "gpt-test", self.key)
        self.client = self.enterContext(TestClient(create_app(
            settings, embedding_provider=embed, extractor=extract, generator=generate,
            openai_transport=httpx.MockTransport(external)), base_url=ORIGIN))
        self.headers = {"Origin": ORIGIN}
        ticket = Sessions(settings.data_dir / "workspace.sqlite3").issue_ticket()
        self.headers["X-CSRF-Token"] = self.client.post("/api/session", json={"ticket": ticket}, headers=self.headers).json()["csrfToken"]

    def send(self, method, path, body=None, status=200, **kwargs):
        response = self.client.request(method, path, json=body, headers=self.headers, **kwargs)
        self.assertEqual(response.status_code, status, response.text if response.status_code != status else "")
        return response

    @staticmethod
    def image(filename, width, color):
        payload = io.BytesIO()
        Image.new("RGB", (width, 3000), color).save(payload, "JPEG")
        return "files", (filename, payload.getvalue(), "image/jpeg")

    def create_work(self, files=None):
        if files is None:
            files = [self.image("필국어-중등필수(w700).jpg", 700, "blue"),
                     self.image("필국어-중등필수_940.jpg", 940, "navy"),
                     self.image("필국어-중등심화_940.jpg", 940, "purple"),
                     self.image("필국어-고등필수_940.jpg", 940, "red")]
        work = self.send("POST", "/api/quick", files=files).json()["work"]
        base = f"/api/campaigns/{work['id']}"
        for _ in range(120):
            docs = self.send("GET", base + "/documents").json()
            if len(docs) == len(files) and all(group["versions"][0]["status"] == "completed" for group in docs):
                return base, docs
            time.sleep(.05)
        self.fail("테스트 이미지 처리가 완료되지 않았습니다.")

    def wait_run(self, path):
        for _ in range(120):
            run = self.send("GET", path).json()
            if run["status"] not in {"queued", "running"}:
                self.assertEqual(run["status"], "succeeded", run.get("error"))
                return run
            time.sleep(.05)
        self.fail("AI 테스트 요청이 완료되지 않았습니다.")

    def test_spatial_counts_belong_to_the_right_book_and_unlabeled_counts_are_unconfirmed(self):
        rows = [{**value, "revision_id": index} for index, value in enumerate(comparison_lines(), 1)]
        for name, expected, evidence in (("중등필수", 750, [4, 1]), ("중등심화", 750, [5, 2]), ("고등필수", 1200, [6, 3])):
            reading = _reading({"id": "v", "filename": f"필국어-{name}_940.jpg"}, rows)
            self.assertEqual((reading.count, reading.evidence_ids, reading.reviewed), (expected, evidence, False))
        reading = _reading({"id": "v", "filename": "필국어-고등필수_940.jpg"}, rows[3:4])
        self.assertIsNone(reading.count)

    def test_series_layout_orders_the_covers_and_selects_both_supplement_regions(self):
        items, evidence = [], []
        for index, level in enumerate(("고등필수", "중등심화", "중등필수")):
            rows = [{**value, "revision_id": index * 100 + number}
                    for number, value in enumerate([*comparison_lines(), block("이 투 스 북", [.3, .09, .4, .10])], 1)]
            asset = {"id": str(index), "filename": f"필국어-{level}_940.jpg", "evidence": rows}
            regions = _regions(rows)
            book = _reading(asset, rows)
            _fil_vocabulary_regions(asset, book, regions, 940, 11300, rows)
            book.crop = Crop.model_validate(regions["cover"]["crop"])
            items.append({**asset, "book": book, "regions": regions})
            evidence.extend(rows)
        layout, _ = _suggestion(items, evidence)
        self.assertEqual((layout.series_title, layout.publisher), ("필 국어 어휘", "이투스북"))
        self.assertEqual([book.version_id for book in layout.books], ["2", "1", "0"])
        self.assertTrue(all(book.cutout and not book.reviewed for book in layout.books))
        self.assertEqual(layout.cards[0].version_id, "2")
        supplement = layout.cards[-1]
        self.assertEqual(supplement.role, "supplement")
        self.assertIsNotNone(supplement.secondary_crop)
        self.assertLess(supplement.crop.bottom, supplement.secondary_crop.top)

    def test_scan_proposes_images_caption_and_tags_and_downloads_without_review(self):
        self.pause_scan = True
        files = [self.image("교재 상세.jpg", 940, "blue")]
        work = self.send("POST", "/api/quick", files=files).json()["work"]
        path = f"/api/campaigns/{work['id']}/instagram"
        pending = self.send("GET", path).json()
        self.assertTrue(pending["scanning"])
        self.assertIsNone(pending["initial"])
        self.pause_scan = False
        for _ in range(120):
            ready = self.send("GET", path).json()
            if ready["initial"]:
                break
            time.sleep(.05)
        else:
            self.fail("스캔 후 게시물 제안을 불러오지 못했습니다.")
        layout = ready["initial"]
        self.assertIsNone(ready["saved"])
        self.assertEqual([card["role"] for card in layout["cards"]], ["cover", "example", "supplement"])
        self.assertIn("사고도구어", layout["caption"])
        self.assertIn("#국어어휘", layout["hashtags"])
        self.assertTrue(layout["scan_source_ids"])
        self.assertFalse(layout["books"][0]["reviewed"])
        auto_image = self.send("GET", path + f"/suggestions/{ready['suggestion_id']}/0.jpg").content
        saved = self.send("PUT", path, {"layout": layout, "revision_id": None}).json()
        revision = saved["revision_id"]
        current_image = self.send("GET", path + f"/cards/{revision}/0.jpg?download=true")
        self.assertEqual(current_image.content, auto_image)
        self.assertIn("attachment", current_image.headers["Content-Disposition"])
        archive_file = self.send("POST", path + "/export", {"revision_id": revision})
        with ZipFile(io.BytesIO(archive_file.content)) as archive:
            self.assertEqual(archive.read("01-cover.jpg"), auto_image)
            self.assertEqual(archive.read("게시글 본문.txt").decode(), layout["caption"])
            self.assertEqual(archive.read("해시태그.txt").decode(), layout["hashtags"])
            self.assertEqual(len(archive.namelist()), len(layout["cards"]) + 2)
        self.assertFalse(self.local)
        self.assertFalse(self.sent)

    def test_background_follows_the_cover_and_a_manual_choice_is_saved(self):
        base, _ = self.create_work([self.image("교재 상세.jpg", 940, "red")])
        path = base + "/instagram"
        inventory = self.send("GET", path).json()
        layout = inventory["initial"]
        self.assertEqual((layout["background"], layout["suggested_background"]), ("auto", "red"))
        auto_image = self.send("GET", path + f"/suggestions/{inventory['suggestion_id']}/0.jpg").content
        initial = self.send("PUT", path, {"layout": layout, "revision_id": None}).json()
        layout["background"] = "sand"
        saved = self.send("PUT", path, {"layout": layout, "revision_id": initial["revision_id"]}).json()
        revision = saved["revision_id"]
        self.assertEqual(saved["layout"]["background"], "sand")
        manual_image = self.send("GET", path + f"/cards/{revision}/0.jpg").content
        self.assertNotEqual(manual_image, auto_image)
        with Image.open(io.BytesIO(auto_image)) as auto, Image.open(io.BytesIO(manual_image)) as manual:
            self.assertLess(auto.getpixel((540, 30))[1], 100)
            self.assertGreater(manual.getpixel((540, 30))[1], 180)
        output = self.send("POST", path + "/export", {"revision_id": revision})
        with ZipFile(io.BytesIO(output.content)) as archive:
            self.assertEqual(archive.read("01-cover.jpg"), manual_image)

    def test_edits_to_an_individual_card_design_are_saved_and_exported(self):
        base, _ = self.create_work([self.image("교재 상세.jpg", 940, "red")])
        path = base + "/instagram"
        fonts = self.send("GET", path + "/design-options").json()["fonts"]
        self.assertTrue(fonts)
        self.assertTrue(all(set(item) == {"id", "label"} and item["id"].startswith("font-") for item in fonts))
        layout = self.send("GET", path).json()["initial"]
        original = self.send("PUT", path, {"layout": layout, "revision_id": None}).json()
        original_id = original["revision_id"]
        original_cover = self.send("GET", path + f"/cards/{original_id}/0.jpg").content
        original_example = self.send("GET", path + f"/cards/{original_id}/1.jpg").content
        layout["cards"][0]["design"] = {
            "font_family": fonts[0]["id"], "description_family": "serif", "title_weight": "regular", "title_scale": 125,
            "description_scale": 80, "alignment": "right", "image_layout": "inset", "background": "green",
            "title_color": "#fff2c8", "description_color": "#dff9ec", "image_frame": "paper",
        }
        edited = self.send("PUT", path, {"layout": layout, "revision_id": original_id}).json()
        revision = edited["revision_id"]
        self.assertEqual(self.send("GET", path).json()["saved"]["layout"]["cards"][0]["design"], layout["cards"][0]["design"])
        edited_cover = self.send("GET", path + f"/cards/{revision}/0.jpg").content
        self.assertNotEqual(edited_cover, original_cover)
        with Image.open(io.BytesIO(edited_cover)) as image:
            red, green, blue = image.getpixel((540, 30))
            self.assertGreater(green, max(red, blue))
        self.assertEqual(self.send("GET", path + f"/cards/{revision}/1.jpg").content, original_example)

        layout["background_style"] = "solid"
        solid = self.send("PUT", path, {"layout": layout, "revision_id": revision}).json()["revision_id"]
        preview = self.send("GET", path + f"/cards/{solid}/0.jpg").content
        with Image.open(io.BytesIO(preview)) as image:
            self.assertTrue(all(abs(top - bottom) <= 3 for top, bottom in
                                zip(image.getpixel((5, 10)), image.getpixel((5, 1320)))))
        output = self.send("POST", path + "/export", {"revision_id": solid})
        with ZipFile(io.BytesIO(output.content)) as archive:
            self.assertEqual(archive.read("01-cover.jpg"), preview)

    def test_quick_layout_zip_is_identical_to_preview_and_stale_sources_block_export(self):
        base, docs = self.create_work()
        path = base + "/instagram"
        inventory = self.send("GET", path).json()
        layout = inventory["initial"]
        self.assertEqual(len(layout["books"]), 3)
        self.assertEqual(len(layout["cards"]), 4)
        self.assertTrue(all(next(item for item in inventory["sources"] if item["id"] == book["version_id"])["width"] == 940
                            for book in layout["books"]))
        layout["cards"].reverse()
        layout["cards"][0]["title"] = "워크북과 미니북을 함께"
        layout["caption"] = "교재 단계별로 어휘를 익혀 보세요."
        layout["hashtags"] = "#국어어휘 국어어휘 #중등국어 #필국어"
        for book in layout["books"]:
            self.assertTrue(book["evidence_ids"])
            book["reviewed"] = True
        saved = self.send("PUT", path, {"layout": layout, "revision_id": None}).json()
        revision = saved["revision_id"]
        self.send("PUT", path, {"layout": layout, "revision_id": None}, status=409)
        output = self.send("POST", path + "/export", {"revision_id": revision})
        with ZipFile(io.BytesIO(output.content)) as archive:
            for index, card in enumerate(layout["cards"]):
                image_data = archive.read(f"{index + 1:02d}-{card['role']}.jpg")
                self.assertEqual(image_data, self.send("GET", path + f"/cards/{revision}/{index}.jpg").content)
                with Image.open(io.BytesIO(image_data)) as picture:
                    self.assertEqual((picture.format, picture.size), ("JPEG", (1080, 1350)))
            self.assertEqual(archive.read("게시글 본문.txt").decode(), layout["caption"])
            self.assertEqual(archive.read("해시태그.txt").decode(), "#국어어휘 #중등국어 #필국어")
            self.assertEqual(len(archive.namelist()), len(layout["cards"]) + 2)
        doc = next(group for group in docs if group["versions"][0]["id"] == layout["cards"][0]["version_id"])
        files = [self.image("교체_940.jpg", 940, "green")]
        new = self.send("POST", base + "/documents?document_id=" + doc["id"], files=files).json()[0]["version"]
        for _ in range(110):
            status = self.send("GET", base + "/documents").json()
            if any(version["id"] == new["id"] and version["status"] == "completed" for group in status for version in group["versions"]):
                break
            time.sleep(.05)
        self.send("PATCH", base + f"/versions/{new['id']}", {"activate": True})
        self.assertTrue(self.send("GET", path).json()["outdated"])
        self.send("GET", path + f"/suggestions/{inventory['suggestion_id']}/0.jpg", status=409)
        self.send("POST", path + "/export", {"revision_id": revision}, status=409)

    def test_ten_cards_support_editing_generation_and_export(self):
        base, docs = self.create_work()
        path = base + "/instagram"
        response = self.send("GET", path).json()
        self.assertEqual(response["card_limit"], 10)
        layout = response["initial"]
        initial_id = self.send("PUT", path, {"layout": layout, "revision_id": None}).json()["revision_id"]
        cover = layout["cards"][0]
        layout["cards"].extend({**cover, "title": f"교재 소개 {index}"} for index in range(5, 11))
        layout["cards"].reverse()
        ten_id = self.send("PUT", path, {"layout": layout, "revision_id": initial_id}).json()["revision_id"]
        too_many = {**layout, "cards": [*layout["cards"], cover]}
        self.send("PUT", path, {"layout": too_many, "revision_id": ten_id}, status=422)
        self.assertEqual(len(self.send("GET", path).json()["saved"]["layout"]["cards"]), 10)
        self.send("GET", path + f"/cards/{ten_id}/10.jpg", status=404)

        version = next(version for group in docs for version in group["versions"] if version["id"] == cover["version_id"])
        self.send("PATCH", base + f"/versions/{version['id']}", {"approved": True})
        source_id = self.send("GET", base + "/generation/options").json()["sources"][0]["revision_id"]
        local_run = self.send("POST", path + "/generation", {
            "revision_id": ten_id, "provider": "local", "source_ids": [source_id],
        }, status=201).json()
        self.assertEqual(len(local_run["context"]["fields"]), 22)
        self.assertEqual(local_run["context"]["limits"]["text10"], 130)
        run_path = base + f"/generation/{local_run['id']}"
        self.send("POST", run_path + "/start")
        generated = self.wait_run(run_path)["result"]["fields"]
        self.assertIn("title10", generated)
        self.send("POST", run_path + "/apply", {"expected_revision_id": ten_id})
        updated = self.send("GET", path).json()["saved"]
        self.assertEqual(updated["layout"]["cards"][-1]["title"], generated["title10"])

        self.send("PUT", "/api/gpt/settings", {"enabled": True, "approved": True})
        self.send("PUT", base + f"/gpt/source/{source_id}", {"allowed": True})
        external_run = self.send("POST", path + "/generation", {
            "revision_id": updated["revision_id"], "provider": "openai", "source_ids": [source_id],
        }, status=201).json()
        run_path = base + f"/generation/{external_run['id']}"
        self.send("POST", run_path + "/start", {"external_confirmation": external_run["external_payload_digest"]})
        external = self.wait_run(run_path)
        self.assertIn("text10", external["result"]["fields"])
        self.assertEqual(self.sent[0]["max_output_tokens"], 3600)

        archive_file = self.send("POST", path + "/export", {"revision_id": updated["revision_id"]})
        with ZipFile(io.BytesIO(archive_file.content)) as archive:
            filenames = [f"{index:02d}-{card['role']}.jpg" for index, card in enumerate(layout["cards"], 1)]
            self.assertEqual(archive.namelist(), [*filenames, "게시글 본문.txt", "해시태그.txt"])
            last = self.send("GET", path + f"/cards/{updated['revision_id']}/9.jpg?download=true")
            self.assertEqual(archive.read(filenames[-1]), last.content)

    def test_models_keep_external_permission_and_request_consent(self):
        base, documents = self.create_work([self.image("필국어-고등필수_940.jpg", 940, "red")])
        path = base + "/instagram"
        version = documents[0]["versions"][0]["id"]
        self.send("PATCH", base + f"/versions/{version}", {"approved": True})
        inventory = self.send("GET", path).json()
        current = self.send("PUT", path, {"layout": inventory["initial"], "revision_id": None}).json()
        evidence = inventory["sources"][0]["evidence"][-1]
        data = {"provider": "openai", "revision_id": current["revision_id"], "source_ids": [evidence["revision_id"]]}
        self.send("PUT", "/api/gpt/settings", {"enabled": True, "approved": True})
        self.send("POST", path + "/generation", data, status=409)
        self.send("PUT", base + f"/gpt/source/{evidence['revision_id']}", {"allowed": True})
        preview = self.send("POST", path + "/generation", data, status=201).json()
        self.assertEqual(preview["model"], "gpt-test")
        self.assertFalse(self.sent)
        prompt = json.dumps(preview["external_messages"], ensure_ascii=False)
        self.assertIn(evidence["text"], prompt)
        self.assertNotIn(version, prompt)
        self.assertNotIn("image", prompt)
        start = base + f"/generation/{preview['id']}/start"
        self.send("POST", start, {}, status=409)
        self.key.write_text("sk-instagram-test-replacement-key", encoding="utf-8")
        self.send("POST", start, {"external_confirmation": preview["external_payload_digest"]}, status=409)
        self.assertFalse(self.sent)
        preview = self.send("POST", path + "/generation", data, status=201).json()
        run_path = base + f"/generation/{preview['id']}"
        self.send("POST", run_path + "/start", {"external_confirmation": preview["external_payload_digest"]})
        self.wait_run(run_path)
        self.assertEqual(len(self.sent), 1)
        self.assertFalse(self.local)
        self.send("POST", run_path + "/apply", {"expected_revision_id": current["revision_id"]})
        saved = self.send("GET", path).json()["saved"]
        self.assertEqual(saved["layout"]["hashtags"], "#국어어휘 #중등국어 #필국어")
        self.assertEqual(saved["layout"]["cards"][0]["crop"], current["layout"]["cards"][0]["crop"])
        self.assertEqual(saved["citations"], data["source_ids"])
        local = self.send("POST", path + "/generation", {**data, "provider": "local", "revision_id": saved["revision_id"]}, status=201).json()
        self.assertEqual(local["model"], "qwen-test")
        local_path = base + f"/generation/{local['id']}"
        self.send("POST", local_path + "/start")
        self.wait_run(local_path)
        self.assertEqual(len(self.local), 1)
        self.assertEqual(len(self.sent), 1)
        stale = self.send("POST", path + "/generation", {**data, "revision_id": saved["revision_id"]}, status=201).json()
        saved["layout"]["caption"] = "담당자가 다듬은 게시글입니다."
        edited = self.send("PUT", path, {"layout": saved["layout"], "revision_id": saved["revision_id"]}).json()
        self.assertEqual(edited["source_ids"], data["source_ids"])
        self.send("POST", base + f"/generation/{stale['id']}/start", {"external_confirmation": stale["external_payload_digest"]}, status=409)
        self.assertEqual(len(self.sent), 1)
