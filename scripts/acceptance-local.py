"""Run the synthetic acceptance flow in a dedicated local workspace."""
import argparse
import io
import json
import math
import time
import uuid
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pypdfium2
from docx import Document

from app.api.sessions import Sessions
from app.services.generation import Generation, _schema


def poll(read, ready, settings, seconds=180):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = read()
        if ready(value):
            return value
        time.sleep(.2)
    raise RuntimeError(f"시간 내 완료되지 않았습니다. {settings}")


def percentiles(values):
    ordered = sorted(values)
    return {"samples": [round(value, 3) for value in values],
            **{f"p{p}": round(ordered[math.ceil(len(ordered) * p / 100) - 1], 3) for p in (50, 95)}}


def stream_model(client, endpoint, saved, repeats):
    context = saved["context"]
    first, complete, memory = [], [], []
    for _ in range(repeats):
        started = time.perf_counter()
        arrived = None
        fragments = []
        with client.stream("POST", f"{endpoint}/api/chat", json={
            "model": saved["model"], "messages": Generation.messages(context),
            "format": _schema(context, "draft"), "stream": True, "think": False,
            "options": {"num_ctx": 4096, "num_predict": 1000, "temperature": 0},
        }) as response:
            response.raise_for_status()
            for line in response.iter_lines():
                if not line:
                    continue
                item = json.loads(line)
                token = item.get("message", {}).get("content", "")
                if token:
                    if arrived is None:
                        arrived = time.perf_counter()
                    fragments.append(token)
        if arrived is None or not json.loads("".join(fragments)).get("fields"):
            raise RuntimeError("보도자료 스트리밍 응답에 초안이 없습니다.")
        first.append(arrived - started)
        complete.append(time.perf_counter() - started)
        models = client.get(f"{endpoint}/api/ps").raise_for_status().json()["models"]
        model = next(value for value in models if value["name"] == saved["model"])
        memory.append({key: model[key] for key in ("size", "size_vram")})
    return {"first_content_seconds": percentiles(first), "complete_seconds": percentiles(complete), "model_allocations": memory}


def run(args):
    with httpx.Client(base_url=args.origin, headers={"Origin": args.origin}, timeout=240, trust_env=False) as client:
        def raw(method, path, **kwargs):
            result = client.request(method, path, **kwargs)
            if result.is_error:
                raise RuntimeError(f"{method} {path}: {result.status_code} {result.text}")
            return result

        def api(method, path, body=None, **kwargs):
            result = raw(method, path, json=body, **kwargs)
            return result.json() if result.content else None

        ticket = Sessions(args.data_dir / "workspace.sqlite3").issue_ticket()
        client.headers["X-CSRF-Token"] = api("POST", "/api/session", {"ticket": ticket})["csrfToken"]
        assert api("GET", "/api/status")["ollama"]["state"] == "ready"
        campaign = api("POST", "/api/demo")
        route = f"/api/campaigns/{campaign['id']}"
        files = poll(lambda: api("GET", f"{route}/documents"),
                     lambda rows: len(rows) == 2 and all(row["versions"][0]["status"] == "completed" for row in rows), "데모 자료 처리")
        for document in files:
            api("PATCH", f"{route}/versions/{document['versions'][0]['id']}", {"approved": True})
        facts = {item["field"]: item for item in api("GET", route + "/facts")}
        assert {"120", "125"} <= {candidate["value"] for candidate in facts["items"]["candidates"]}
        selected, sources = [], {}
        for field, value in (("book_title", "한걸음 수학"), ("items", "120")):
            fact = facts[field]
            candidate = next(item for item in fact["candidates"] if item["value"] == value)
            api("POST", f"{route}/facts/{field}/confirm", {"candidate_id": candidate["id"], "scope": fact["scope"],
                "reviewer": "인수 검증", "reason": "가상 교재 편집부 원문 확인"})
            selected.append(candidate["id"])
            sources[field] = candidate["source"]["revision_id"]
        poll(lambda: api("GET", route + "/search/index"), lambda stats: 0 < stats["total"] == stats["embedded"], "Qwen 의미 검색 색인")
        search = []
        for query, field in (("수록 문항", "items"), ("120", "items"),
                             ("문제는 얼마나 들어 있나요", "items"), ("한걸음 수학", "book_title")):
            report = api("GET", route + "/search", params={"q": query})
            found = sources[field] in [item["revision_id"] for item in report["hits"][:5]]
            search.append({"query": query, "mode": report["mode"], "top5": found})
        print(json.dumps({"search": search}, ensure_ascii=True), flush=True)

        draft = api("POST", route + "/content", {"channel": "press"})
        attempts = []
        questions = [
            "한글 보도자료를 작성하세요. 확인한 교재명과 문항 수로 제목, 리드, 본문을 작성하세요.",
            "제목에 한걸음 수학, 리드에 교재명과 120문항을 쓰세요. 본문은 '교재에는 120문항이 수록되어 있다.'로 작성하고, 인용 번호를 citations 배열에 넣으세요.",
            "교재에 120문항이 수록되어 있다는 보도자료를 제목, 리드, 본문 한 문장씩으로 작성하세요. 제공된 발췌를 인용하세요.",
        ]
        for question in questions:
            preview = api("POST", route + "/generation", {"purpose": "draft", "provider": "local",
                "draft_id": draft["id"], "candidate_ids": selected, "question": question})
            run_path = route + f"/generation/{preview['id']}"
            api("POST", run_path + "/start")
            generated = poll(lambda: next(item for item in api("GET", route + "/generation") if item["id"] == preview["id"]),
                             lambda item: item["status"] not in ("queued", "running"), "보도자료 생성")
            attempts.append({key: generated[key] for key in ("status", "elapsed_ms", "error")})
            if generated["status"] == "succeeded":
                break
            assert api("GET", route + f"/content/{draft['id']}")["current_revision_id"] == draft["current_revision_id"]
        if generated["status"] != "succeeded":
            raise RuntimeError(f"가상 교재 생성이 완료되지 않았습니다. {generated['error']}")
        citations = generated["result"]["citations"]
        assert citations and set(citations) <= set(sources.values())
        draft = api("POST", run_path + "/apply", {"expected_revision_id": draft["current_revision_id"]})
        draft_path = route + f"/content/{draft['id']}"
        revision = draft["revision"]
        fields = {**revision["fields"], "title": "한걸음 수학 교재 소개", "lead": "한걸음 수학 교재에 연습 문제 120문항을 담았다.",
                  "body": "교재의 구성과 수록 문항을 소개한다. 교재에는 120문항이 수록되어 있다."}
        draft = api("PUT", draft_path, {"expected_revision_id": revision["id"], "fields": fields,
            "rules": revision["rules"], "citations": revision["citations"], "reason": "가상 검토에서 표현 정리"})
        assert not draft["validation"]["errors"]
        version = {"expected_revision_id": draft["current_revision_id"]}
        api("POST", draft_path + "/review", {**version, "state": "reviewed"})
        exported = raw("POST", draft_path + "/export", json={**version, "format": "docx"}).content
        assert any("120문항" in paragraph.text for paragraph in Document(io.BytesIO(exported)).paragraphs)

        ads = route + "/ads"
        for sample in ("advertising.csv", "advertising-cp949.csv", "advertising-updated.csv"):
            file = api("POST", f"{ads}/samples/{sample}")
            data = {key: file[key] for key in ("sha", "filename")} | {"options": {"currency": "KRW"}}
            preview = api("POST", f"{ads}/preview", data)
            count = api("POST", f"{ads}/confirm", {**data, "fingerprint": preview["fingerprint"],
                "request_id": str(uuid.uuid4()), "update_keys": preview["update_keys"]})["counts"]
            assert count[{"advertising.csv": "add", "advertising-cp949.csv": "duplicate", "advertising-updated.csv": "update"}[sample]] == (1 if "updated" in sample else 4)
        rows = api("GET", ads + "/weekly")["by_creative"]["groups"]
        assert next(row for row in rows if row["label"] == "BANNER-A")["current"]["summary"]["totals"]["clicks"] == 140

        with httpx.Client(timeout=240, trust_env=False) as engine:
            measured_model = stream_model(engine, args.ollama, generated, args.repeats)
        ingestion = []
        with closing(pypdfium2.PdfDocument(args.fixtures / "mixed-rotation-crop.pdf")) as mixed:
            for index in range(args.repeats):
                test_campaign = api("POST", "/api/campaigns", {
                    "book_title": "성능 측정용 교재", "edition": "가상 판본", "title": f"20쪽 혼합 PDF 측정 {index + 1}"})
                documents = f"/api/campaigns/{test_campaign['id']}/documents"
                with closing(pypdfium2.PdfDocument.new()) as pdf:
                    for _ in range(20):
                        pdf.import_pages(mixed, [0])
                    binary = io.BytesIO()
                    pdf.save(binary)
                started = time.perf_counter()
                raw("POST", documents, files={"files": ("mixed-20.pdf", binary.getvalue(), "application/pdf")})
                result = poll(lambda: api("GET", documents),
                              lambda rows: rows and rows[0]["versions"][0]["status"] in {"completed", "partial", "failed"}, "20쪽 PDF 처리")
                version = result[0]["versions"][0]
                assert version["status"] == "completed" and version["progress"]["completed"] == 20
                ingestion.append(time.perf_counter() - started)
        with client.stream("GET", "/api/workspace/backup") as backup:
            backup.raise_for_status()
            with (args.output / "workspace-backup.zip").open("xb") as destination:
                for block in backup.iter_bytes():
                    destination.write(block)
        report = {"campaign": campaign["id"], "draft": draft["id"], "search": search, "valid_citations": len(citations),
                  "docx_bytes": len(exported), "press_model": generated["model"], "generation_attempts": attempts,
                  "press_stream": measured_model, "mixed_pdf_20_pages": percentiles(ingestion)}
        (args.output / "acceptance.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=True, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", required=True)
    parser.add_argument("--ollama", required=True)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--fixtures", type=Path, default=Path("fixtures/generated"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeats", type=int, choices=range(1, 11), default=3)
    args = parser.parse_args()
    for address in (args.origin, args.ollama):
        parsed = urlsplit(address)
        if parsed.scheme != "http" or parsed.hostname != "127.0.0.1" or not parsed.port or parsed.path or parsed.query or parsed.fragment:
            parser.error("검증은 포트를 지정한 IPv4 루프백 주소에서만 실행해 주세요.")
    args.output.mkdir(parents=True, exist_ok=False)
    run(args)


if __name__ == "__main__":
    main()
