import argparse
import asyncio
import json
import re
import sqlite3
import sys
import urllib.error
import urllib.request
from pathlib import Path

import httpx

from app.api.sessions import Sessions
from app.config import Settings
from app.db.database import check_fts
from app.db.recovery import Recovery
from app.db.workspace import Workspace
from app.services.ollama import Ollama


def main() -> int:
    parser = argparse.ArgumentParser(description="Local app setup and validation")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("browser-ticket", "healthcheck", "check-database", "restore-previous"):
        commands.add_parser(name)
    model = commands.add_parser("probe-model")
    model.add_argument("--context", type=int, choices=(4096, 8192), default=4096)
    documents = commands.add_parser("probe-documents")
    documents.add_argument("fixtures", type=Path)
    documents.add_argument("--preview", type=Path, required=True)
    documents.add_argument("--tesseract", default="tesseract")
    documents.add_argument("--tessdata-dir", type=Path)
    args = parser.parse_args()

    try:
        settings = Settings.from_environment()
        if args.command == "browser-ticket":
            print(Sessions(Workspace(settings.data_dir).database).issue_ticket())
        elif args.command == "healthcheck":
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            request = urllib.request.Request("http://127.0.0.1:8000/api/health", headers={"Host": settings.host})
            with opener.open(request, timeout=2) as response:
                return 0 if json.load(response).get("state") == "ready" else 1
        elif args.command == "check-database":
            with sqlite3.connect(":memory:") as db:
                check_fts(db)
            print(f"SQLite {sqlite3.sqlite_version}: FTS5 trigram works")
        elif args.command == "restore-previous":
            version = Recovery(Workspace(settings.data_dir)).restore_previous()
            print(f"Restored the previous database (schema {version}). Start the corresponding app version.")
        elif args.command == "probe-model":
            print(json.dumps(asyncio.run(Ollama(settings).probe(args.context)), ensure_ascii=False, indent=2))
        elif args.command == "probe-documents":
            return probe_documents(args)
    except (OSError, ValueError, RuntimeError, KeyError, sqlite3.Error, httpx.HTTPError, urllib.error.URLError) as error:
        print(str(error), file=sys.stderr)
        return 1
    return 0


def probe_documents(args) -> int:
    import subprocess

    from app.ingestion.probe import ocr_probe, pdf_alignment, scan_pdf_probe

    expected = json.loads((args.fixtures / "expected.json").read_text(encoding="utf-8"))
    pdf = expected["pdf_alignment"]
    alignment = pdf_alignment(args.fixtures / pdf["file"], pdf["page"] - 1, pdf["rectangle"], args.preview)
    print(json.dumps({"pdf_alignment": alignment}, ensure_ascii=False, indent=2), flush=True)
    passed = alignment["digital_text_present"] and alignment["max_alignment_error_px"] <= pdf["max_error_px"]
    for name in expected["ocr"]["files"]:
        file = args.fixtures / name
        probe = scan_pdf_probe if file.suffix == ".pdf" else ocr_probe
        try:
            result = probe(file, args.tesseract, args.tessdata_dir)
        except subprocess.CalledProcessError as error:
            print(error.stderr.decode("utf-8", errors="replace"), file=sys.stderr)
            return 1
        except subprocess.TimeoutExpired:
            print(f"OCR timed out for {file.name}", file=sys.stderr)
            return 1
        text = result["text"]
        compact = re.sub(r"\s+", "", text)
        missing = []
        for term in expected["ocr"]["terms"]:
            if term[0].isdigit():
                found = re.search(rf"(?<!\d){re.escape(term)}(?!\d)", text) is not None
            else:
                found = term in compact
            if not found:
                missing.append(term)
        result["missing_terms"] = missing
        result["expected_terms_found"] = not missing
        print(json.dumps({"file": name, **result}, ensure_ascii=False, indent=2), flush=True)
        passed = passed and result["expected_terms_found"]
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
