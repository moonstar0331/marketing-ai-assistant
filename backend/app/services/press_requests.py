import re
from collections import defaultdict
from itertools import zip_longest


TOPICS = re.compile(r"도서명|교재명|출간\s*(?:예정)?일|출판사|개정 교육과정|책소개|편찬|기획 의도|대상 독자|학습 대상|특장점|교재 구성|목차")
DETAILS = re.compile(r"모의고사|해설|정답|오답|보충|예상 등급|등급컷|채점 서비스|OMR|학습 계획|판형|단권화|통합형|수록|워크북")
EXERCISE = re.compile(r"고르시오|옳은 것은|옳지 않은|[①②③④⑤]|문답지 (?:배부|회수)|교시 시험 영역")
COMPOSITION = re.compile(r"\d+\s*문항.{0,35}\d+\s*회|총\s*\d+\s*제|\d+\s*회분.{0,35}\d+\s*회분", re.S)
HEADER_PRIORITY = {"도서명": 55, "교재명": 55, "출간예정일": 40, "출간일": 40, "출판사": 26,
                   "목차": 12, "책소개": 12, "출판사 리뷰": 21, "구성": 12, "대상": 12}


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
    title = f"{book_title} 출간 안내"
    lead = f"{book_title}의 출간 소식을 전하고자 합니다."
    if names and names != [book_title]:
        lead += " 서지 자료에 기재된 도서명은 " + ", ".join(f"‘{name}’" for name in names) + "입니다."
    excerpts = []
    for source in sources:
        text = source["text"]
        if len(text) >= 32 and (DETAILS.search(text) or source["locator"].get("header") in {"책소개", "출판사 리뷰"}):
            excerpts.append(text)
    return {"title": title, "lead": lead, "body": "\n\n".join(dict.fromkeys(excerpts[:4]))}
