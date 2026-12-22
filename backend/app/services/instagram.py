import json
import re
import unicodedata
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Literal

from PIL import Image
from pydantic import BaseModel, Field, model_validator

from app.db.database import connection, transaction
from app.db.documents import Conflict, Documents
from app.services.channels import INSTAGRAM, INSTAGRAM_COPY, INSTAGRAM_LIMITS, INSTAGRAM_MAX_CARDS, instagram_hashtags
from app.services.drafts import Drafts
from app.services.facts import active_evidence
from app.services.instagram_render import render_card, suggest_background
from app.services.press_requests import garbled_text
from app.services.review_handoff import zip_outputs
from app.services.search import SOURCE_ROWS, evidence_hit

Role = Literal["cover", "comparison", "example", "supplement"]
Background = Literal["blue", "purple", "red", "green", "sand"]
FontFamily = Annotated[str, Field(pattern=r"^(?:sans|serif|font-[0-9a-f]{16})$")]
TextColor = Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]
ROLES = {"cover": "교재 소개", "comparison": "교재 비교", "example": "본문 미리보기", "supplement": "워크북·부록"}
ANCHORS = {"cover": r"교재소개|표지", "comparison": r"교재구성|라인업|비교",
           "example": r"본문|미리보기|학습예시|필수사고도구어|주제별어휘", "supplement": r"워크북|미니북|별책|부록"}
BOXES = {"cover": (14, 4, 86, 10.5), "comparison": (4, 14, 96, 23),
         "example": (6, 27, 94, 35), "supplement": (4, 66, 96, 86)}
COUNT = re.compile(r"(?<![\d,])(\d{1,3}(?:,\d{3})+|\d{2,5})\s*(?:개의?\s*(?:어휘|단어|표제어)|개(?![가-힣])|어휘|단어|표제어)")
TABLE_COUNT = re.compile(r"^\W*(\d{1,3}(?:,\d{3})+|\d{2,5})\s*(?:개|7H)(?=\s*[()（]|\s*$)", re.I)
AUDIENCE = re.compile(r"((?:중등|고등|초등)(?:필수|심화))")
AUDIENCE_RANGE = re.compile(r"([예메]비(?:중|고)|중[1-3]|고[1-3])\s*[~～]\s*((?:중|고)[1-3])")
TOPICS = (
    (r"국어.{0,3}어휘", "국어 어휘"), (r"영어.{0,3}(?:어휘|단어)", "영어 어휘"), (r"사고도구어", "사고도구어"),
    (r"주제별어휘", "주제별 어휘"), (r"모의고사", "모의고사"), (r"문제유형|유형학습", "유형 학습"),
    (r"문항별해설|상세해설|자세한해설", "문항 해설"), (r"개념정리", "개념 정리"), (r"워크북", "워크북"),
    (r"미니북", "미니북"),
)


class Crop(BaseModel):
    left: float = Field(ge=0, lt=100)
    top: float = Field(ge=0, lt=100)
    right: float = Field(gt=0, le=100)
    bottom: float = Field(gt=0, le=100)

    @model_validator(mode="after")
    def bounds(self):
        if self.right - self.left < 1 or self.bottom - self.top < 1:
            raise ValueError("잘라낼 이미지 영역을 가로·세로 각각 1% 이상 선택해 주세요.")
        return self


class CardDesign(BaseModel):
    font_family: FontFamily = "sans"
    description_family: FontFamily | None = None
    title_weight: Literal["regular", "bold"] = "bold"
    title_scale: int = Field(default=100, ge=70, le=140)
    description_scale: int = Field(default=100, ge=70, le=140)
    alignment: Literal["center", "left", "right"] = "center"
    image_layout: Literal["standard", "large", "inset"] = "standard"
    background: Background | None = None
    title_color: TextColor | None = None
    description_color: TextColor | None = None
    image_frame: Literal["none", "line", "paper"] = "none"


class Card(BaseModel):
    role: Role
    version_id: str = Field(min_length=1, max_length=60)
    crop: Crop
    secondary_crop: Crop | None = None
    title: str = Field(max_length=54)
    text: str = Field(max_length=130)
    design: CardDesign = Field(default_factory=CardDesign)


class Book(BaseModel):
    version_id: str = Field(min_length=1, max_length=60)
    crop: Crop
    title: str = Field(min_length=1, max_length=50)
    audience: str = Field(max_length=30)
    count: int | None = Field(default=None, ge=1, le=99999)
    evidence_ids: list[int] = Field(default_factory=list, max_length=6)
    reviewed: bool = False
    cutout: bool = False
    description: str = Field(default="", max_length=65)


class Layout(BaseModel):
    cards: list[Card] = Field(min_length=1, max_length=INSTAGRAM_MAX_CARDS)
    books: list[Book] = Field(max_length=6)
    caption: str = Field(default="", max_length=1500)
    hashtags: str = Field(default="", max_length=250)
    scan_source_ids: list[int] = Field(default_factory=list, max_length=10)
    series_title: str = Field(default="", max_length=54)
    kicker: str = Field(default="", max_length=40)
    publisher: str = Field(default="", max_length=30)
    background: Background | Literal["auto"] = "auto"
    suggested_background: Background = "sand"
    background_style: Literal["gradient", "solid"] = "gradient"


def crop_from_box(box) -> Crop:
    return Crop(**dict(zip(("left", "top", "right", "bottom"), box)))


def _book_name(filename):
    name = unicodedata.normalize("NFC", Path(filename).stem)
    return re.sub(r"(?:[_ -]\d{3,4}|\s*\(w\d{3,4}\))$", "", name, flags=re.I).strip() or name


def _raw_line(row):
    return unicodedata.normalize("NFKC", row["text"]).split("\n", 1)[0].strip()


def _labels(row):
    return set(AUDIENCE.findall(re.sub(r"\s+", "", _raw_line(row))))


def _range(row):
    line = re.sub(r"\s+", "", _raw_line(row))
    if re.search(r"교과서|어휘|기출|수록|과목", line):
        return None
    match = AUDIENCE_RANGE.fullmatch(line.strip("·|+"))
    if not match:
        return None
    first, last = match.groups()
    return first.replace("메비", "예비"), last


def _comparison_headers(rows):
    labels = [(row, _labels(row)) for row in rows if row["locator"].get("box")]
    labels = [(row, tags) for row, tags in labels if len(tags) == 1]
    groups = [[(other, tags) for other, tags in labels
               if abs(other["locator"]["box"][1] - row["locator"]["box"][1]) < .013] for row, _ in labels]
    headers = max(groups, key=lambda group: len(set().union(*(tags for _, tags in group))), default=[])
    if not headers:
        return []
    baseline = headers[0][0]["locator"]["box"][1]
    ranges = {("예비중", "중1"): "중등필수", ("중2", "중3"): "중등심화", ("예비고", "고2"): "고등필수"}
    recognized = set().union(*(tags for _, tags in headers))
    for row in rows:
        target = ranges.get(_range(row))
        box = row["locator"].get("box")
        if target and target not in recognized and box and 0 < box[1] - baseline < .012:
            headers.append((row, {target}))
            recognized.add(target)
    return headers


def _reading(source, rows):
    name = _book_name(source["filename"])
    audience = AUDIENCE.search(re.sub(r"\s+", "", name))
    label = audience[0] if audience else ""
    title = re.sub(r"[-_]+(?=(?:중등|고등|초등))", " ", name)
    title = re.sub(r"(중등|고등|초등)\s*(필수|심화)", r"\1 \2", title)
    candidates = []
    for row in rows:
        if not (quantities := {int(value.replace(",", "")) for value in COUNT.findall(_raw_line(row))}):
            continue
        labels = _labels(row)
        if len(quantities) == 1 and (not labels or labels == {label}):
            candidates.append((next(iter(quantities)), row, bool(labels)))
    exact = [item for item in candidates if item[2]]
    headers = _comparison_headers(rows)
    table = []
    if label and len({next(iter(tags)) for _, tags in headers}) > 1:
        for row in rows:
            box, match = row["locator"].get("box"), TABLE_COUNT.match(_raw_line(row))
            if not box or not match:
                continue
            center = (box[0] + box[2]) / 2
            nearby = [(header, tags) for header, tags in headers if 0 < box[1] - header["locator"]["box"][1] < .052]
            if not nearby:
                continue
            header, tags = min(nearby, key=lambda item: abs(sum(item[0]["locator"]["box"][::2]) / 2 - center))
            if tags == {label} and abs(sum(header["locator"]["box"][::2]) / 2 - center) < .10:
                table.append((int(match[1].replace(",", "")), row, header))
    counts = [*exact, *table] or (candidates if not label else [])
    count = counts[0][0] if counts and len({item[0] for item in counts}) == 1 else None
    ids = [item[1]["revision_id"] for item in counts[:3]]
    ids.extend(item[2]["revision_id"] for item in table[:2])
    target = ""
    if table:
        header = table[0][2]["locator"]["box"]
        for row in rows:
            box, age = row["locator"].get("box"), _range(row)
            if (age and box and 0 <= box[1] - header[1] < .012
                    and abs(sum(box[::2]) / 2 - sum(header[::2]) / 2) < .08):
                target = " ~ ".join(age).replace("예비", "예비 ")
                ids.append(row["revision_id"])
                break
    return Book(version_id=source["id"], title=title[:50], audience=target or (label[:2] + " " + label[2:]).strip(), count=count,
                evidence_ids=list(dict.fromkeys(ids)) if count else [],
                crop=crop_from_box(BOXES["cover"]))


def _regions(rows, tall=True):
    result = {}
    for role, pattern in ANCHORS.items():
        preferred = BOXES[role]
        matches = [row for row in rows if row["locator"].get("box")
                   and re.search(pattern, re.sub(r"\s+", "", _raw_line(row)))]
        match = min(matches, key=lambda row: abs(row["locator"]["box"][1] * 100 - preferred[1]), default=None)
        if role == "comparison":
            headers = _comparison_headers(rows)
            if len({next(iter(tags)) for _, tags in headers}) > 1:
                match = headers[0][0]
        if not tall:
            box = (0, 0, 100, 100)
        elif role == "comparison" and match:
            header = match["locator"]["box"][1]
            top = max(0, header * 100 - 5)
            quantities = [row["locator"]["box"][3] for row in rows if row["locator"].get("box")
                          and 0 < row["locator"]["box"][1] - header < .052 and TABLE_COUNT.match(_raw_line(row))]
            bottom = max(quantities) * 100 + .4 if quantities else top + 9
            box = (preferred[0], round(top, 1), preferred[2], min(100, round(bottom, 1)))
        elif role == "supplement" and match and match["locator"]["box"][1] >= .55:
            position = match["locator"]["box"][1] * 100
            top = position - 24.5 if 82 <= position <= 92 else min(position - 2, preferred[1])
            box = (preferred[0], max(0, round(top, 1)), preferred[2], min(100, round(top + 20, 1)))
        elif match and abs(match["locator"]["box"][1] * 100 - preferred[1]) < 13:
            top = max(0, min(100 - (preferred[3] - preferred[1]), round(match["locator"]["box"][1] * 100 - 1, 1)))
            box = (preferred[0], top, preferred[2], min(100, top + preferred[3] - preferred[1]))
        else:
            box = preferred
        result[role] = {"crop": crop_from_box(box).model_dump(), "evidence_id": match["revision_id"] if match else None}
    return result


def _fil_vocabulary_regions(source, book, regions, width, height, evidence):
    # The design files for this series use the same artwork grid at both upload resolutions.
    if (not 11.7 * width <= height <= 12.4 * width
            or not re.fullmatch(r"필\s*국어(?:\s*어휘)?[-_ ]+(?:중등\s*(?:필수|심화)|고등\s*필수)", _book_name(source["filename"]))):
        return
    book.title = re.sub(r"^필\s*국어(?:\s*어휘)?", "필 국어 어휘", book.title)
    book.cutout = True
    upper = "고등" in book.title
    if book.title.endswith("중등 필수"):
        book.description = "중등 교과서 어휘"
    elif book.title.endswith("중등 심화"):
        book.description = "교과서·학력평가 기출 어휘"
    else:
        book.description = "교과서·수능·모의평가 기출 어휘"
    offsets = {
        "cover": (25.5, 4, 74.8, 10.05),
        "example": (7, 42.6 if upper else 43.7, 94, 47.9 if upper else 48.9),
        "supplement": (7, 67.6 if upper else 70.0, 92, 71.8 if upper else 74.4),
    }
    for role, box in offsets.items():
        regions[role]["crop"] = crop_from_box(box).model_dump()
        if role != "cover":
            located = next((row for row in evidence if row["locator"].get("box")
                            and box[1] <= row["locator"]["box"][1] * 100 <= box[3]
                            and len(re.findall(r"[가-힣]", _raw_line(row))) >= 3), None)
            if located:
                regions[role]["evidence_id"] = located["revision_id"]
    regions["supplement"]["secondary_crop"] = crop_from_box(
        (26, 76.9 if upper else 79.4, 77, 82.4 if upper else 85.0)).model_dump()


def _suggestion(items, evidence):
    chosen, references = [], {}
    for row in evidence:
        line = re.sub(r"\s+", "", _raw_line(row))
        if "\t" in row["text"] or garbled_text(row["text"], row["method"]):
            continue
        chosen.append((line, row))
    topics = []
    for pattern, topic in TOPICS:
        match = next((row for line, row in chosen if re.search(pattern, line)), None)
        if match:
            topics.append(topic)
            references[match["revision_id"]] = match

    reading_order = {"중등 필수": 0, "중등 심화": 1, "고등 필수": 2}
    items = sorted(items, key=lambda item: next((rank for level, rank in reading_order.items()
                                               if item["book"].title.endswith(level)), 3))
    primary = items[0]
    books = [item["book"] for item in items]
    possible_series = {re.sub(r"\s+(?:중등|고등|초등)\s+(?:필수|심화)$", "", book.title) for book in books}
    title = next(iter(possible_series)) if len(possible_series) == 1 else "교재별 학습 구성"
    book_label = title if len(books) > 1 else books[0].title
    sample_series = title == "필 국어 어휘" and primary["book"].cutout
    kicker = "중등부터 고등까지" if sample_series and len(books) > 1 else "내신부터 수능까지" if sample_series else ""
    publisher = "이투스북" if sample_series else ""
    focus = [topic for topic in topics if topic not in {"워크북", "미니북"}][:3]
    feature = ", ".join(focus)
    cover_title = "꼭 필요한\n필수 어휘만 쏙쏙!" if sample_series else book_label
    cover_text = title if sample_series else f"주요 학습 주제는 {feature}입니다." if feature else ""
    cards = [Card(role="cover", version_id=primary["id"], crop=primary["regions"]["cover"]["crop"],
                  title=cover_title, text=cover_text)]
    if len(books) > 1:
        source = next((item for item in items if item["regions"]["comparison"]["evidence_id"]), primary)
        cards.append(Card(role="comparison", version_id=source["id"], crop=source["regions"]["comparison"]["crop"],
                          title="내신과 수능에 필요한 어휘" if sample_series else "교재별 구성 한눈에 보기",
                          text="" if sample_series else "각 교재의 표지와 학습 구성을 비교해 보세요."))
    for role, card_title, description in (
        ("example", "본문에서 미리 보는 학습", "실제 교재의 본문 예시를 확인해 보세요."),
        ("supplement", "함께 살펴보는 부록", "워크북·미니북 등 원문에 표시된 부록 구성을 살펴보세요."),
    ):
        source = primary if sample_series else next((item for item in items if item["regions"][role]["evidence_id"]), None)
        if source:
            ref = source["regions"][role]["evidence_id"]
            if ref:
                references[ref] = next(row for row in source["evidence"] if row["revision_id"] == ref)
            if role == "supplement":
                extras = [topic for topic in ("워크북", "미니북") if topic in topics]
                description = f"{'·'.join(extras)} 구성을 살펴보세요." if extras else "교재와 함께 안내된 부록의 구성을 확인해 보세요."
            if sample_series and role == "example":
                card_title, description = "주제별 필수 어휘 학습", "어휘의 뜻과 예문을 실제 본문에서 확인해 보세요."
            cards.append(Card(role=role, version_id=source["id"], crop=source["regions"][role]["crop"],
                              secondary_crop=source["regions"][role].get("secondary_crop"), title=card_title, text=description))
    lead = f"『{book_label}』를 소개합니다." if book_label != "교재별 학습 구성" else "교재별 학습 구성을 소개합니다."
    detail = f"주요 학습 주제는 {feature}입니다. 카드에서 교재 구성을 살펴보세요." if feature else "카드를 넘겨 교재의 표지와 구성을 확인해 보세요."
    closing = []
    if any(card.role == "example" for card in cards):
        closing.append("본문 예시에서 실제 학습 페이지를 확인할 수 있어요.")
    if any(card.role == "supplement" for card in cards):
        closing.append("교재와 함께 제공되는 부록 구성도 확인해 보세요.")
    caption = "\n\n".join(part for part in (lead, detail, " ".join(closing)) if part)
    specific_tags = [re.sub(r"[^\w가-힣]", "", title)] if book_label != "교재별 학습 구성" else []
    tags = instagram_hashtags(" ".join([*specific_tags, *(topic.replace(" ", "") for topic in topics), "교재소개", "학습자료", "교재정보"]))
    linked = list(references.values())[:10]
    return Layout(cards=cards, books=books, caption=caption, hashtags=" ".join(tags.split()[:5]),
                  scan_source_ids=[item["revision_id"] for item in linked],
                  series_title=title, kicker=kicker, publisher=publisher), linked


class Instagram:
    def __init__(self, documents: Documents, drafts: Drafts, generation):
        self.documents, self.drafts, self.generation = documents, drafts, generation
        self.database = documents.database

    def _versions(self, db, campaign_id):
        if not db.execute("SELECT 1 FROM campaigns WHERE id = ? AND deleted_at IS NULL", (campaign_id,)).fetchone():
            raise KeyError(campaign_id)
        return [version for group in self.documents.list(campaign_id, db) for version in group["versions"] if version["active"]]

    def _sources(self, db, campaign_id):
        return {version["id"]: version for version in self._versions(db, campaign_id) if version["format"] in {"jpeg", "png"}}

    @staticmethod
    def _draft(db, campaign_id):
        return db.execute("""SELECT * FROM drafts WHERE campaign_id = ? AND channel = ?
                             AND deleted_at IS NULL ORDER BY created_at DESC LIMIT 1""", (campaign_id, INSTAGRAM)).fetchone()

    def _saved(self, db, draft):
        if not draft:
            return None
        revision = self.drafts.revision(db, draft["id"], draft["current_revision_id"])
        fields = revision["fields"]
        if not fields["layout"]:
            return None
        settings = json.loads(fields["layout"])
        settings.setdefault("background", "blue")
        layout = Layout.model_validate(settings)
        layout.caption = fields["caption"]
        layout.hashtags = fields["hashtags"]
        for index, card in enumerate(layout.cards, 1):
            card.title, card.text = fields[f"title{index}"], fields[f"text{index}"]
        raw_inputs = json.loads(revision["external_inputs"] or "{}")
        return {"id": draft["id"], "revision_id": revision["id"], "layout": layout, "citations": revision["citations"],
                "source_ids": raw_inputs.get("sources", [])}

    def _path(self, source):
        path = self.documents.workspace.original_path(source["original_sha"])
        if not path.is_file():
            raise Conflict("원본 이미지를 찾을 수 없습니다. 사용할 이미지를 다시 올려 주세요.")
        return path

    def _background_from_cover(self, layout, sources):
        cover = next((card for card in layout.cards if card.role == "cover"), None)
        material = cover or (layout.books[0] if layout.books else layout.cards[0])
        cutout = any(book.cutout for book in layout.books if book.version_id == material.version_id)
        try:
            return suggest_background(self._path(sources[material.version_id]), material.crop, cutout=cutout)
        except Conflict:
            return "sand"

    def inventory(self, campaign_id):
        with connection(self.database) as db:
            return self._inventory(db, campaign_id)

    def _inventory(self, db, campaign_id):
        versions = self._versions(db, campaign_id)
        sources = {version["id"]: version for version in versions if version["format"] in {"jpeg", "png"}}
        scanning = bool(sources) and any(version["status"] in {"queued", "running"} for version in versions)
        rows = {version_id: [] for version_id in sources}
        all_evidence = []
        for row in self._evidence(db, campaign_id):
            item = evidence_hit(row)
            all_evidence.append(item)
            if row["version_id"] in rows:
                rows[row["version_id"]].append(item)
        items = []
        for source in sources.values():
            try:
                with Image.open(self._path(source)) as image:
                    width, height = image.size
                    if image.getexif().get(274) in {5, 6, 7, 8}:
                        width, height = height, width
            except (Conflict, OSError, ValueError):
                continue
            evidence = rows[source["id"]]
            regions = _regions(evidence, tall=height > width * 3)
            book = _reading(source, evidence)
            _fil_vocabulary_regions(source, book, regions, width, height, evidence)
            book.crop = Crop.model_validate(regions["cover"]["crop"])
            items.append({"id": source["id"], "filename": source["filename"], "width": width, "height": height,
                          "approved": source["approved"], "book": book, "regions": regions, "evidence": evidence})
        items.sort(key=lambda item: (-item["width"], item["filename"]))
        preferred = {}
        for source in items:
            preferred.setdefault(_book_name(source["filename"]).casefold(), source)
        initial, suggestion_id, evidence = None, None, []
        if items and not scanning:
            selected = list(preferred.values())[:6]
            image_ids = {item["id"] for item in selected}
            initial, evidence = _suggestion(selected, [row for row in all_evidence
                                                       if row["version_id"] in image_ids or row["version_id"] not in sources])
            initial.suggested_background = self._background_from_cover(initial, sources)
            suggestion_id = sha256(initial.model_dump_json().encode()).hexdigest()
        saved = self._saved(db, self._draft(db, campaign_id))
        stale = self._checklist(db, campaign_id, saved, sources, export=False)
        return {"sources": items, "initial": initial, "saved": saved, "card_limit": INSTAGRAM_MAX_CARDS,
                "outdated": stale, "scanning": scanning, "suggestion_id": suggestion_id, "suggestion_sources": evidence}

    def _checklist(self, db, campaign_id, saved, sources, *, export):
        if not saved:
            return []
        layout, issues = saved["layout"], []
        if {item.version_id for item in [*layout.cards, *layout.books]} - sources.keys():
            issues.append("원본이 교체되거나 삭제되었습니다. 영향을 받은 카드와 교재에서 이미지를 다시 선택해 주세요.")
        if layout.books or layout.scan_source_ids:
            active = {row["revision_id"]: row["version_id"] for row in self._evidence(db, campaign_id)}
            if any(active.get(key) != book.version_id for book in layout.books for key in book.evidence_ids):
                issues.append("교재 정보의 발췌가 변경되었습니다. 원문을 다시 선택하고 교재 정보를 확인해 주세요.")
            if set(layout.scan_source_ids) - active.keys():
                issues.append("스캔 제안에 사용한 발췌가 변경되었습니다. 최신 제안이나 현재 원문을 확인해 주세요.")
        if set(saved["source_ids"]) - {source["revision_id"] for source in active_evidence(db, campaign_id)}:
            issues.append("문구 제안의 승인 근거가 변경되었습니다. 문구와 원문을 다시 대조해 주세요.")
        if export:
            if not all(card.title.strip() for card in layout.cards) or not layout.caption.strip():
                issues.append("각 카드의 제목과 게시글 본문을 입력해 주세요.")
            if any(card.role == "comparison" for card in layout.cards) and not layout.books:
                issues.append("비교 카드에 사용할 교재를 선택해 주세요.")
            if not 3 <= len(instagram_hashtags(layout.hashtags).split()) <= 5:
                issues.append("중복 없이 해시태그를 3~5개 입력해 주세요.")
        return issues

    @staticmethod
    def _evidence(db, campaign_id):
        return db.execute(SOURCE_ROWS + " AND d.campaign_id = ? AND v.id = d.active_version_id ORDER BY r.id", (campaign_id,))

    def save(self, campaign_id, expected, layout, reconfirm=False, from_suggestion=False):
        layout.hashtags = instagram_hashtags(layout.hashtags)
        with transaction(self.database) as db:
            sources = self._sources(db, campaign_id)
            draft = self._draft(db, campaign_id)
            if (draft["current_revision_id"] if draft else None) != expected:
                raise Conflict("다른 화면에서 편집본이 변경되었습니다. 최신 저장본을 다시 열어 주세요.")
            current = self._saved(db, draft)
            citations = current["citations"] if current and not from_suggestion else []
            source_ids = current["source_ids"] if current and not from_suggestion else []
            if reconfirm:
                active = {source["revision_id"] for source in active_evidence(db, campaign_id)}
                citations = [item for item in citations if item in active]
                source_ids = [item for item in source_ids if item in active]
                scan_ids = {row["revision_id"] for row in self._evidence(db, campaign_id)}
                layout.scan_source_ids = [item for item in layout.scan_source_ids if item in scan_ids]
            issues = self._checklist(db, campaign_id, {"layout": layout, "source_ids": source_ids}, sources, export=False)
            if issues:
                raise Conflict(" ".join(issues))
            layout.suggested_background = self._background_from_cover(layout, sources)
            fields = dict.fromkeys(INSTAGRAM_COPY, "")
            fields.update(layout=json.dumps(layout.model_dump(exclude={"caption", "hashtags"}), ensure_ascii=False),
                          caption=layout.caption, hashtags=layout.hashtags)
            for index, card in enumerate(layout.cards, 1):
                fields.update({f"title{index}": card.title, f"text{index}": card.text})
            if current and layout == current["layout"] and source_ids == current["source_ids"]:
                return current
            if not draft:
                draft_id = self.drafts.create_in(db, campaign_id, INSTAGRAM)
                draft = self.drafts.get_row(db, campaign_id, draft_id)
            revision = self.drafts.revision(db, draft["id"], draft["current_revision_id"])
            rules = {**revision["rules"], "limits": INSTAGRAM_LIMITS}
            self.drafts.append(db, draft, fields, rules, citations, "인스타그램 게시물 편집",
                               generation_context={"sources": [{"revision_id": key} for key in source_ids]})
            return self._saved(db, self._draft(db, campaign_id))

    def _output(self, db, campaign_id, expected):
        sources = self._sources(db, campaign_id)
        saved = self._saved(db, self._draft(db, campaign_id))
        if not saved or saved["revision_id"] != expected:
            raise Conflict("현재 저장본으로 미리보기를 갱신해 주세요.")
        return saved, sources

    def card(self, campaign_id, expected, index):
        with connection(self.database) as db:
            saved, sources = self._output(db, campaign_id, expected)
            return self._render(saved["layout"], index, sources)

    def suggestion_card(self, campaign_id, suggestion_id, index):
        with connection(self.database) as db:
            db.execute("BEGIN")
            inventory = self._inventory(db, campaign_id)
            if inventory["suggestion_id"] != suggestion_id:
                raise Conflict("스캔 제안이 변경되었습니다. 새 미리보기를 열어 주세요.")
            return self._render(inventory["initial"], index, self._sources(db, campaign_id))

    def _render(self, layout, index, sources):
        if not 0 <= index < len(layout.cards):
            raise KeyError(index)
        card = layout.cards[index]
        required = {card.version_id, *(book.version_id for book in layout.books if card.role == "comparison")}
        if required - sources.keys():
            raise Conflict("이 카드에서 사용하는 원본이 바뀌었습니다. 이미지를 다시 선택해 주세요.")
        return render_card(layout, index, lambda key: self._path(sources[key]))

    def _export_ready(self, campaign_id, expected):
        with connection(self.database) as db:
            db.execute("BEGIN")
            saved, sources = self._output(db, campaign_id, expected)
            issues = self._checklist(db, campaign_id, saved, sources, export=True)
            if issues:
                raise Conflict(" ".join(issues))
            return saved["layout"], sources

    def export(self, campaign_id, expected):
        layout, sources = self._export_ready(campaign_id, expected)
        output = {f"{index + 1:02d}-{card.role}.jpg": render_card(layout, index, lambda key: self._path(sources[key]))
                  for index, card in enumerate(layout.cards)}
        self._export_ready(campaign_id, expected)
        output.update({"게시글 본문.txt": layout.caption.encode("utf-8"),
                       "해시태그.txt": layout.hashtags.encode("utf-8")})
        return zip_outputs(output)

    def preview(self, campaign_id, expected, provider, source_ids):
        with transaction(self.database) as db:
            saved, sources = self._output(db, campaign_id, expected)
            issues = self._checklist(db, campaign_id, saved, sources, export=False)
            if issues:
                raise Conflict(" ".join(issues))
            layout = saved["layout"]
            image_ids = {item.version_id for item in [*layout.books, *layout.cards]}
            eligible = {row["revision_id"] for row in active_evidence(db, campaign_id)
                        if row["version_id"] in image_ids or row["revision_id"] in layout.scan_source_ids}
            if set(source_ids) - eligible:
                raise Conflict("카드 또는 교재에 사용 중인 이미지에서 승인된 발췌를 골라 주세요.")
            roles = ", ".join(f"{index}번 {ROLES[card.role]}" for index, card in enumerate(layout.cards, 1))
            question = (f"교육 교재 인스타그램 게시물 문구를 작성하세요. 카드 순서: {roles}. "
                        "각 카드의 역할에 맞는 제목과 짧은 설명 한 문장, 자연스러운 게시글 본문 한 편을 씁니다. "
                        "같은 역할의 카드가 여러 장이면 서로 다른 학습 포인트를 소개하세요. "
                        "해시태그는 교재, 독자 또는 학습 주제에 맞춰 서로 다른 3~5개를 공백으로 구분합니다. "
                        "교재명은 승인 발췌 그대로 쓰세요. 서로 다른 교재의 대상과 특징을 합치지 말고, "
                        "같은 교재라는 근거가 불확실하면 시리즈 공통 문구를 쓰세요. 어휘 수와 학년 숫자 등 숫자 주장은 문구에서 생략하세요. "
                        "권별 수치는 확인한 비교 카드에서 따로 표시합니다.")
            return self.generation.preview(campaign_id, "draft", provider, saved["id"], question, [], source_ids, None,
                                           instagram_layout=layout, db=db)
