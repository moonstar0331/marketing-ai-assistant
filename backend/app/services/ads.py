import hashlib
import io
import json
import re
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from app.ads import metrics as calc
from app.ads.parse import FIELDS, METRICS, FileProblem, Parsed, guess_mapping, normalise, read_table
from app.ads.samples import SAMPLES, sample_bytes
from app.db.catalog import now
from app.db.database import connection, transaction
from app.db.documents import Conflict
from app.db.workspace import Workspace
from app.services.channels import CHANNELS, DEFAULT_BLOCKED
from app.services.drafts import Drafts

SEP = "␟"
MAX_AD_FILE_BYTES = 20 * 1024 * 1024
SHOWN_ROWS = 500
SHA = re.compile(r"^[0-9a-f]{64}$")
STATUS_ORDER = {"error": 0, "conflict": 1, "update": 2, "add": 3, "duplicate": 4}
COUNTS = ("add", "update", "duplicate", "conflict", "error")


def _plain(value: Decimal | None) -> str | None:
    return None if value is None else format(value, "f")


def _dimensions(values: dict, profile: dict) -> dict:
    return {"grain": profile["grain"], "period_start": values["start"], "period_end": values["end"], "creative": values["creative"],
            "channel": values["channel"], "account": values["account"], "currency": values["currency"],
            "conversion_definition": profile["conversion_definition"]}


def row_key(values: dict, profile: dict) -> str:
    """An external row ID is unique within its channel and account."""
    if values["row_id"]:
        dimensions = ("media", values["channel"], values["account"], values["row_id"])
    else:
        dimensions = tuple(_dimensions(values, profile).values())
    return json.dumps(dimensions, ensure_ascii=False, separators=(",", ":"))


def _digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _metric_text(values: dict) -> dict:
    return {key: _plain(values[key]) for key in METRICS}


def _same_metrics(stored, values: dict) -> bool:
    return all((Decimal(stored[key]) if stored[key] is not None else None) == values[key] for key in METRICS)


class Ads:
    def __init__(self, workspace: Workspace, drafts: Drafts):
        self.workspace = workspace
        self.database = workspace.database
        self.drafts = drafts

    @staticmethod
    def _require_enabled(db, campaign_id: str):
        campaign = db.execute(
            "SELECT ads_enabled, is_demo FROM campaigns WHERE id = ? AND deleted_at IS NULL AND quick = 0",
            (campaign_id,),
        ).fetchone()
        if campaign is None:
            raise KeyError(campaign_id)
        if not campaign["ads_enabled"]:
            raise Conflict("광고 성과를 사용하려면 캠페인 설정에서 켜 주세요.")
        return campaign

    def require_enabled(self, campaign_id: str):
        with connection(self.database) as db:
            self._require_enabled(db, campaign_id)

    # ---- files ---------------------------------------------------------------------------------------------------
    def register(self, stream, filename: str) -> dict:
        sha, size = self.workspace.store_original(stream, max_bytes=MAX_AD_FILE_BYTES)
        return {"sha": sha, "filename": filename, "size": size}

    @staticmethod
    def samples() -> list[dict]:
        return [{"name": name, "label": label} for name, label in SAMPLES.items()]

    def register_sample(self, campaign_id: str, name: str) -> dict:
        with connection(self.database) as db:
            campaign = self._require_enabled(db, campaign_id)
        if not campaign["is_demo"]:
            raise Conflict("가상 교재 데모 캠페인에서만 샘플 광고 파일을 사용할 수 있습니다.")
        return self.register(io.BytesIO(sample_bytes(name)), name)

    def _path(self, sha: str) -> Path:
        path = self.workspace.original_path(sha) if SHA.match(sha) else None
        if path is None or not path.is_file() or path.stat().st_size > MAX_AD_FILE_BYTES:
            raise Conflict("광고 파일을 찾을 수 없습니다. 파일을 다시 선택해 주세요.")
        return path

    # ---- profile and plan ------------------------------------------------------------------------------------------
    def _load(self, sha: str, filename: str, options: dict):
        try:
            table = read_table(self._path(sha), filename, sheet=options.get("sheet"), encoding=options.get("encoding"),
                               delimiter=options.get("delimiter"))
        except FileProblem as problem:
            raise Conflict(str(problem)) from problem
        mapping = guess_mapping(table.header)
        supplied = options.get("mapping")
        if supplied:
            mapping = {key: (supplied.get(key) if supplied.get(key) is not None and 0 <= supplied[key] < len(table.header) else None)
                       for key in FIELDS}
        grain = options.get("grain") or ("period" if mapping["start"] is not None and mapping["end"] is not None else "daily")
        profile = {
            "grain": grain, "creative": (options.get("creative") or "").strip(), "channel": (options.get("channel") or "").strip(),
            "account": (options.get("account") or "").strip(),
            "currency": (options.get("currency") or "").strip().upper(),
            "timezone": (options.get("timezone") or "Asia/Seoul").strip(),
            "conversion_definition": (options.get("conversion_definition") or "").strip(),
        }
        return table, mapping, profile

    @staticmethod
    def _fingerprint(campaign_id, sha, filename, table, mapping, profile, entries, overlaps) -> str:
        rows = [(entry["key"], entry["status"], entry["version"]) for entry in entries]
        return _digest((campaign_id, sha, filename, table.sheet, table.encoding, table.delimiter, mapping, profile, rows, overlaps))

    @staticmethod
    def _mapping_problems(mapping: dict, profile: dict) -> list[str]:
        names = {"date": "날짜", "start": "시작일", "end": "종료일"}
        problems = [f"{names[key]} 열을 선택해 주세요." for key in (("date",) if profile["grain"] == "daily" else ("start", "end"))
                    if mapping.get(key) is None]
        if mapping.get("creative") is None and not profile["creative"]:
            problems.append("소재 열을 선택하거나 소재 이름을 입력해 주세요.")
        if all(mapping.get(key) is None for key in METRICS):
            problems.append("노출·클릭·광고비·전환·매출 중 하나 이상의 열을 선택해 주세요.")
        return problems

    @staticmethod
    def _classify(db, campaign_id: str, parsed: list[Parsed], profile: dict) -> list[dict]:
        stored = {row["row_key"]: row for row in db.execute("SELECT * FROM ad_rows WHERE campaign_id = ?", (campaign_id,))}
        entries = []
        by_key: dict[str, list[dict]] = defaultdict(list)
        for item in parsed:
            entry = {"item": item, "status": "error" if item.errors else None, "messages": list(item.errors),
                     "previous": None, "key": None, "version": None}
            if not item.errors:
                entry["key"] = row_key(item.values, profile)
                by_key[entry["key"]].append(entry)
            entries.append(entry)
        for key, group in by_key.items():
            values = group[0]["item"].values
            row = stored.get(key)
            clash = any(other["item"].values != values for other in group[1:])
            for position, entry in enumerate(group):
                if row is not None:
                    entry["version"] = row["import_id"]
                if clash:
                    entry["status"] = "conflict"
                    entry["messages"].append("같은 행이 파일 안에 서로 다른 값으로 여러 번 있습니다.")
                elif position:
                    entry["status"] = "duplicate"
                    entry["messages"].append("같은 행이 파일 안에 반복됩니다. 첫 행만 사용합니다.")
            if clash:
                continue
            if row is None:
                group[0]["status"] = "add"
            elif any(row[name] != value for name, value in _dimensions(values, profile).items()):
                for entry in group:
                    entry["status"] = "conflict"
                    entry["messages"].append("같은 행 ID가 다른 날짜·소재·통화·전환 정의로 이미 등록되어 있습니다.")
            else:
                entry = group[0]
                entry["previous"] = {metric: row[metric] for metric in METRICS}
                if _same_metrics(row, values):
                    entry["status"] = "duplicate"
                    entry["messages"].append("이미 등록된 행입니다.")
                else:
                    entry["status"] = "update"
                    entry["messages"].append("등록된 값과 달라 수정 대상입니다.")
        return entries

    def _new_overlaps(self, db, campaign_id: str, entries: list[dict], profile: dict) -> int:
        added = [entry for entry in entries if entry["status"] == "add"]
        if not added:
            return 0
        existing, choices = self._rows(db, [campaign_id]), self._choices(db, campaign_id)
        before = {info["key"] for info in self._clusters(existing, choices)[1]}
        extra = [{**_dimensions(entry["item"].values, profile), "id": -index, "campaign_id": campaign_id, **_metric_text(entry["item"].values)}
                 for index, entry in enumerate(added, 1)]
        return len({info["key"] for info in self._clusters(existing + extra, choices)[1]} - before)

    def preview(self, campaign_id: str, sha: str, filename: str, options: dict) -> dict:
        """Read-only: nothing here writes to the database."""
        self.require_enabled(campaign_id)
        table, mapping, profile = self._load(sha, filename, options)
        problems = self._mapping_problems(mapping, profile)
        parsed = [] if problems else normalise(table, mapping, profile)
        with connection(self.database) as db:
            db.execute("BEGIN")
            self._require_enabled(db, campaign_id)
            entries = self._classify(db, campaign_id, parsed, profile)
            known = db.execute("SELECT filename, created_at FROM ad_imports WHERE campaign_id = ? AND file_sha = ? ORDER BY created_at DESC LIMIT 1",
                               (campaign_id, sha)).fetchone()
            overlaps = self._new_overlaps(db, campaign_id, entries, profile)
        counts = dict.fromkeys(COUNTS, 0)
        for entry in entries:
            counts[entry["status"]] += 1
        good = [entry["item"].values for entry in entries if not entry["item"].errors]
        dates = [value for values in good for value in (values["start"], values["end"])]
        shown = []
        for entry in sorted(entries, key=lambda e: (STATUS_ORDER[e["status"]], e["item"].source_row))[:SHOWN_ROWS]:
            item, values = entry["item"], entry["item"].values
            shown.append({
                "source_row": item.source_row, "raw": [item.raw[name] for name in table.header], "status": entry["status"],
                "key": entry["key"], "messages": entry["messages"], "previous": entry["previous"],
                "values": None if item.errors else {key: values[key] for key in ("start", "end", "creative", "channel", "account", "currency")} | _metric_text(values),
            })
        return {
            "file": {"sha": sha, "filename": filename, "format": table.format, "sheets": table.sheets, "sheet": table.sheet,
                     "encoding": table.encoding, "delimiter": table.delimiter, "header": table.header, "truncated": table.truncated,
                     "known_import": dict(known) if known else None},
            "profile": profile, "mapping": mapping, "problems": problems,
            "period": {"start": min(dates), "end": max(dates)} if dates else None,
            "counts": counts, "total": len(entries), "new_overlaps": overlaps, "shown": len(shown), "rows": shown, "applied": False,
            "update_keys": [entry["key"] for entry in entries if entry["status"] == "update"],
            "fingerprint": self._fingerprint(campaign_id, sha, filename, table, mapping, profile, entries, overlaps),
            "missing": {key: sum(values[key] is None for values in good) for key in METRICS},
        }

    # ---- confirmation ------------------------------------------------------------------------------------------------
    def confirm(self, campaign_id: str, sha: str, filename: str, options: dict, update_keys: list[str], *,
                fingerprint: str, request_id: str) -> dict:
        self.require_enabled(campaign_id)
        table, mapping, profile = self._load(sha, filename, options)
        problems = self._mapping_problems(mapping, profile)
        if problems:
            raise Conflict(problems[0])
        if table.truncated:
            raise Conflict("행이 너무 많아 일부만 읽혔습니다. 파일을 나누어 가져와 주세요.")
        parsed = normalise(table, mapping, profile)
        import_id = request_id
        selected = set(update_keys)
        confirmation = _digest((filename, mapping, profile, table.sheet, table.encoding, table.delimiter, fingerprint, sorted(selected)))
        with transaction(self.database) as db:  # all rows or none: a failure rolls the whole import back
            self._require_enabled(db, campaign_id)
            done = db.execute("SELECT * FROM ad_imports WHERE id = ?", (import_id,)).fetchone()
            if done is not None:  # the same confirmation retried after a lost response: report the stored outcome
                if (done["campaign_id"] != campaign_id or done["file_sha"] != sha
                        or (done["confirmation"] is not None and done["confirmation"] != confirmation)):
                    raise Conflict("이미 사용한 확정 요청입니다. 미리보기를 다시 열어 주세요.")
                return {"import_id": import_id, "applied": True, "repeated": True, "counts": {
                    "add": done["added"], "update": done["updated"], "duplicate": done["duplicates"], "conflict": done["conflicts"], "error": done["errors"]}}
            entries = self._classify(db, campaign_id, parsed, profile)
            overlaps = self._new_overlaps(db, campaign_id, entries, profile)
            if fingerprint != self._fingerprint(campaign_id, sha, filename, table, mapping, profile, entries, overlaps):
                raise Conflict("미리보기 이후 프로필이나 등록된 광고 데이터가 바뀌었습니다. 미리보기를 다시 확인해 주세요.")
            if selected - {entry["key"] for entry in entries if entry["status"] == "update"}:
                raise Conflict("미리보기에 없는 수정 대상입니다. 수정할 행을 다시 선택해 주세요.")
            counts = dict.fromkeys(COUNTS, 0)
            todo = []
            for entry in entries:
                status = entry["status"]
                if status == "update" and entry["key"] not in selected:
                    status = "duplicate"  # the user did not select this correction; the registered row stays
                counts[status] += 1
                if status in {"add", "update"}:
                    todo.append((status, entry))
            db.execute(
                """INSERT INTO ad_imports (id, campaign_id, filename, file_sha, format, sheet, encoding, delimiter, profile, added, updated,
                   duplicates, conflicts, errors, created_at, confirmation) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (import_id, campaign_id, filename, sha, table.format, table.sheet, table.encoding, table.delimiter,
                 json.dumps({**profile, "mapping": mapping}, ensure_ascii=False), counts["add"], counts["update"], counts["duplicate"],
                 counts["conflict"], counts["error"], now(), confirmation),
            )
            for status, entry in todo:
                self._write_row(db, campaign_id, import_id, status, entry, profile)
        return {"import_id": import_id, "counts": counts, "applied": True, "repeated": False}

    @staticmethod
    def _write_row(db, campaign_id: str, import_id: str, status: str, entry: dict, profile: dict) -> None:
        item = entry["item"]
        values = item.values
        stamp, metrics = now(), _metric_text(values)
        if status == "add":
            dims = _dimensions(values, profile)
            row_id = db.execute(
                """INSERT INTO ad_rows (campaign_id, row_key, external_id, grain, period_start, period_end, creative, channel, account, currency,
                   conversion_definition, timezone, impressions, clicks, cost, conversions, revenue, import_id, source_row, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING id""",
                (campaign_id, entry["key"], values["row_id"], dims["grain"], dims["period_start"], dims["period_end"], dims["creative"],
                 dims["channel"], dims["account"], dims["currency"], dims["conversion_definition"], profile["timezone"], *metrics.values(),
                 import_id, item.source_row, stamp, stamp),
            ).fetchone()[0]
        else:
            row_id = db.execute("SELECT id FROM ad_rows WHERE campaign_id = ? AND row_key = ?", (campaign_id, entry["key"])).fetchone()[0]
            db.execute(
                """UPDATE ad_rows SET impressions = ?, clicks = ?, cost = ?, conversions = ?, revenue = ?, import_id = ?, source_row = ?,
                   timezone = ?, updated_at = ? WHERE id = ?""",
                (*metrics.values(), import_id, item.source_row, profile["timezone"], stamp, row_id),
            )
        db.execute(
            "INSERT INTO ad_row_versions (row_id, import_id, source_row, action, metrics, raw, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (row_id, import_id, item.source_row, status, json.dumps(metrics), json.dumps(item.raw, ensure_ascii=False), stamp),
        )

    def imports(self, campaign_id: str) -> list[dict]:
        with connection(self.database) as db:
            rows = db.execute("SELECT * FROM ad_imports WHERE campaign_id = ? ORDER BY created_at DESC, id", (campaign_id,)).fetchall()
        return [{key: row[key] for key in row.keys() if key != "confirmation"} | {"profile": json.loads(row["profile"])} for row in rows]

    # ---- stored rows and overlaps ---------------------------------------------------------------------------------------
    @staticmethod
    def _rows(db, campaign_ids: list[str]) -> list[dict]:
        marks = ",".join("?" * len(campaign_ids))
        rows = db.execute(
            f"""SELECT r.*, i.filename, i.file_sha, e.label AS edition
                FROM ad_rows r JOIN ad_imports i ON i.id = r.import_id JOIN campaigns c ON c.id = r.campaign_id
                JOIN editions e ON e.id = c.edition_id WHERE r.campaign_id IN ({marks})""", campaign_ids)
        return [dict(row) for row in rows]

    @staticmethod
    def _choices(db, campaign_id: str) -> dict[str, dict]:
        return {row["cluster_key"]: {"basis": row["basis"], **(json.loads(row["keep_rows"]) if row["keep_rows"] else {})} for row in
                db.execute("SELECT cluster_key, basis, keep_rows FROM ad_overlap_choices WHERE campaign_id = ?", (campaign_id,))}

    @staticmethod
    def _clusters(rows: list[dict], choices: dict[str, dict]) -> tuple[list[dict], list[dict]]:
        """Return (rows that may be summed, overlap infos) for the rows of one campaign.

        An overlap needs a user-chosen basis. While any overlap of a series is unresolved, the whole series
        contributes no rows, so nothing is summed automatically.
        """
        by_series: dict[str, list[dict]] = defaultdict(list)
        for row in rows:
            by_series[calc.series_key(row)].append(row)
        effective, infos = [], []
        for series, members in by_series.items():
            blocked, dropped = False, set()
            for group in calc.clusters(members):
                key = calc.cluster_key(series, group)
                choice = choices.get(key) or {}
                basis = choice.get("basis")
                if "keep" in choice and not {row["id"] for row in group} <= set(choice["seen"]):
                    basis = None  # rows arrived after the user picked individual rows: ask again
                kept = [row for row in group if row["grain"] == basis and ("keep" not in choice or row["id"] in choice["keep"])] if basis else []
                state = "choose" if not basis else "blocked" if calc.clusters(kept) else "resolved"
                blocked = blocked or state != "resolved"
                dropped |= {row["id"] for row in group if row not in kept}
                infos.append({"key": key, "series": series, "group": group, "basis": basis, "state": state, "kept": kept})
            if not blocked:
                effective.extend(row for row in members if row["id"] not in dropped)
        return effective, infos

    def overlaps(self, campaign_id: str) -> list[dict]:
        with connection(self.database) as db:
            rows, choices = self._rows(db, [campaign_id]), self._choices(db, campaign_id)
        result = []
        for info in self._clusters(rows, choices)[1]:
            group = sorted(info["group"], key=lambda r: (r["grain"], r["period_start"], r["id"]))
            sample = group[0]
            result.append({
                "key": info["key"], "creative": sample["creative"], "channel": sample["channel"], "currency": sample["currency"],
                "account": sample["account"],
                "conversion_definition": sample["conversion_definition"],
                "start": min(r["period_start"] for r in group), "end": max(r["period_end"] for r in group),
                "basis": info["basis"], "state": info["state"], "options": sorted({r["grain"] for r in group}),
                "needs_rows": sorted({r["grain"] for r in group if calc.clusters([x for x in group if x["grain"] == r["grain"]])}),
                "kept": [r["id"] for r in info["kept"]],
                "totals": {grain: calc.summarise([r for r in group if r["grain"] == grain]) for grain in {r["grain"] for r in group}},
                "rows": [{"id": r["id"], "grain": r["grain"], "start": r["period_start"], "end": r["period_end"], "filename": r["filename"],
                          "source_row": r["source_row"], **{metric: r[metric] for metric in METRICS}} for r in group],
            })
        return result

    def choose(self, campaign_id: str, key: str, basis: str, keep: list[int] | None = None) -> list[dict]:
        self.require_enabled(campaign_id)
        found = {item["key"]: item for item in self.overlaps(campaign_id)}
        if key not in found or basis not in found[key]["options"]:
            raise Conflict("선택할 수 있는 겹침 범위나 집계 기준이 아닙니다. 화면을 새로 고쳐 주세요.")
        item = found[key]
        stored = None
        if basis in item["needs_rows"]:
            # Summaries of the same unit overlap each other, so the user must pick which rows to sum.
            candidates = [row for row in item["rows"] if row["grain"] == basis]
            chosen = [row for row in candidates if row["id"] in set(keep or [])]
            if not chosen or len(chosen) != len(set(keep or [])):
                raise Conflict("같은 단위의 집계가 서로 겹칩니다. 합산에 사용할 행을 골라 주세요.")
            as_rows = [{**row, "period_start": row["start"], "period_end": row["end"]} for row in chosen]
            if calc.clusters(as_rows):
                raise Conflict("고른 행끼리도 기간이 겹칩니다. 겹치지 않는 행만 골라 주세요.")
            stored = json.dumps({"keep": sorted(row["id"] for row in chosen), "seen": sorted(row["id"] for row in item["rows"])})
        with transaction(self.database) as db:
            self._require_enabled(db, campaign_id)
            db.execute("INSERT INTO ad_overlap_choices (campaign_id, cluster_key, basis, keep_rows, created_at) VALUES (?, ?, ?, ?, ?) "
                       "ON CONFLICT(campaign_id, cluster_key) DO UPDATE SET basis = excluded.basis, keep_rows = excluded.keep_rows, "
                       "created_at = excluded.created_at",
                       (campaign_id, key, basis, stored, now()))
        return self.overlaps(campaign_id)

    def unresolved_overlaps(self, campaign_id: str) -> int:
        with connection(self.database) as db:
            if db.execute("SELECT 1 FROM ad_rows WHERE campaign_id = ? LIMIT 1", (campaign_id,)).fetchone() is None:
                return 0
            rows, choices = self._rows(db, [campaign_id]), self._choices(db, campaign_id)
        return sum(info["state"] != "resolved" for info in self._clusters(rows, choices)[1])

    # ---- analysis ------------------------------------------------------------------------------------------------------
    @staticmethod
    def _scope(db, campaign_id: str, scope: str) -> list[str]:
        campaign = db.execute("""SELECT e.book_id FROM campaigns c JOIN editions e ON e.id = c.edition_id
                                 WHERE c.id = ? AND c.deleted_at IS NULL""", (campaign_id,)).fetchone()
        if campaign is None:
            raise KeyError(campaign_id)
        if scope == "campaign":
            return [campaign_id]
        return [row[0] for row in db.execute("""SELECT c.id FROM campaigns c JOIN editions e ON e.id = c.edition_id
                                                WHERE e.book_id = ? AND c.deleted_at IS NULL""", (campaign["book_id"],))]

    def _effective(self, db, campaign_ids: list[str]):
        usable, everything, held = [], [], set()
        chosen, excluded = set(), set()
        for campaign_id in campaign_ids:
            rows = self._rows(db, [campaign_id])
            effective, infos = self._clusters(rows, self._choices(db, campaign_id))
            usable += effective
            everything += rows
            held |= {(campaign_id, info["series"]) for info in infos if info["state"] != "resolved"}
            for info in infos:
                if info["state"] == "resolved":
                    kept = {row["id"] for row in info["kept"]}
                    chosen.update(kept)
                    excluded.update(row["id"] for row in info["group"] if row["id"] not in kept)
        if len(campaign_ids) > 1 and everything:
            groups = self._book_observations(db, everything, campaign_ids)
            rows = {row["id"]: row for row in everything}
            series = {row_id: (row["campaign_id"], calc.series_key(row)) for row_id, row in rows.items()}
            included = {row["id"] for row in usable}
            book_held = set()
            usable = []
            for representative, copies in groups.items():
                if (copies & chosen and copies & excluded) or any(series[row_id] in held for row_id in copies):
                    book_held.add(series[representative])
                elif copies & included and not copies & excluded:
                    usable.append(rows[representative])
            everything = [rows[row_id] for row_id in groups]
            held |= book_held
        return usable, everything, held

    @staticmethod
    def _book_observations(db, rows: list[dict], campaign_ids: list[str]) -> dict[int, set[int]]:
        """Collapse copies of the same source observation while keeping each campaign's history."""
        by_id = {row["id"]: row for row in rows}
        parents = {row_id: row_id for row_id in by_id}
        by_source, by_media, versions = {}, {}, {}

        def root(row_id):
            while parents[row_id] != row_id:
                parents[row_id] = parents[parents[row_id]]
                row_id = parents[row_id]
            return row_id

        def link(index, key, row_id):
            peer = index.setdefault(key, row_id)
            parents[root(row_id)] = root(peer)

        observations = {
            row_id: (row["row_key"], calc.series_key(row), row["grain"], row["period_start"], row["period_end"], row["timezone"])
            for row_id, row in by_id.items()
        }
        for row_id, row in by_id.items():
            if row["external_id"] and row["channel"] and row["account"]:
                link(by_media, observations[row_id], row_id)

        marks = ",".join("?" * len(campaign_ids))
        for version in db.execute(
            f"""SELECT v.id, v.row_id, v.source_row, v.action, v.metrics, i.file_sha, i.sheet
                FROM ad_row_versions v JOIN ad_imports i ON i.id = v.import_id
                WHERE i.campaign_id IN ({marks}) ORDER BY v.id""", campaign_ids
        ):
            row_id = version["row_id"]
            source = (version["file_sha"], version["sheet"], version["source_row"], version["metrics"])
            link(by_source, (observations[row_id], source), row_id)
            # An explicit correction takes precedence over a later copy of the original report.
            revised = version["action"] == "update"
            versions[row_id] = (revised, version["id"] if revised else -version["id"])

        representatives, copies = {}, defaultdict(set)
        for row_id in by_id:
            group = root(row_id)
            copies[group].add(row_id)
            chosen = representatives.get(group)
            if chosen is None or versions.get(row_id, (False, 0)) > versions.get(chosen, (False, 0)):
                representatives[group] = row_id
        return {representative: copies[group] for group, representative in representatives.items()}

    @staticmethod
    def _unit_label(rows: list[dict]) -> str:
        daily = sum(row["grain"] == "daily" for row in rows)
        parts = ([f"일별 {daily}행"] if daily else []) + ([f"기간 집계 {len(rows) - daily}행"] if len(rows) - daily else [])
        return " · ".join(parts)

    @staticmethod
    def _sources(rows: list[dict]) -> list[dict]:
        grouped: dict[tuple, list[dict]] = defaultdict(list)
        for row in rows:
            grouped[(row["import_id"], row["filename"], row["file_sha"], row["campaign_id"])].append(row)
        return [{"import_id": key[0], "filename": key[1], "sha": key[2], "campaign_id": key[3],
                 "rows": sorted({row["source_row"] for row in members}), "row_ids": sorted(row["id"] for row in members)}
                for key, members in grouped.items()]

    def _window(self, members: list[dict], everything: list[dict], held: set, start: str, end: str) -> dict:
        """Sum the rows inside [start, end]. A summary row that straddles the window edge cannot be split, so it withholds the figure."""
        inside = [row for row in members if row["period_start"] >= start and row["period_end"] <= end]
        partial = [row for row in members if row["period_start"] <= end and row["period_end"] >= start and row not in inside]
        blocked = [row for row in everything if (row["campaign_id"], calc.series_key(row)) in held and row["period_start"] <= end and row["period_end"] >= start]
        status, note = "ok", ""
        if blocked:
            status, note = "pending", "겹치는 광고 기록의 집계 기준을 확인할 때까지 합산을 보류했습니다."
        elif partial:
            status, note = "partial", f"기준 기간 경계에 걸친 기간 집계 {len(partial)}행이 있어 수치를 계산하지 않았습니다. 일별 자료를 추가하거나 기간을 집계 범위에 맞춰 주세요."
        elif not inside:
            status, note = "empty", "이 기간에 등록된 데이터가 없습니다."
        return {"status": status, "note": note, "start": start, "end": end, "units": self._unit_label(inside),
                "daily_days": len({row["period_start"] for row in inside if row["grain"] == "daily"}),
                "summary": calc.summarise(inside) if status == "ok" else None, "sources": self._sources(inside) if status == "ok" else []}

    def analysis(self, campaign_id: str, *, start: str, end: str, compare_start: str | None = None, compare_end: str | None = None,
                 group_by: str = "creative", scope: str = "campaign") -> dict:
        if start > end or bool(compare_start) != bool(compare_end) or (compare_start and compare_start > compare_end):
            raise Conflict("기준 기간과 비교 기간의 시작일과 종료일을 확인해 주세요.")
        if not compare_start:
            span = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
            try:
                compare_end = (date.fromisoformat(start) - timedelta(days=1)).isoformat()
                compare_start = (date.fromisoformat(start) - timedelta(days=span)).isoformat()
            except OverflowError:
                raise Conflict("비교 기간을 계산할 수 없는 날짜입니다. 기간을 확인해 주세요.") from None
        with connection(self.database) as db:
            db.execute("BEGIN")
            data = self._effective(db, self._scope(db, campaign_id, scope))
        return self._report(data, start, end, compare_start, compare_end, group_by, scope)

    def _report(self, data, start, end, compare_start, compare_end, group_by, scope) -> dict:
        usable, everything, held = data
        def label(row: dict) -> str:
            return {"creative": row["creative"], "channel": row["channel"] or "(채널 미지정)", "edition": row["edition"], "all": "전체"}[group_by]

        def grouped(rows: list[dict]) -> dict[tuple, list[dict]]:
            result: dict[tuple, list[dict]] = defaultdict(list)
            for row in rows:
                result[(label(row), row["currency"], row["conversion_definition"])].append(row)
            return result

        usable_groups, all_groups, output = grouped(usable), grouped(everything), []
        for key in sorted(all_groups):
            members, rows = usable_groups.get(key, []), all_groups[key]
            current = self._window(members, rows, held, start, end)
            earlier = self._window(members, rows, held, compare_start, compare_end)
            if current["status"] == "empty" and earlier["status"] == "empty":
                continue
            change = {}
            if current["summary"] and earlier["summary"]:
                for metric in calc.RATIOS:
                    after, before = current["summary"]["ratios"][metric], earlier["summary"]["ratios"][metric]
                    if after is not None and before is not None:
                        change[metric] = str(Decimal(after) - Decimal(before))
            output.append({"label": key[0], "currency": key[1], "conversion_definition": key[2],
                           "channels": sorted({r["channel"] for r in rows}), "creatives": sorted({r["creative"] for r in rows}),
                           "current": current, "previous": earlier, "change": change})
        return {"group_by": group_by, "scope": scope, "current": {"start": start, "end": end},
                "previous": {"start": compare_start, "end": compare_end}, "groups": output,
                "formula": "합계를 먼저 구한 뒤 CTR=클릭÷노출, CPC=광고비÷클릭, 전환율=전환÷클릭, ROAS=매출÷광고비로 계산합니다."}

    def weekly(self, campaign_id: str, week_of: str | None, scope: str) -> dict:
        with connection(self.database) as db:
            db.execute("BEGIN")
            data = self._effective(db, self._scope(db, campaign_id, scope))
        latest = max((row["period_end"] for row in data[1]), default=None)
        if week_of is None and latest is None:
            return {"empty": True}
        try:
            start, end = calc.week_bounds(date.fromisoformat(week_of or latest))
            compare_start = (start - timedelta(days=7)).isoformat()
            compare_end = (start - timedelta(days=1)).isoformat()
        except OverflowError:
            raise Conflict("주간 기준일을 확인해 주세요.") from None
        return {"empty": False, **{name: self._report(data, start.isoformat(), end.isoformat(), compare_start, compare_end, group, scope)
                                   for name, group in (("overall", "all"), ("by_creative", "creative"), ("by_channel", "channel"))}}

    def overview(self, campaign_id: str, scope: str) -> dict:
        with connection(self.database) as db:
            db.execute("BEGIN")
            ids = self._scope(db, campaign_id, scope)
            if len(ids) == 1:
                dates = db.execute("SELECT min(period_start), max(period_end), count(*) FROM ad_rows WHERE campaign_id = ?", ids).fetchone()
                return {"start": dates[0], "end": dates[1], "rows": dates[2]}
            rows = self._rows(db, ids)
            keep = self._book_observations(db, rows, ids)
            rows = [row for row in rows if row["id"] in keep]
        return {"start": min((row["period_start"] for row in rows), default=None),
                "end": max((row["period_end"] for row in rows), default=None), "rows": len(rows)}

    # ---- follow-up writing -----------------------------------------------------------------------------------------------
    def improve(self, campaign_id: str, *, label: str, group_by: str, currency: str, conversion_definition: str, start: str, end: str,
                compare_start: str | None, compare_end: str | None, scope: str) -> dict:
        self.require_enabled(campaign_id)
        report = self.analysis(campaign_id, start=start, end=end, compare_start=compare_start, compare_end=compare_end,
                               group_by=group_by, scope=scope)
        group = next((item for item in report["groups"] if (item["label"], item["currency"], item["conversion_definition"])
                      == (label, currency, conversion_definition)), None)
        if group is None or group["current"]["status"] != "ok":
            raise Conflict("계산 가능한 성과가 있는 소재만 대체 문구 작성으로 연결할 수 있습니다. 집계 기준과 기간을 확인해 주세요.")
        snapshot = {"label": label, "group_by": group_by, "currency": currency, "conversion_definition": conversion_definition, "scope": scope,
                    "current": {key: group["current"][key] for key in ("start", "end", "summary", "units", "daily_days")},
                    "previous": {key: group["previous"][key] for key in ("start", "end", "status", "note", "summary", "units", "daily_days")},
                    "change": group["change"]}
        sources = [*group["current"]["sources"], *group["previous"]["sources"]]
        template = CHANNELS["ad"]
        title = group["creatives"][0] if len(group["creatives"]) == 1 else label
        draft_id = str(uuid4())
        with transaction(self.database) as db:
            self._require_enabled(db, campaign_id)
            db.execute("INSERT INTO drafts (id, campaign_id, channel, created_at) VALUES (?, ?, ?, ?)", (draft_id, campaign_id, "ad", now()))
            self.drafts.append(db, self.drafts.get_row(db, campaign_id, draft_id), {**dict.fromkeys(template.fields, ""), "title": title},
                               {"limits": template.limits, "blocked": DEFAULT_BLOCKED}, [], f"광고 성과 분석에서 시작 — {label} ({start}~{end})")
            db.execute(
                """INSERT INTO draft_ad_links (draft_id, campaign_id, creative, series, current_start, current_end, compare_start, compare_end,
                   snapshot, sources, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (draft_id, campaign_id, label, SEP.join((label, currency, conversion_definition)), start, end,
                 report["previous"]["start"], report["previous"]["end"], json.dumps(snapshot, ensure_ascii=False),
                 json.dumps(sources, ensure_ascii=False), now()),
            )
        return self.drafts.detail(campaign_id, draft_id)
