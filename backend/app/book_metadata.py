import re

FIELDS = {
    "book_title": ("교재명", r"교재명|도서명|교재 제목|책 제목|서명"),
    "edition": ("판본", r"판본|발행판|개정판|판차|판형 구분|버전"),
    "subject": ("과목", r"과목|교과"),
    "grade": ("대상", r"대상 학년|학년|학습 대상|독자 대상|대상"),
    "exam": ("시험", r"대상 시험|시험|평가"),
    "curriculum": ("교육과정", r"교육과정|교육 과정"),
    "release": ("출간일", r"출시일|출간일|발행일|출간\s*예정일|발매일"),
    "contents": ("구성", r"교재 구성|구성|목차"),
    "benefits": ("특장점", r"특장점|특징|강점"),
    "items": ("수록 문항 수", r"수록 문항 수|수록 문항|문항\s*수|문제\s*수|문항"),
}
LABELS = {key: re.compile(rf"^(?:{pattern})(?:\s*\(문항\))?\s*$") for key, (_, pattern) in FIELDS.items()}
IDENTITY_FIELDS = ("book_title", "edition")
LAUNCH_FIELDS = (*IDENTITY_FIELDS, "grade", "release", "contents", "items")
