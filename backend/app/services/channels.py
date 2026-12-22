import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from urllib.parse import urlsplit

TEMPLATE_VERSION = 1
DEFAULT_BLOCKED = ["무조건 합격", "100% 보장"]
PRESS_REQUEST = "press_request"
INSTAGRAM = "instagram"
INSTAGRAM_MAX_CARDS = 10
INSTAGRAM_COPY = {"caption": "게시글 본문", "hashtags": "해시태그",
                  **{key: f"카드 {index} {label}" for index in range(1, INSTAGRAM_MAX_CARDS + 1)
                     for key, label in ((f"title{index}", "제목"), (f"text{index}", "설명"))}}
INSTAGRAM_LIMITS = {key: 54 if key.startswith("title") else 130 if key.startswith("text") else
                    800 if key == "caption" else 150 for key in INSTAGRAM_COPY}
PRESS_COPY_FIELDS = ("title", "lead", "body")
BANNER_CHANNELS = ("banner15", "banner21")


@dataclass(frozen=True)
class Channel:
    name: str
    fields: dict[str, str]
    limits: dict[str, int]
    optional: tuple[str, ...] = ()


INSTAGRAM_TEMPLATE = Channel("인스타그램 게시물", {**INSTAGRAM_COPY, "layout": "카드 배치"}, INSTAGRAM_LIMITS)


def instagram_hashtags(value: str) -> str:
    tags = {}
    for word in re.split(r"[\s,;#]+", unicodedata.normalize("NFC", value)):
        clean = "".join(char for char in word if char.isalnum() or char == "_")
        if clean:
            tags.setdefault(clean.casefold(), f"#{clean}")
    return " ".join(tags.values())


CHANNELS = {
    PRESS_REQUEST: Channel("보도자료 요청서", {
        "department": "부서명(본부/팀)", "contact": "담당자", "press_schedule": "보도 희망일 및 당부사항",
        "attachments": "첨부파일", "title": "헤드라인", "asset_note": "이미지 전달 메모",
        "lead": "리드문", "body": "본문", "closing": "마무리",
    }, {}, ("press_schedule", "attachments", "asset_note", "closing")),
    "press": Channel("보도자료", {"title": "제목", "lead": "리드", "body": "본문"}, {}),
    "banner15": Channel("배너 15자", {"copy": "배너 문구"}, {"copy": 15}),
    "banner21": Channel("배너 21자", {"copy": "배너 문구"}, {"copy": 21}),
    "push": Channel("앱푸시", {"body": "알림 문구", "link": "링크"}, {"body": 50}, ("link",)),
    "detail": Channel("상세페이지", {"title": "제목", "audience": "독자", "timing": "학습 시점", "body": "차별점", "link": "링크"}, {}, ("link",)),
    "comparison": Channel("교재 비교 기획", {"title": "제목", "audience": "독자", "body": "차별점", "plan": "병행학습 흐름"}, {}),
    "teacher_notice": Channel("샘이나 공지", {"title": "제목", "audience": "대상", "body": "본문", "link": "링크"}, {}, ("link",)),
    "newsletter": Channel("뉴스레터", {"title": "제목", "audience": "대상", "body": "본문", "link": "링크"}, {}, ("link",)),
    "ad": Channel("광고 소재", {"title": "제목", "audience": "대상", "body": "소재 문구", "variant": "대체 문구", "link": "링크"}, {}, ("link",)),
}

# Keep compact title markers such as 500제 distinct from item counts such as 500문항.
AMOUNT = r"\d+(?:,\d{3})*(?:\.\d+)?"
NUMBER_START = rf"(?<![\d,.])({AMOUNT})\s*"
UNITS = r"문항|문제|개월|개|회|권|쪽|페이지|학년|년|월|일|원|명|시간|분|주|%|퍼센트|(?<!\s)제"
VOCABULARY = r"어휘|단어|표제어"
NUMBERS = re.compile(rf"{NUMBER_START}({UNITS})?")
PRESS_NUMBERS = re.compile(rf"{NUMBER_START}({VOCABULARY}|학년도|종(?!합)|단계|{UNITS})?")
VOCABULARY_COUNTS = re.compile(
    rf"(?:{VOCABULARY})\s+({AMOUNT})\s*개|"
    rf"{NUMBER_START}개(?:\s*[,·]\s*(?:초등|중등|고등)\s*(?:각\s*)?({AMOUNT})\s*개)?"
    rf"(?:의\s*|\s+)(?:필수\s+)?(?:{VOCABULARY})"
)
DATES = re.compile(r"(?<!\d)(\d{4})\s*(?:년\s*|[-./])(\d{1,2})\s*(?:월\s*|[-./])(\d{1,2})\s*일?(?!\d)")
UNIT_ALIASES = {"문제": "문항", "페이지": "쪽", "퍼센트": "%", "단어": "어휘", "표제어": "어휘"}
CURRICULUM = re.compile(r"\b\d{4}\s*(?:년\s*)?개정\s*교육\s*과정")


def numeric_claims(text: str, *, items: bool = False, channel: str | None = None) -> set[tuple[str, str]]:
    text = unicodedata.normalize("NFKC", text)
    claims = {(f"{year}-{int(month):02}-{int(day):02}", "") for year, month, day in DATES.findall(text)}
    text = DATES.sub(" ", text)
    numbers = PRESS_NUMBERS if channel == PRESS_REQUEST else NUMBERS
    for match in numbers.finditer(text):
        number, unit = match.groups()
        unit = UNIT_ALIASES.get(unit, unit) or ""
        if (items and unit in {"", "개"}) or (unit == "개" and re.search(r"(?:문항|문제)[^.!?\n]{0,20}$", text[:match.start()])):
            unit = "문항"
        claims.add((number.replace(",", ""), unit))
    return claims


def allowed_numbers(facts: list[dict], *, channel: str | None = None, cited_text: Sequence[str] = ()) -> set[tuple[str, str]]:
    allowed = set().union(*(numeric_claims(fact["value"] + fact.get("unit", ""), items=fact["field"] == "items", channel=channel)
                            for fact in facts))
    if channel == PRESS_REQUEST:
        for text in cited_text:
            allowed.update(numeric_claims(text, channel=channel))
            normalized = unicodedata.normalize("NFKC", text)
            allowed.update((number.replace(",", ""), "어휘") for match in VOCABULARY_COUNTS.findall(normalized)
                           for number in match if number)
    elif channel in BANNER_CHANNELS:
        allowed.update(claim for text in cited_text for claim in numeric_claims(text) if claim[1] == "제")
    return allowed


def format_number(number: str, unit: str) -> str:
    return f"{number}{'단어' if unit == '어휘' else unit}"


def validate_fields(channel: str, fields: dict[str, str], rules: dict, facts: list[dict], citations: list[int],
                    *, cited_text: tuple[str, ...] = ()) -> dict:
    template = CHANNELS[channel]
    errors, warnings, counts = [], [], {}
    allowed = allowed_numbers(facts, channel=channel, cited_text=cited_text)
    for key, label in template.fields.items():
        text = fields.get(key, "")
        if not text.strip() and key not in template.optional:
            errors.append(f"{label}을(를) 입력해 주세요.")
        if key == "link":
            if text and not valid_link(text):
                errors.append("링크에 http 또는 https 웹 주소를 입력해 주세요.")
            continue
        size = len(unicodedata.normalize("NFC", text))
        limit = rules["limits"].get(key)
        counts[key] = {"length": size, "limit": limit}
        if limit and size > limit:
            errors.append(f"{label} {size}자가 제한 {limit}자를 넘었습니다.")
        for word in rules["blocked"]:
            if word.casefold() in text.casefold():
                errors.append(f"{label}에 금칙어가 있습니다 — {word}")
        if channel == PRESS_REQUEST and key not in (*PRESS_COPY_FIELDS, "closing"):
            continue
        difference = numeric_claims(text, channel=channel) - allowed
        if difference:
            numbers = ", ".join(format_number(*value) for value in sorted(difference))
            basis = "선택한 원문이나 확인 사실" if channel == PRESS_REQUEST or channel in BANNER_CHANNELS else "확인된 사실"
            errors.append(f"{label}에 {basis}에서 찾을 수 없는 수치가 있습니다 — {numbers}")
    combined = "\n".join(text for key, text in fields.items()
                         if key != "link" and (channel != PRESS_REQUEST or key in (*PRESS_COPY_FIELDS, "closing")))
    titles = {fact["value"] for fact in facts if fact["field"] == "book_title"}
    if titles and not any(title in combined for title in titles):
        warnings.append("사실표의 교재명 표기가 문구에 들어가는지 확인해 주세요.")
    curriculum_values = {re.sub(r"\s+", "", fact["value"]) for fact in facts if fact["field"] == "curriculum"}
    if channel == PRESS_REQUEST:
        curriculum_values.update(re.sub(r"\s+", "", match) for text in cited_text for match in CURRICULUM.findall(text))
    if any(re.sub(r"\s+", "", match) not in curriculum_values for match in CURRICULUM.findall(combined)):
        errors.append("교육과정 표기를 사실표의 확인값과 맞춰 주세요.")
    if not citations:
        errors.append("원문 근거를 선택해 주세요.")
    return {"errors": list(dict.fromkeys(errors)), "warnings": warnings, "counts": counts}


def valid_link(url: str) -> bool:
    if any(char.isspace() for char in url):
        return False
    try:
        parsed = urlsplit(url)
        return parsed.scheme in {"http", "https"} and bool(parsed.hostname) and parsed.username is None
    except ValueError:
        return False
