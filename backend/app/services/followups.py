import re


TOPICS = (
    ("수록 문항과 회차", ("문항", "회차", "모의고사")),
    ("출간 일정", ("출간일", "출간예정", "출간 예정", "출시일", "발행일")),
    ("대상 독자", ("독자", "학년", "학습 대상", "수험생")),
    ("교육과정과 시험", ("교육과정", "수능", "평가원")),
    ("교재별 구성과 차별점", ("차별점", "특장점", "구성", "해설", "워크북")),
)


def compact(text, limit):
    return " ".join(text.split())[:limit].strip()


def followup_questions(context: dict, result: dict, purpose: str) -> list[str]:
    reply = result.get("answer") or "\n".join(result.get("fields", {}).values())
    current = context["question"]
    history = context.get("conversation", [])
    excerpts = " ".join(item["text"] for item in context["sources"] if item["revision_id"] in result["citations"])
    past = " ".join(f"{item['question']} {item['answer']}" for item in history)
    ranking = [(sum(weight for text, weight in ((current, 3), (reply, 3), (excerpts, 2), (past, 1))
                    if any(word in text for word in keywords)), label) for label, keywords in TOPICS]
    ranking.sort(key=lambda item: item[0], reverse=True)

    questions = []
    if gap := next((compact(item, 90) for item in result["questions"] if item.strip()), ""):
        questions.append(f"방금 남긴 확인 사항 ‘{gap}’의 근거를 찾아주고, 자료에 없으면 어떤 자료가 필요한지 알려줘.")
    if history and history[0]["question"].strip():
        questions.append(f"앞서 물어본 ‘{compact(history[0]['question'], 70)}’와 이번 내용에 공통으로 쓰이는 근거를 정리해줘.")
    for score, topic in ranking:
        if score:
            questions.append(f"{topic}에 대해 자료끼리 일치하는 내용과 추가로 확인할 내용을 나눠줘.")
            break
    if excerpts:
        questions.append("방금 인용한 원문에서 요청서에 사용할 수 있는 문장과 확인이 더 필요한 표현을 나눠줘."
                         if purpose == "draft" else "방금 답변에서 인용한 자료별 핵심 문장과 원문 위치를 짚어줘.")
    asked = {re.sub(r"\W", "", text).casefold() for text in [current, *(item["question"] for item in history)]}
    return [question for question in dict.fromkeys(questions) if re.sub(r"\W", "", question).casefold() not in asked][:3]
