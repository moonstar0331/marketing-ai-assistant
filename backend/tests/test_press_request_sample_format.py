import io
import unittest

from docx import Document
from docx.oxml.ns import qn

from app.db.documents import Conflict
from app.services.channels import CHANNELS, PRESS_REQUEST, validate_fields
from app.services.drafts import _render_export
from app.services.generation import Generation, _validate
from app.services.press_requests import detailed_press_sources, garbled_text, recommended_press_sources


class PressRequestSampleFormatTests(unittest.TestCase):
    def setUp(self):
        self.fields = {
            "title": "가상출판, 단원별 복습을 돕는 고등 학습 교재 ‘개념과 자료’ 출간",
            "lead": "가상출판이 교과 개념을 정리하고 다양한 자료를 해석하는 데 도움을 주는 고등 학습서 ‘개념과 자료’를 출간했다. "
                    "이 교재는 개념 정리에서 자료 해석과 실전 연습으로 이어지는 학습 흐름을 적용했다. 단원마다 학습 결과를 점검하도록 복습 자료도 제공한다.",
            "body": "\n\n".join((
                "교과 개념을 실제 사례에 적용하는 과정을 중심으로 교재를 기획했다. 단원 도입부에서는 주요 개념과 관련 용어를 정리하고, 개념이 실제 자료에서 어떻게 쓰이는지 살펴볼 수 있도록 사례를 함께 실었다. 학습자가 배운 내용을 새로운 상황에 적용하는 데 도움이 되도록 했다.",
                "교재는 개념 정리, 실전 연습, 단원별 복습으로 구성됐다. 실전 연습에서는 표와 지도 등 다양한 자료를 비교하고 문제 해결에 필요한 정보를 찾도록 했다. 단원별 문제에서도 같은 개념을 다른 조건에 적용하는 문항을 제시한다.",
                "문제 해설에는 정답의 근거와 오답을 고르기 쉬운 이유를 함께 담았다. 문제 풀이 과정에서 혼동한 개념을 다시 읽을 수 있도록 연결 정보를 제공한다. 이로써 문제를 해결한 뒤에도 풀이 과정을 확인하고 같은 원리를 다른 문제에 적용할 수 있다.",
                "워크북은 단원에서 다룬 문제를 다시 풀고 학습 결과를 확인하는 용도로 구성했다. 단원별 복습에서는 실전에서 놓친 지점을 돌아보고, 학습한 개념을 점검할 수 있다. 본책과 워크북을 함께 활용하면 개념 공부부터 실전 연습까지 순서대로 진행할 수 있다. "
                "복습 문제에는 앞선 단원의 개념을 함께 포함해 어떤 부분을 다시 읽어야 하는지 찾을 수 있도록 했다. 학습자는 문항별 해설을 통해 복습한 내용을 다시 점검할 수 있다.",
            )),
            "closing": "‘개념과 자료’의 교재 구성과 예시 문항은 가상출판 교재 소개 자료에서 확인할 수 있다.",
        }
        evidence = [{"revision_id": index, "text": text, "locator": {}, "filename": f"테스트 자료 {index}"}
                    for index, text in enumerate(self.fields["body"].split("\n\n"), 1)]
        evidence[0]["text"] += " 가상 자료에는 단원별 안내와 관련 학습 주제가 포함돼 있으며, 표와 지도에 나온 내용이 어떤 교과 개념을 뒷받침하는지 설명한다. " * 5
        self.context = {"channel": PRESS_REQUEST, "press_format": "gpt", "press_sample": True, "facts": [], "related": None, "question": "자료로 요청서 작성",
                        "sources": evidence, "fields": {key: CHANNELS[PRESS_REQUEST].fields[key] for key in self.fields}, "limits": {}}

    def result(self, **changes):
        return {"fields": {**self.fields, **changes}, "citations": [1, 2, 3, 4], "questions": []}

    def test_ample_evidence_requires_full_paragraphs_and_supported_quotes(self):
        self.assertEqual(_validate(self.result(), self.context, "draft")["questions"], [])
        self.assertIn("3인칭 기사체", Generation.messages(self.context)[0]["content"])
        short = _validate(self.result(body=self.fields["body"].split("\n\n")[0]), self.context, "draft")
        self.assertIn("견본 분량에 못 미쳤습니다", short["questions"][0])
        self.assertEqual(short["fields"]["body"], self.fields["body"].split("\n\n")[0])
        with self.assertRaisesRegex(Conflict, "직접 인용"):
            _validate(self.result(closing="담당자는 “이 문장은 참고자료에 없는 발언이다”라고 설명했다."), self.context, "draft")

    def test_sparse_evidence_allows_short_copy_with_a_visible_reason(self):
        context = {**self.context, "sources": [self.context["sources"][1]]}
        result = self.result(body=self.fields["body"].split("\n\n")[1])
        result["citations"] = [2]
        result["questions"] = [f"확인할 내용 {index}" for index in range(12)]
        checked = _validate(result, context, "draft")
        self.assertIn("자세한 설명이 적어", checked["questions"][0])
        self.assertTrue(any("문단" in note for note in checked["questions"]))

    def test_request_recommendation_keeps_distinct_paragraphs_in_one_review_cell(self):
        sources = [{"revision_id": index, "version_id": "book", "text": text, "method": "xlsx", "needs_review": False,
                    "locator": {"kind": "xlsx_cell", "header": "출판사 리뷰", "sheet": "서지", "cell": "C17"}}
                   for index, text in enumerate(self.fields["body"].split("\n\n"), 1)]
        duplicate = {**sources[0], "revision_id": 5}
        exercise = {**sources[1], "revision_id": 6, "text": "옳은 것은 " + sources[1]["text"]}
        self.assertCountEqual(detailed_press_sources([*sources, duplicate, exercise]), [1, 2, 3, 4])

    def test_column_interleaved_pdf_text_is_flagged_and_never_recommended(self):
        mixed = ("예상 등급컷 분석 오답 해설\n있도록 구성하였습니다. 이 있게 이해할 수 있도록 하였습니다. 대한 추가 해설을 제공하였습니다.")
        orphan = "OMR 카드 빠른 정답\n빠르고 간편하게 채점할 수 있\nOMR 카드를 제공하였습니다. 습니다."
        clean = "문장은 한 단에서 끝나며 줄이 바뀌어도 이어 읽힌다.\n다음 줄은 같은 문단의 나머지 내용이다."
        for text in (mixed, orphan):
            self.assertTrue(garbled_text(text, "pdf"))
            self.assertFalse(garbled_text(text, "xlsx"))
        self.assertFalse(garbled_text(clean, "pdf"))
        locator = {"kind": "pdf_cell", "header": "교재 구성"}
        sources = [{"revision_id": index, "version_id": "book", "text": text, "method": "pdf", "needs_review": False,
                    "locator": locator} for index, text in enumerate((mixed, orphan, clean + " 교재명 구성 수록"), 1)]
        self.assertEqual(recommended_press_sources(sources), [3])
        self.assertEqual(detailed_press_sources(sources), [3])

    def test_selected_pdf_cell_does_not_send_competitor_counts_from_locator(self):
        source = {"revision_id": 5, "text": "워크북을 활용해 일일 테스트와 누적 테스트로 복습할 수 있다.",
                  "filename": "비교표 261026.pdf", "locator": {"kind": "pdf_cell", "header": "경쟁 교재 표제어 900개"}}
        context = {**self.context, "sources": [*self.context["sources"], source]}
        self.assertIn("900개", Generation.messages(context)[1]["content"])
        grounded_context = {**context, "press_grounding": True}
        message = Generation.messages(grounded_context)[1]["content"]
        self.assertIn(source["text"], message)
        self.assertNotIn("900개", message)
        self.assertNotIn("261026", message)
        result = self.result(body=self.fields["body"] + " 표제어 900개를 수록했다.")
        result["citations"].append(5)
        with self.assertRaisesRegex(Conflict, r"본문의 수치\(900개\).*근거"):
            _validate(result, grounded_context, "draft")

    def test_vocabulary_counts_keep_their_unit_and_need_the_actual_citation(self):
        source = {"revision_id": 5, "text": "필수 어휘 2,700개를 다뤘다. 중등 각 750개, 고등 1,200개의 필수 어휘를 수록했다."}
        context = {**self.context, "sources": [*self.context["sources"], source]}
        lead = "중등은 각 750단어, 고등은 1,200단어이며 전체 교재에 2,700단어를 수록했다."
        result = self.result(lead=lead)
        with self.assertRaisesRegex(Conflict, "제안의 인용에서 빠졌습니다"):
            _validate(result, context, "draft")
        result["citations"].append(5)
        self.assertEqual(_validate(result, context, "draft")["fields"]["lead"], lead)
        permitted = tuple(item["text"] for item in context["sources"])
        rules = {"limits": {}, "blocked": []}
        fields = {"department": "편집부", "contact": "담당자", **result["fields"]}
        self.assertEqual(validate_fields(PRESS_REQUEST, fields, rules, [], result["citations"], cited_text=permitted)["errors"], [])
        for count in ("751단어", "750문항", "3종"):
            with self.subTest(count=count):
                invalid = {**result, "fields": {**result["fields"], "lead": lead + f" 이번에 {count}도 수록했다."}}
                with self.assertRaisesRegex(Conflict, rf"리드문의 수치\({count}\).*근거"):
                    _validate(invalid, context, "draft")

    def test_docx_uses_reference_table_typography_and_paragraph_format(self):
        fields = {**dict.fromkeys(CHANNELS[PRESS_REQUEST].fields, ""), **self.fields, "asset_note": "이미지 전달 일정 확인"}
        doc = Document(io.BytesIO(_render_export([], "docx", channel=PRESS_REQUEST, fields=fields)))
        self.assertEqual(len(doc.tables[0].rows), 4)
        self.assertEqual(doc.tables[0].cell(0, 0)._tc.xpath("w:tcPr/w:shd")[0].get(qn("w:fill")), "4BACC6")
        self.assertEqual(len(doc.sections[0].header._element.xpath(".//w:drawing")), 1)
        self.assertEqual(doc.styles["Normal"].font.name, "맑은 고딕")
        self.assertEqual(next(p for p in doc.paragraphs if p.text == self.fields["title"]).runs[0].font.size.pt, 16)
        paragraphs = [p for p in doc.paragraphs if p.text in self.fields["body"].split("\n\n")]
        self.assertEqual(len(paragraphs), 4)
        self.assertTrue(all(p.paragraph_format.first_line_indent.pt == 10 for p in paragraphs))
