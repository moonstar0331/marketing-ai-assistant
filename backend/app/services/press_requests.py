import re
from collections import defaultdict
from itertools import zip_longest


TOPICS = re.compile(r"도서명|교재명|출간\s*(?:예정)?일|출판사|개정 교육과정|책소개|편찬|기획 의도|대상 독자|학습 대상|특장점|교재 구성|목차")
DETAILS = re.compile(r"모의고사|해설|정답|오답|보충|예상 등급|등급컷|채점 서비스|OMR|학습 계획|판형|단권화|통합형|수록|워크북")
EXERCISE = re.compile(r"고르시오|옳은 것은|옳지 않은|[①②③④⑤]|문답지 (?:배부|회수)|교시 시험 영역")
COMPOSITION = re.compile(r"\d+\s*문항.{0,35}\d+\s*회|총\s*\d+\s*제|\d+\s*회분.{0,35}\d+\s*회분", re.S)
HEADER_PRIORITY = {"도서명": 55, "교재명": 55, "출간예정일": 40, "출간일": 40, "출판사": 26,
                   "목차": 12, "책소개": 12, "출판사 리뷰": 21, "구성": 12, "대상": 12}
PRESS_FORMAT_GUIDE = (
    "견본은 사내 보도자료 요청서 양식에 담긴 기사체 초안이다. 제목과 본문에 [헤드라인], [리드문] 같은 양식 표시는 넣지 않는다. "
    "헤드라인은 공백 포함 약 35~55자로 쓴다. 출판사, 교재명, 독자 또는 대표 특징, 출간 소식을 한 문장에 담되 자료에 있는 이름만 쓴다. "
    "리드문은 약 120~200자로 1~2문단으로 쓴다. 첫 문단에서 누가 어떤 교재를 출간했는지, 이어서 이번 책의 특징을 짚는다. "
    "본문은 근거가 충분할 때 약 600~900자, 3~6문단으로 전개한다. 각 문단은 줄바꿈으로 구분하고 한 가지 주제를 설명한다. "
    "기획 배경, 각 권의 구성과 선정 근거, 학습 활용 방법, 해설·워크북 등 확인된 차별점을 흐름에 맞게 연결한다. "
    "목록이나 광고 구호 대신 ‘출간했다’, ‘수록했다’, ‘제공한다’, ‘활용할 수 있도록 구성했다’와 같은 3인칭 기사체를 쓴다. "
    "독자에게 말을 걸거나 ‘합니다’, ‘해 보세요’ 같은 안내문 어투를 쓰지 않는다. 사실과 수치는 해당 교재에 정확히 귀속한다. "
    "마무리는 제공된 자료에 책임자의 실제 발언, 확인된 판매처나 향후 계획이 있을 때만 1~3문단으로 쓴다. "
    "책임자 발언을 인용할 때는 발언자·직함·원문을 확인하고 고쳐 쓰지 않는다. 근거가 없으면 마무리를 비우고 확인할 사항에 적는다. "
    "분량 목표를 맞추기 위해 같은 사실을 반복하거나 내용을 만들지 않는다. 자료가 부족하거나 서로 다른 내용은 확인할 질문에 남긴다."
)
DIRECT_QUOTE = re.compile(r'“([^”\n]+)”|"([^"\n]+)"')


def copy_paragraphs(text: str) -> list[str]:
    return [part.strip() for part in text.splitlines() if part.strip()]


def request_length_notes(fields: dict) -> list[str]:
    notes = []
    headline = " ".join(copy_paragraphs(fields.get("title", "")))
    lead = copy_paragraphs(fields.get("lead", ""))
    body = copy_paragraphs(fields.get("body", ""))
    if headline and not 30 <= len(headline) <= 65:
        notes.append("견본의 헤드라인은 약 35~55자입니다. 교재명과 출간 소식이 한눈에 보이는지 확인해 주세요.")
    if lead and (not 100 <= len(" ".join(lead)) <= 230 or len(lead) > 2):
        notes.append("견본은 리드문을 약 120~200자, 1~2문단으로 작성합니다.")
    if body and (not 550 <= len(" ".join(body)) <= 1000 or not 3 <= len(body) <= 6):
        notes.append("견본은 본문을 약 600~900자, 3~6문단으로 작성합니다. 늘릴 때는 확인된 기획 배경·권별 구성·학습 방법을 사용해 주세요.")
    return notes


def unsupported_quote(fields: dict, evidence: list[str]) -> bool:
    quotes = [" ".join((left or right).split()) for left, right in DIRECT_QUOTE.findall("\n".join(fields.values()))]
    sources = [" ".join(text.split()) for text in evidence]
    return any(len(quote) >= 12 and not any(quote in source for source in sources) for quote in quotes)


def recommended_press_sources(sources: list[dict]) -> list[int]:
    by_document = defaultdict(list)
    for source in sources:
        text, locator = source["text"][:240], source["locator"]
        if source["needs_review"] or EXERCISE.search(text):
            continue
        label = locator.get("header", "")
        topics = set(TOPICS.findall(text))
        score = min(4, len(topics)) * 6 + min(4, len(set(DETAILS.findall(text)))) * 2
        score += HEADER_PRIORITY.get(label, 0) + (20 if COMPOSITION.search(text) else 0)
        if source.get("method") == "ocr" and not topics and not COMPOSITION.search(text):
            continue
        title = source.get("book_title", "")
        if title and "".join(title.split()) in "".join(text.split()):
            score += 8
        if score:
            cell = (source["version_id"], locator.get("sheet"), locator["cell"]) if locator.get("cell") else None
            by_document[source["version_id"]].append((score, source["revision_id"], "".join(text.split()), cell))

    ranked = [sorted(items, key=lambda item: (-item[0], item[1])) for items in by_document.values()]
    ranked.sort(key=lambda items: (-items[0][0], items[0][1]))
    seen, seen_cells, result = set(), set(), []
    for group in zip_longest(*ranked):
        for item in group:
            if item and item[2] not in seen and item[3] not in seen_cells:
                seen.add(item[2])
                if item[3]:
                    seen_cells.add(item[3])
                result.append(item[1])
                if len(result) == 7:
                    return result
    return result


def press_starter(book_title: str, sources: list[dict]) -> dict[str, str]:
    names = list(dict.fromkeys(source["text"] for source in sources
                               if source["locator"].get("header") in {"도서명", "교재명"} and len(source["text"]) <= 100))
    title = f"‘{book_title}’ 출간"
    lead = f"‘{book_title}’의 출간 소식을 전한다."
    if names and names != [book_title]:
        lead += " 서지 자료에 기재된 도서명은 " + ", ".join(f"‘{name}’" for name in names) + "이다."
    excerpts = []
    for source in sources:
        text = source["text"]
        if len(text) >= 32 and (DETAILS.search(text) or source["locator"].get("header") in {"책소개", "출판사 리뷰"}):
            excerpts.append(text)
    return {"title": title, "lead": lead, "body": "\n\n".join(list(dict.fromkeys(excerpts))[:6])}
