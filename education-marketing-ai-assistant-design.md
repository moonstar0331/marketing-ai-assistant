# 교육 도서 마케팅 AI 업무 비서 기술 스택 및 설계

조사 기준일 2026-12-15 · [제품 요구사항](education-marketing-ai-assistant-requirements.md)

문서 처리, 근거 검색, 사실 검토와 채널별 초안 작성의 T01~T20 구현은 [AI 기술 문서](education-marketing-ai-assistant-ai-technology.md)에 정리한다.

## 1. 권장 구성

**Python FastAPI 백엔드와 React 프런트엔드를 분리해 개발하고, 웹앱과 Ollama를 Docker Compose로 배포한다.** Windows 실행 스크립트가 `app`과 `ollama` 두 컨테이너를 시작하고 기본 브라우저를 띄운다. `app`의 FastAPI가 빌드된 React 화면과 API를 같은 로컬 주소에서 제공한다. 문서 처리와 검색은 개인 PC에서 실행하며 자료와 편집본은 로컬 저장소에 둔다. GPT 우선 업무 흐름에서는 승인된 대화와 근거만 GPT 호출에 포함한다. [FastAPI 정적 파일](https://fastapi.tiangolo.com/tutorial/static-files/) · [Ollama Docker 설치](https://docs.ollama.com/docker) · [Docker Desktop Windows 설치](https://docs.docker.com/desktop/setup/install/windows-install/)

이미 Docker Desktop을 사용하는 PC라면 같은 실행 묶음으로 배포와 업데이트를 단순화할 수 있다. 처음 설치하는 PC에는 WSL 2와 Docker Desktop 준비가 필요하다. 실행 중 메모리와 디스크 사용량은 웹앱과 함께 WSL 2, 로컬 모델, OCR을 포함해 측정한다. [Docker Desktop WSL 2 권장 사항](https://docs.docker.com/desktop/features/wsl/best-practices/)

| 영역 | 1차 권장 스택 | 선택 이유 |
| --- | --- | --- |
| 웹 UI | React, TypeScript, Vite | 캠페인 탐색, 근거 좌표 표시, 편집·검수 화면의 상태를 브라우저에서 관리한다. 빌드 결과는 `app` 이미지에 포함한다. [Vite 정적 배포](https://vite.dev/guide/static-deploy.html) |
| 로컬 서버 | Python 3.13, FastAPI, Uvicorn | 단일 웹 프로세스에서 화면과 API를 제공한다. CPU 집약 작업은 제한된 별도 프로세스에서 처리한다. [Python 버전 지원](https://devguide.python.org/versions/) · [FastAPI 컨테이너 배포](https://fastapi.tiangolo.com/deployment/docker/) |
| PC 저장소 | SQLite, Python 표준 `sqlite3`, SQL 마이그레이션, Docker 명명 볼륨 | FTS5 검색과 스냅샷 백업을 지원하고 컨테이너 교체 뒤에 작업 데이터를 유지한다. 배포 이미지 빌드에서 FTS5 `trigram` 생성 여부를 확인한다. [Python sqlite3](https://docs.python.org/3/library/sqlite3.html) · [FTS5](https://sqlite.org/fts5.html) · [Docker 볼륨](https://docs.docker.com/engine/storage/volumes/) |
| 문서 | `pdfplumber`, `pypdfium2`, `python-docx` | PDF의 글자 좌표·표 후보와 페이지 이미지를 연결하고, DOCX의 구조 추출과 내보내기에 공통 라이브러리를 쓴다. [pdfplumber](https://github.com/jsvine/pdfplumber) · [pypdfium2](https://pypdfium2.readthedocs.io/en/stable/) · [python-docx](https://python-docx.readthedocs.io/en/latest/api/document.html) |
| OCR | Tesseract 5와 `kor+eng` 로컬 언어 데이터 | 단어별 좌표·신뢰도를 받아 원문 위에 표시한다. 한글 혼합 스캔 품질의 비교 후보는 PaddleOCR PP-OCRv5 한국어 모델이다. [Tesseract 사용법](https://tesseract-ocr.github.io/tessdoc/Command-Line-Usage.html) · [언어 데이터](https://github.com/tesseract-ocr/tessdata_fast) · [PaddleOCR 다국어 모델](https://www.paddleocr.ai/latest/en/version3.x/algorithm/PP-OCRv5/PP-OCRv5_multi_languages.html) |
| 생성·임베딩 | Ollama, 첫 연결 시험용 Qwen3-0.6B `Q8_0`, 품질 비교용 Qwen3.5-4B `Q4_K_M`, Qwen3-Embedding-0.6B `Q8_0` | 한 컨테이너에서 생성과 임베딩을 제공한다. GGUF를 로컬로 등록하고 JSON 스키마 제약을 사용한다. 업무용 생성 모델은 한글 사실 추출·인용·초안 품질을 비교한 뒤 정한다. [GGUF 가져오기](https://docs.ollama.com/import) · [0.6B GGUF](https://huggingface.co/Qwen/Qwen3-0.6B-GGUF) · [4B GGUF](https://huggingface.co/ggml-org/Qwen3.5-4B-GGUF) · [임베딩 GGUF](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B-GGUF) |
| 광고 데이터 | Python 표준 `csv`, `decimal`, `openpyxl` | CSV와 XLSX를 읽고 검증·집계·비율 계산을 코드로 재현한다. XLSX는 읽기 전용으로 처리한다. [Python csv](https://docs.python.org/3/library/csv.html) · [openpyxl 읽기 전용 모드](https://openpyxl.readthedocs.io/en/stable/optimized.html) |
| 배포 | Docker Compose, Docker Desktop WSL 2 백엔드, 버전 고정 앱·Ollama 이미지와 모델팩 | 앱·추론 엔진·모델·사용자 데이터의 갱신 주기를 분리한다. 사내 PC에 Docker 실행 환경과 사용 조건을 먼저 확인한다. [Docker Desktop Windows 설치](https://docs.docker.com/desktop/setup/install/windows-install/) · [Docker Desktop 라이선스](https://docs.docker.com/subscription-billing/desktop-license/) |

### 주요 대안

| 대안 | 적용 조건과 검토 결과 |
| --- | --- |
| Streamlit | 교재 자료와 모델의 품질을 빠르게 확인하는 용도에 적합하다. 캠페인 화면은 원문 위치 링크, 편집본 저장과 충돌 처리, 파일 처리 작업 상태를 명시적으로 연결할 수 있는 FastAPI로 설계한다. [Streamlit 실행 모델](https://docs.streamlit.io/develop/concepts/architecture/caching) |
| llama.cpp 서버 | 모델별 추론 옵션과 로딩 전략을 직접 제어해야 할 때 추론 어댑터를 교체한다. 1차는 모델 등록과 생성·임베딩 API를 한 컨테이너에서 관리하는 Ollama를 사용한다. [llama.cpp 컨테이너](https://github.com/ggml-org/llama.cpp/blob/master/docs/docker.md) |
| PaddleOCR | Tesseract의 한글·수치 인식이 파일럿 기준에 미치지 못하면 한국어 PP-OCRv5를 같은 샘플로 비교한다. 정확도, CPU 처리 시간과 이미지 크기로 교체 여부를 판단한다. [PaddleOCR 다국어 모델](https://www.paddleocr.ai/latest/en/version3.x/algorithm/PP-OCRv5/PP-OCRv5_multi_languages.html) |

## 2. 로컬 실행 구조

### 저장소 구조

`backend/`, `frontend/`, `docker/`, `scripts/`와 루트의 `docker-compose.yml`은 Cortex 프로젝트의 구성을 따른다. 프로젝트 탐색, 자료 업로드, 문서 처리, 원문 인용의 책임 경계를 참고한다. 마케팅 앱에서는 교재·판본·캠페인, 사실 검토, 채널별 콘텐츠, 광고 분석 기능을 각 영역에 배치한다. [Cortex 프로젝트 구조](../cortex-knowledge-base-ai/README.md#project-structure)

```text
marketing-ai-assistant/
├── backend/
│   ├── app/
│   │   ├── api/           # 캠페인, 자료, 사실표, 콘텐츠, 광고, 세션 경로
│   │   ├── services/      # 업무 규칙, 작업 관리, 모델 연결
│   │   ├── ingestion/    # PDF·DOCX·OCR 처리와 검색용 텍스트 변환
│   │   └── db/           # SQLite 저장, 검색 인덱스, 마이그레이션
│   └── pyproject.toml
├── frontend/
│   ├── src/
│   │   ├── pages/         # 개인 홈, 캠페인, 편집·검수, 광고 성과
│   │   ├── components/    # 문서 뷰어, 인용, 사실 검토, 편집기
│   │   └── api/           # FastAPI 호출과 응답 타입
│   └── package.json
├── docker/
│   └── app.Dockerfile    # React 빌드와 FastAPI 실행 이미지를 묶는 다단계 빌드
├── scripts/
│   ├── start.ps1
│   └── stop.ps1
├── docker-compose.yml    # app, ollama, 로컬 볼륨
└── .env.example          # 브라우저 포트와 로컬 모델 이름 등 예시 설정
```

### 브라우저에서 작업이 실행되는 흐름

```mermaid
flowchart LR
    L[Windows 실행 스크립트] --> B[기본 브라우저]
    L --> H
    B <-->|127.0.0.1:8765| H
    subgraph Docker Compose
      H[app · React 정적 화면과 FastAPI] --> D[(작업 데이터 볼륨)]
      H --> W[앱 컨테이너의 문서 워커]
      W --> O[PDF 렌더링과 OCR]
      H --> M[Ollama]
      M --> V[(모델 볼륨)]
    end
    H -. 승인된 요청만 .-> X[OpenAI Responses API]
```

1. `start.ps1`이 Docker Desktop 상태를 확인하고 `docker compose up -d --wait`로 컨테이너를 시작한다. 기본 브라우저 주소는 `http://127.0.0.1:8765`로 하고 포트 충돌 시 로컬 설정으로 변경한다. 이미 실행 중이면 같은 Compose 프로젝트의 브라우저 세션을 다시 연다. `stop.ps1`은 컨테이너를 중지하고 볼륨은 유지한다. 브라우저 탭을 닫아도 가져오기와 색인 작업은 진행된다. 생성·임베딩 모델 등록 상태는 웹 서버의 준비 상태와 구분해 데모 모드를 먼저 열 수 있게 한다. [Docker Compose up](https://docs.docker.com/reference/cli/docker/compose/up/) · [Compose 서비스 설정](https://docs.docker.com/reference/compose-file/services/)
2. React 화면은 상대 경로인 `/api/...`로 FastAPI를 호출한다. 개발 시 Vite가 API 요청을 FastAPI로 전달하고, 배포 시 FastAPI가 `/assets`와 브라우저 화면 경로에 React 빌드 결과를 제공한다. 화면 경로로 바로 접속하거나 새로고침해도 동작하게 하며, 존재하지 않는 API에는 API 오류 응답을 유지한다. FastAPI의 업무 계층은 교재, 근거, 콘텐츠, 광고 집계와 작업 상태를 처리한다. 화면은 작업 ID로 진행 상태를 조회하고 생성 스트리밍이 필요하면 같은 출처에서 SSE를 사용한다. [Vite 정적 배포](https://vite.dev/guide/static-deploy.html) · [FastAPI 정적 파일](https://fastapi.tiangolo.com/tutorial/static-files/) · [SSE](https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events/Using_server-sent_events)
3. SQLite에 `대기 → 처리 중 → 완료/일부 실패/실패/취소` 상태를 기록한다. 단일 Uvicorn 프로세스가 큐를 관리하고 문서 워커는 별도 프로세스에서 페이지 단위 결과를 반환한다. 호스트가 트랜잭션으로 결과와 완료 지점을 커밋한다. 재시작 뒤 미완료 단위를 재개하며 파일 버전·페이지·처리기 버전으로 중복 저장을 막는다. 초기 동시 실행은 생성 1건과 OCR 1건으로 제한하고 PC 메모리와 처리 시간으로 조정한다.

### 브라우저와 로컬 서버의 경계

- Compose는 웹 포트만 `127.0.0.1:8765:8000` 형태로 게시한다. Ollama는 별도 내부 네트워크에 두고 Windows 호스트에 포트를 게시하지 않는다. Docker는 Engine 28.0.0 이전에 같은 L2 네트워크에서 루프백 게시 포트에 접근할 수 있었던 조건을 문서화했다. 그보다 최신인 버전을 기준으로 설치하고 사내 네트워크의 다른 장치에서도 접속 차단을 검증한다. [Docker 포트 게시](https://docs.docker.com/engine/network/port-publishing/) · [Compose 네트워크](https://docs.docker.com/compose/how-tos/networking/)
- 웹앱은 설정된 `127.0.0.1:<포트>`와 일치하는 `Host`만 허용한다. 실행 스크립트가 컨테이너 내 명령으로 짧은 수명의 일회용 토큰을 발급받아 브라우저 URL 프래그먼트로 넘긴다. 브라우저는 같은 출처에서 세션을 만든 뒤 주소에서 토큰을 지운다. 세션 쿠키는 `HttpOnly`와 `SameSite=Strict`를 적용한다. 문서·다운로드·작업 이벤트에 세션을 확인하고 상태 변경 시 CSRF 토큰과 `Origin`을 검사한다. [OWASP CSRF 방어](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html) · [URL 프래그먼트](https://developer.mozilla.org/en-US/docs/Web/URI/Reference/Fragment) · [쿠키 속성](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Set-Cookie)
- 가져오기는 파일 선택·끌어놓기를 사용하고 앱 소유 디렉터리로 복사한다. 파일은 확장자와 형식, 크기·페이지 수·압축 해제량을 검사한다. 원본은 정적 파일 경로 밖에 두고, 미리보기에는 검증된 텍스트와 렌더링 이미지를 제공한다. 원본은 첨부 다운로드로 제공하고 웹 자산의 출처를 콘텐츠 보안 정책으로 제한한다. [FastAPI 업로드](https://fastapi.tiangolo.com/tutorial/request-files/)

## 3. 저장·문서 처리·검색

### 저장 모델과 복원

| 데이터 | 저장 단위 및 규칙 |
| --- | --- |
| 교재·판본·캠페인 | UUID와 생성·수정 시각을 둔다. 캠페인은 대상 판본, 마감, 개인 메모, 다음 업무, 실제 게시 기록을 가진다. |
| 원본·추출·보정 | `Document`, `DocumentVersion`, `SourceUnit`, `ExtractionRevision`을 구분한다. 원본 바이트의 SHA-256과 크기로 동일 파일을 식별하고 같은 원본을 여러 캠페인에 연결할 수 있게 한다. |
| 근거·사실표 | 출처에 문서 버전, 추출 또는 사용자 보정 버전, 위치와 발췌를 고정한다. 사실 후보별 원문과 값, 단위, 상태, 확인자, 일시, 선택 사유를 저장한다. |
| 산출물·검토 | 작성본과 리비전, 템플릿 버전, 근거와 검토 기록을 저장한다. 저장 시 기대 리비전을 비교해 여러 브라우저 탭의 덮어쓰기를 감지한다. |
| 광고·작업·모델 | 가져오기 이력, 활성 데이터와 갱신 내역, 작업 재개 지점, 모델 실행 메타데이터를 저장한다. |

- 작업 데이터 볼륨 `marketing-ai-workspace`를 앱의 `/data`에 마운트하고 SQLite와 원본을 함께 둔다. 앱 설정에는 볼륨명, 컨테이너 경로, 저장량과 다운로드할 수 있는 백업을 표시한다. 모델은 별도 볼륨에 보관한다. SQLite는 외래 키와 WAL을 사용하고 짧은 쓰기 트랜잭션으로 결과를 커밋한다. 원본은 같은 볼륨 안의 임시 경로에서 해시를 확인한 뒤 최종 위치에 이동하고 DB 참조를 커밋한다. 다음 실행에서 참조 없는 임시 파일을 정리한다. [Docker 볼륨](https://docs.docker.com/engine/storage/volumes/) · [SQLite WAL](https://sqlite.org/wal.html)
- 백업은 `sqlite3.Connection.backup()`으로 만든 DB 스냅샷, 참조하는 불변 파일, 스키마 버전과 해시 목록을 묶어 내려받는다. 백업에 참조된 파일의 정리는 묶음이 생성될 때까지 유예한다. 복원은 볼륨 안의 별도 디렉터리에 풀고 파일 경로·크기·해시·DB 무결성과 버전을 확인한 뒤 서비스가 기존 데이터셋을 닫고 활성 데이터셋을 교체한다. 실패하면 기존 데이터셋을 다시 연다. 백업 대상은 업무 DB와 원본·보정본·산출물이다. 검색 인덱스는 복원한 버전과 현재 처리기 버전이 다르면 다시 만든다. [Python sqlite3 백업 API](https://docs.python.org/3/library/sqlite3.html#sqlite3.Connection.backup)

### 추출 및 근거 위치

| 입력 | 처리와 인용 위치 |
| --- | --- |
| 텍스트·혼합 PDF | `pdfplumber`의 글자와 표 후보 좌표로 읽기 순서·문단을 구성한다. 페이지의 텍스트 밀도, 깨진 글자, 이미지 영역을 확인해 디지털 추출, 이미지 영역 OCR, 페이지 OCR 가운데 선택한다. 병합 시 좌표 겹침과 정규화한 텍스트를 비교해 중복을 제거한다. 페이지, 회전·크롭을 반영한 좌상단 기준 정규화 좌표, 발췌를 저장한다. 줄·셀 경계가 불명확한 표는 확인 대상으로 표시한다. |
| 스캔 PDF·PNG·JPEG | `pypdfium2`가 PDF 페이지를 이미지로 만들고 Tesseract의 TSV에서 단어 영역과 신뢰도를 읽는다. PDF는 300dpi 상당에서 시작해 품질과 메모리를 측정한다. 브라우저에서 이미지와 텍스트를 나란히 보여주고 보정은 별도 리비전으로 저장한다. |
| DOCX | `python-docx`의 `iter_inner_content()`로 문단과 표의 순서를 유지하고 스타일과 목록 정보를 해석한다. 표의 행·열과 셀 안 문단을 포함해 제목 경로, 문단 번호 또는 표·행·열로 이동한다. 브라우저는 추출 구조를 보여주며 원본은 다운로드할 수 있다. |
| Markdown·TXT·직접 입력 | 제목 경로와 줄 또는 문단 범위를 보존한다. 직접 입력도 원문 리비전을 생성한다. |

페이지 또는 단위별 실패와 색인 상태를 화면에 표시한다. 보정이나 신판 등록 뒤에는 해당 범위의 색인을 다시 만들고 검색에 사용할 버전을 전환한다. 이전 산출물의 인용은 생성 당시 저장한 발췌와 원본 버전으로 이동한다. 혼합 PDF는 글자가 있는 페이지에도 스캔된 표가 있을 수 있으므로 영역 단위의 판정까지 검증한다. [pdfplumber](https://github.com/jsvine/pdfplumber) · [pypdfium2](https://pypdfium2.readthedocs.io/en/stable/) · [Tesseract TSV 출력](https://tesseract-ocr.github.io/tessdoc/Command-Line-Usage.html)

### 검색과 사실표

1. 등록·승인 상태와 교재·판본·캠페인 범위로 검색 가능 대상을 먼저 결정한다. 기본은 선택한 판본의 활성 문서 버전이다. 구판을 포함하면 검색 결과와 인용 배지에 판본을 표시한다.
2. 문단과 표를 원문 단위로 조각내고 표에는 헤더를 붙인다. 키워드는 FTS5 `trigram`과 교재명·과목·약어의 정규화된 필드를 함께 검색한다. 1~2자 검색은 짧은 질의를 처리하는 필드 조회와 범위 내 문자열 조회를 사용한다. Trigram의 전체 텍스트 검색은 3 유니코드 문자 미만의 질의를 매칭하지 않는다. [SQLite FTS5 Trigram](https://sqlite.org/fts5.html#the_trigram_tokenizer)
3. 의미 검색은 임베딩 모델에서 벡터를 만들고, 1차에서는 범위를 좁힌 뒤 메모리에서 코사인 유사도로 비교한다. 두 검색의 순위를 합쳐 상위 근거를 제공한다. 임베딩 모델·차원·정규화 버전을 저장하며, 모델을 교체하면 별도 세대로 다시 색인한다. 키워드 검색은 벡터 재색인 중에도 쓸 수 있다. 대상 문서 규모에서 지연을 측정한 뒤 벡터 인덱스 도입을 결정한다. [Qwen3 임베딩 모델](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B)
4. 구조화 후보에서 교재명, 대상, 과목, 시험, 교육과정, 출시일, 구성, 특장점, 수치와 단위를 저장한다. 같은 항목의 후보가 다르면 양쪽 인용을 함께 표시하고 `확인 필요`로 전환한다. 검토자가 값을 선택하고 확인 사유를 남긴 시점에 `확인 완료`로 전환한다. 확인할 근거가 없으면 질문을 생성하고, 확정 사실을 요구하는 채널 문구에는 값을 넣기 전에 검토를 요청한다.

## 4. 모델 연결과 업무 흐름

### 모델 실행

- 생성과 임베딩 제공자를 분리한다. 목표 흐름에서는 연결된 GPT가 대화와 초안을 기본으로 맡고 내부 네트워크의 Ollama `/api/embed`가 의미 검색을 보조한다. `/api/chat`은 명시적으로 선택한 오프라인 생성에 쓰며 데모는 가상 교재의 고정 응답을 사용한다. `OLLAMA_NO_CLOUD=1`로 설정하고 로컬 모델 태그만 허용한다. 보급형 PC에서는 `OLLAMA_MAX_LOADED_MODELS=1`과 `OLLAMA_NUM_PARALLEL=1`에서 시작한다. 문서 임베딩을 묶어서 처리하고 생성과 임베딩이 번갈아 실행될 때 모델 교체 시간이 허용 범위인지 확인한다. [Ollama 로컬 설정](https://docs.ollama.com/faq) · [생성 API](https://docs.ollama.com/api/chat) · [임베딩 API](https://docs.ollama.com/api/embed)
- 첫 시험에 쓰는 Intel UHD Graphics 630 PC는 CPU 실행을 기준으로 한다. Qwen3-0.6B `Q8_0`과 문맥 4K로 설치·연결·구조화 응답을 먼저 확인하고, 같은 샘플에서 Qwen3.5-4B `Q4_K_M`과 문맥 4K~8K의 응답 시간·품질을 비교한다. Windows 11 x64, RAM 16GB는 검증 가정이다. Windows·WSL 2 메모리, 모델 재로딩 지연, OCR 동시 실행을 실측해 최소 사양을 정한다. NVIDIA GPU 경로는 별도 검증한다. [Docker Desktop GPU 지원](https://docs.docker.com/desktop/features/gpu/) · [0.6B 모델 카드](https://huggingface.co/Qwen/Qwen3-0.6B) · [4B 모델 카드](https://huggingface.co/Qwen/Qwen3.5-4B)
- 모델 입력의 문서와 사용자 지시는 역할을 분리한다. 앱이 선택한 사실·근거의 ID만 모델에 제공하고, 모델은 사실 후보·인용 ID·확인 질문 또는 초안 JSON을 돌려준다. 완료 시 스키마, 근거 ID가 요청 범위 안에 있는지, 단위와 수치가 확인된 사실에 연결되는지를 검증한다. 근거 링크는 앱이 구성한다. 새 출력은 비교 가능한 제안으로 보관하고 사용자가 적용할 때 새 편집 리비전을 만든다. 실패·취소는 기존 편집본을 보존한다.
- 실행 기록에는 제공자·모델·모델팩 버전, 프롬프트·템플릿 버전, 사용 근거 ID, 상태, 소요 시간, 토큰 사용량 및 확인 가능한 비용을 넣는다. 원문·프롬프트 본문·비밀키는 진단 로그에서 제외한다.
- 선택형 GPT는 사내 외부 처리 승인·테스트 자격 증명·사용자 활성화가 갖춰진 뒤 생성 어댑터를 연결한다. 요청 화면에서 전송할 발췌와 문구를 보여주고 서버가 원문·파생 초안·메모의 외부 처리 허용 상태를 전송 직전에 다시 검사한다. 키는 사용자 접근으로 제한된 PC의 파일을 Compose secret으로 웹 컨테이너에만 주입한다. 설정 화면에서는 연결과 사용 권한을 관리하고, 키 파일은 작업 백업에서 제외한다. `store: false`와 제공자의 남용 모니터링 로그 보존 조건을 사내 정책과 함께 확인한다. 로컬 엔진 장애 시에는 상태와 재시도 방법을 표시한다. [Compose secrets](https://docs.docker.com/compose/how-tos/use-secrets/) · [OpenAI 데이터 처리 정책](https://developers.openai.com/api/docs/guides/your-data)

### 작업 화면과 채널 검수

캠페인의 **자료 등록·요약 → AI 제안·피드백 → 문구 편집·검토** 흐름을 기본 경로로 제공한다. 파일별 요약은 활성 버전의 텍스트에서 제목·서지·교재 구성·차별점 등 홍보에 관련된 원문을 우선 골라 표시한다. 요약 문장과 핵심 단어는 모델 추론 없이 계산하고 발췌마다 원문 위치를 유지한다.

사용자는 제안받을 채널과 공통 근거를 한 화면에서 고른다. 요청서·보도자료·15자 배너·21자 배너는 채널별 생성 요청과 기존 문구 검증기로 처리한다. 서버는 미리보기 전체의 모델·원문 권한·편집본을 확인한 후 선택한 요청을 함께 대기열에 넣고, 완료된 결과부터 보여준다. 수정 제안은 이전에 완료한 같은 채널의 결과와 사용자의 피드백을 입력에 담고 다시 미리 본다. 이전 제안은 기록에 남고, 명시적으로 적용할 때만 편집본의 새 버전을 저장한다. [캠페인 워크플로 서비스](backend/app/services/campaign_workflow.py) · [캠페인 제안 연결 스키마](backend/app/db/migrations/009.sql)

보도자료 요청서는 본 수능실전 500제·워드마스터 중등·필 국어 어휘 견본 공통의 기사체와 A4 양식을 적용한다. 요청서 전용 프롬프트에 헤드라인 약 35~55자, 리드문 약 120~200자, 본문 약 600~850자·3~6문단을 제시한다. GPT 요청서에는 서지 엑셀의 출판사 리뷰 등 긴 발췌를 우선 추천하며, 같은 셀의 서로 다른 설명 문단도 개별 발췌로 선택할 수 있다. 입력의 상세 발췌가 충분하면 최소 600자와 3문단을 검증하고, 근거가 제한된 짧은 초안에는 실제 분량과 보완에 필요한 자료를 표시한다. 담당자 입력란은 편집 화면에서 채우며, GPT가 제안한 마무리는 기존 담당자 작성 내용을 보존하면서 비어 있는 항목에 적용한다. [작성 기준](backend/app/services/press_requests.py) · [Word 레이아웃](backend/app/services/press_request_docx.py)

홈은 월간 달력, 이전·다음 달 탐색, 오늘 이동, 선택한 날짜의 일정 목록을 제공한다. 캘린더 종류를 필터링하며, 작은 화면은 날짜 칸에 일정 표식을 표시하고 선택한 날짜의 목록을 달력 아래에 배치한다. 게시·내보내기의 시각은 브라우저의 현지 날짜로 읽는다. [Google Calendar 월간 탐색](https://support.google.com/calendar/answer/6110849) · [Outlook 선택 날짜 일정](https://support.microsoft.com/en-us/outlook/calendar-in-outlook-web-app)

| 화면 | 동작 |
| --- | --- |
| 개인 홈·캘린더 | 진행 중 캠페인, 출시·마감, 다가오는 검토, 답변이 필요한 질문, 최근 작업을 보여준다. 템플릿의 필수 산출물, 마감, 사실 충돌, 검토 메모, 실제 게시 기록을 규칙으로 평가한다. 제안은 관련 작업이나 원문으로 이동한다. |
| 교재·캠페인 | 판본, 자료·보정본, 사실표, 광고 파일과 산출물을 한 곳에서 연다. 다음 업무를 선택할 때 이번 요청에 포함할 확인 사실, 발췌, 관련 초안을 미리 보여준다. |
| 콘텐츠 편집·검토 | 보도자료 리드와 본문, 배너·앱푸시, 상세페이지·교재 비교, 샘이나 공지·뉴스레터·광고 소재를 버전이 있는 템플릿으로 관리한다. 제목·본문·대상·링크·재사용 문구·변형을 템플릿 필드에 반영한다. 작성 중, 검토 필요, 검토 완료, 내보냄 상태와 개인 검토 사유를 기록한다. |
| 미리보기·내보내기 | 교재명·교육과정 표기, 금칙어, 근거가 필요한 수치, 필수 필드, 길이를 서버 규칙으로 검사한다. 브라우저에서 복사하고 TXT·Markdown 및 보도자료 DOCX를 내려받는다. 실제 게시 링크와 일시는 담당자가 기록한다. |

보도자료 요청서는 별도 산출물로 저장한다. 현재 적용 중인 승인 자료에서 리플렛·서지 정보·교재 구성에 해당하는 발췌를 추천한다. 서지 XLSX는 시트와 셀을 원문 위치로 연결하며 보도자료 요청서 Word의 전달 정보는 표, 헤드라인과 리드문·본문·마무리는 문단으로 출력한다. 다른 문구에서 참고 초안으로 다시 쓰는 범위는 헤드라인·리드문·본문이다.

질문과 초안의 결과 아래에는 같은 캠페인의 대화·응답·인용·미해결 항목을 반영한 추천 후속 질문을 표시한다. 이어 묻기를 선택하면 최대 세 차례의 질문·응답 일부를 PC 실행 미리보기에 포함한다. 직전 답변의 인용을 이어 쓸 수 있고 실행 전 활성 자료 여부를 다시 확인한다.

삭제는 항목을 휴지통으로 이동한다. 캠페인을 이동하면 산하 자료, 문구와 광고 집계가 작업 화면에서 제외된다. 자료는 버전 전체가 검색·사실표·새 AI 입력에서 빠지고, 해당 근거가 없어진 미리보기는 실행할 수 없다. 삭제할 때 진행 중인 해당 캠페인·문구의 생성과 캠페인·자료의 추출을 취소한다. 휴지통을 포함한 백업은 원본 파일과 이력을 보존하며, 복원하면 취소된 작업의 재개 여부를 사용자가 선택한다.

배너 15자·21자, 앱푸시 50자를 기본 채널 설정으로 둔다. 서버에서 NFC 정규화한 뒤 Unicode 확장 자소 묶음 단위로 세고 공백·문장부호를 포함한다. 실제 채널이 UTF-16 길이나 바이트 제한을 사용하면 템플릿의 계산 규칙을 적용한다. 보도자료 A4 기준 리드문 5~6줄과 본문 12~15줄은 편집 목표로 표시한다. A4 미리보기는 글꼴·여백·문단 간격을 DOCX 템플릿과 맞춰 추정하고 줄바꿈은 내보낸 문서를 열어 확인한다. [Unicode 텍스트 분할](https://www.unicode.org/reports/tr29/)

## 5. 광고 파일과 후속 제안

1. 파일 해시를 확인하고 XLSX 시트 또는 CSV 인코딩·구분자, 기간, 열 매핑, 원본 행, 오류와 누락을 미리 보여준다. CSV는 UTF-8과 업무 자료에 쓰이는 CP949를 검증 대상으로 둔다. 교재·캠페인·소재 연결, 통화, 시간대, 전환 정의와 데이터 단위를 가져오기 프로필로 기록한다.
2. 매체가 제공하는 안정적인 행 ID가 있으면 이를 우선 사용한다. 없으면 프로필이 정의한 집계 단위에 따라 매체·광고 계정·보고 날짜·캠페인·소재·분류 차원 등을 키로 쓴다. 가져오기 전 추가·갱신·중복·충돌 건수를 표시한다. 같은 키의 확인된 갱신은 단일 트랜잭션으로 적용한다. 일별 데이터와 기간 집계처럼 비교 단위가 다르고 범위가 겹치면 집계 대상을 사용자가 선택할 때까지 자동 합산을 보류한다.
3. 선택한 집계 범위에서 노출·클릭·비용·전환·매출을 각각 합산한다. `CTR = 클릭 ÷ 노출`, `CPC = 비용 ÷ 클릭`, `전환율 = 전환 ÷ 클릭`, `ROAS = 매출 ÷ 비용`으로 계산한다. CTR·전환율·ROAS는 화면에 백분율로 표시한다. 분모가 0이거나 필요한 원천값이 누락되면 계산 불가로 처리한다. 통화나 전환 기준이 다른 데이터는 개별 집계로 표시한다.
4. 교재·채널·소재별 비교와 주간 요약에서 수치, 단위, 출처, 기준 기간과 비교 기간을 함께 보여준다. CTR 변화에 연결한 문구 개선 작업에는 해당 소재와 원천 데이터 이력을 붙인다. 모델을 사용해 요약하는 경우 앱에서 계산한 수치를 입력으로 제공한다. 파일럿 보고는 예산·시즌·전환 기준 차이를 함께 기록한다.

## 6. 배포·검증·팀형 이관

### 배포와 오프라인 실행

- Windows 11 x64, Docker Desktop WSL 2와 Edge에서 우선 검증한다. 사내 관리 정책에서 WSL 2와 Docker Desktop을 허용하는지 확인한다. Docker의 작은 기업 무료 조건은 직원 250명 미만이면서 연 매출 미화 1,000만 달러 미만이다. 회사의 사용 조건과 구독 상태, Docker Desktop 설치에 필요한 권한을 파일럿 전에 확인한다. [Docker Desktop 라이선스](https://docs.docker.com/subscription-billing/desktop-license/) · [Windows 설치 요구사항](https://docs.docker.com/desktop/setup/install/windows-install/)
- 배포 묶음에는 `docker-compose.yml`, `scripts/start.ps1`, `scripts/stop.ps1`, 실행 안내, 이미지와 모델의 버전·해시 목록을 둔다. `docker/app.Dockerfile`의 Node 빌드 단계에서 `frontend/`를 정적 파일로 만들고, Python 실행 단계에 그 결과와 FastAPI, OCR 바이너리와 `kor+eng` 데이터를 복사한다. 프런트엔드 화면은 `app`이 제공한다. 사용자 PC는 미리 빌드된 `app` 이미지와 버전이 고정된 Ollama 이미지를 실행한다. GPU 테스트를 통과하면 NVIDIA 설정을 별도 Compose 오버라이드로 제공한다. [Docker 다단계 빌드](https://docs.docker.com/build/building/multi-stage/) · [FastAPI 컨테이너 배포](https://fastapi.tiangolo.com/deployment/docker/) · [Docker Desktop GPU 지원](https://docs.docker.com/desktop/features/gpu/)
- 오프라인 묶음에는 `docker image save`로 만든 두 이미지의 아카이브와 모델팩을 포함한다. Docker·WSL 2가 준비된 PC에서 해시를 확인하고 `docker image load`로 읽은 다음 `pull_policy: never`로 실행한다. 모델팩은 버전 고정 GGUF 두 개와 `Modelfile`을 담는다. 설치 절차가 읽기 전용으로 마운트한 GGUF를 `ollama create`로 모델 볼륨에 등록하고, 등록된 모델 태그와 생성·임베딩 동작을 확인한다. 모델 등록 중 원본 GGUF와 모델 저장소 복사본이 함께 차지하는 디스크 공간도 계산한다. [이미지 저장](https://docs.docker.com/reference/cli/docker/image/save/) · [이미지 로드](https://docs.docker.com/reference/cli/docker/image/load/) · [Compose 서비스 설정](https://docs.docker.com/reference/compose-file/services/) · [Ollama 로컬 모델 가져오기](https://docs.ollama.com/import)
- 업데이트는 업무 작업을 정리하고 DB 스냅샷을 만든 다음, 같은 데이터 볼륨을 사용해 새 이미지로 컨테이너를 재생성한다. 기존 볼륨을 삭제하는 옵션은 실행·종료 스크립트에서 사용하지 않는다. 마이그레이션 실패, 이전 앱 이미지로 돌아가야 하는 경우, 다른 PC로 옮기는 경우에 각각 백업 복원을 검증한다. [Docker 볼륨 수명 주기](https://docs.docker.com/engine/storage/volumes/)

### 구현 순서와 인수 기준

| 단계 | 확인할 결과 |
| --- | --- |
| 0. 기술 검증 | Docker Desktop이 준비된 Windows 계정에서 `app`과 `ollama`를 실행한다. 브라우저 열기, 캠페인 화면 직접 접속·새로고침, API 호출, 모델팩 등록, 루프백 접근 제어, CPU 모델 생성·임베딩, PDF 좌표 일치와 한글 OCR을 재현한다. GPU PC를 사용할 수 있으면 동일 모델·문맥으로 시간과 메모리를 비교한다. |
| 1. 자료와 근거 | 텍스트·스캔·혼합 PDF, DOCX, PNG·JPEG, Markdown·TXT를 등록한다. 회전·잘림·표·같은 페이지 내 혼합을 검증한다. 원문 강조, 보정 뒤 재검색, 판본 전환, 일부 실패 재시도, 과거 인용 열기를 재현한다. |
| 2. 제작과 검수 | 가상 교재와 실제 로컬 모델 각각으로 보도자료 → 배너·앱푸시를 완주한다. 상충·누락 사실을 확인 질문으로 처리하고 길이·금칙어·필수 항목을 표시한다. 복사·다운로드·버전 복원을 검증한다. 생성 취소와 오류 이후 기존 편집본을 확인한다. |
| 3. 광고와 복구 | 같은 파일 재등록, 겹치는 기간, 수정분 적용, 누락·제로 분모, 통화·전환 정의가 다른 샘플로 집계를 대조한다. 브라우저 재시작, 컨테이너 재생성, 이미지 업데이트, 백업 내려받기와 새 PC 복원을 검증한다. |
| 4. 오프라인·외부 처리 | Docker·WSL 2가 준비된 PC에서 인터넷을 끊은 뒤 이미지 아카이브 로드와 모델팩 등록부터 브라우저를 통한 문서 처리·생성·내보내기까지 수행한다. 다른 장치와 다른 웹 출처의 접근이 차단되는지 확인한다. 외부 제공자 전달 테스트는 승인 후 가상 자료와 테스트 키로 하며 제한 자료와 로컬 모델 오류에서 외부 요청이 발생하지 않는지 검증한다. |

파일럿 합의용 초기 목표는 검색 정답 근거의 상위 5개 포함률 90% 이상, 정상 스캔의 주요 수치·단위 정확 일치율 95% 이상, 적용 가능한 출력에서 유효한 인용 위치 비율 100%로 둔다. 검증에 실패한 모델 요청 건수와 수정 필요 여부도 별도로 기록한다. 보급형 PC에서는 20페이지 혼합 PDF 처리 시간, 보도자료 첫 출력·완료 시간, 최대 RAM을 p50/p95로 기록한다. 실무 적합 시간은 담당자의 작업 기록과 대조해 결정한다. 파일럿에서는 초안 제작·내보내기 소요 시간, 수정 횟수, 정보 오류, 근거 재사용률과 성과 기반 후속 실험을 유사 캠페인끼리 비교한다.

### 팀형 확장 지점

브라우저 클라이언트와 업무 API는 유지하고, 팀 서버가 배정되면 로컬 세션을 사내 인증으로, 파일·SQLite 어댑터를 조직 저장소로, 모델 연결을 승인된 공용 모델로 확장한다. 개인 프로젝트에서 선택한 교재·판본·자료·초안만 이관하며 문서 버전과 근거 ID를 함께 보존한다. 이후 공동 편집·승인·동기화는 별도 권한 모델과 충돌 처리 기준으로 설계한다. 광고 API 수집과 예약 발행은 공식 연동 규격과 테스트 계정이 확보된 채널부터 추가한다.

### ChatGPT 로그인 연결

- OpenAI의 **Sign in with ChatGPT**는 신원 확인과 ChatGPT 플랜을 이용한 모델 호출 권한을 각각 제공한다. 공식 문서는 오픈소스 앱과 일부 비공개 클라이언트의 플랜 연동을 안내한다. 자격이 있는 Plus·Pro 사용자는 API 키를 발급하지 않고 접속할 수 있다. 이 사내 앱과 조직의 계정 자격은 실계정으로 확인해야 한다. [공식 시작 안내](https://developers.openai.com/siwc/quickstart)
- **설정 → 외부 GPT**에서 로그인과 연결 해제를 실행한다. 서버는 PKCE, 로그인 시작 세션과 일회용 쿠키, 서명과 nonce를 검증한 뒤 계정을 연결한다. 토큰을 원본·SQLite 백업과 분리해 보관하고 갱신 요청을 직렬화한다. 연결 계정의 모델을 선택하며, 미리보기 이후 모델이나 계정 연결이 바뀌면 새로 미리 봐야 한다. [로컬 앱 OAuth 흐름](https://developers.openai.com/siwc/token-sharing-open-source) · [계정별 모델과 호출](https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference)
- OAuth 호출은 `store: false`와 `stream: true`를 사용하고 `response.completed`의 결과만 적용한다. 시스템 지시는 `instructions`에 넣는다. 자료와 파생 문구의 현재 전송 권한을 확인하고 요청별 미리보기 동의를 받은 뒤 호출한다. 계정 연결은 ChatGPT 기존 대화의 읽기 권한을 부여하지 않는다. [프리뷰 제약](https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations) · [권한 범위](https://developers.openai.com/siwc/quickstart#understand-scopes)

### GPT 우선 대화와 ChatGPT 프로젝트 활용

GPT 사용이 승인되고 계정 또는 키와 모델이 준비되면 AI 초안과 새 캠페인 질문에서 GPT를 기본으로 표시한다. 상단과 캠페인의 **GPT 작업실**에서는 캠페인 자료 없이도 대화를 시작할 수 있다. 계정 자격과 현장 인수 상태는 [GPT 우선 업무 흐름 작업계획](education-marketing-ai-assistant-work-plan.md#gpt-우선-업무-흐름)에 기록한다.

| 실무자가 하려는 일 | 지원 방식 |
| --- | --- |
| 캠페인 등록 전이나 진행 중에 GPT와 대화 | 주 메뉴의 **GPT 작업실**에서 대화를 시작한다. 필요하면 캠페인을 연결하고 보낼 근거를 선택한다. 응답을 보면서 추가 질문을 하고, 선택한 답변을 캠페인 초안의 참고로 저장한다. |
| ChatGPT의 특정 프로젝트에서 원래 대화 이어가기 | 캠페인에 권한이 있는 프로젝트·대화의 주소를 저장하고 **ChatGPT에서 열기**로 이동한다. 로그인에 쓰는 OAuth 권한은 프로젝트 목록·기존 대화 조회나 ChatGPT 사이드바와의 동기화를 제공하지 않는다. 프로젝트 지시사항과 첨부를 그대로 사용해야 할 때는 원래 프로젝트에서 작업한다. [로그인 권한 범위](https://developers.openai.com/siwc/token-sharing-open-source) · [ChatGPT 프로젝트](https://help.openai.com/en/articles/10169521-projects-in-chatgpt) |
| 기존 대화 일부를 앱에서 참고 | 사용자가 내려받은 대화 JSON을 PC에서 열고 필요한 대화를 고른다. 프로젝트 소속을 확인할 수 있으면 필터를 제공하고, 그 정보가 없으면 제목·날짜·본문 검색과 캠페인 수동 지정을 제공한다. 자체 내보내기가 제한된 조직에서는 원본 링크와 필요한 발췌를 직접 등록하는 흐름을 제공한다. [ChatGPT 내보내기 안내](https://help.openai.com/en/articles/7260999-exporting-your-chatgpt-history-and-data) |

- 자유 대화는 기존 GPT 연결·계정별 모델 선택을 재사용하고, 정형 초안의 JSON 스키마 경로와 분리한다. 사용자가 포함한 최근 8개 메시지를 `input`에 담는다. 서버는 OpenAI 스트림을 줄 단위 JSON으로 브라우저에 중계하고, 완료 응답과 질문을 SQLite에 동시에 저장한다. 캠페인 연결은 선택 사항이다. [공식 모델 호출 흐름](https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference) · [대화 문맥 제약](https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations)
- 첫 질문은 캠페인 자료 없이도 작성할 수 있다. 이전 문답·가져온 대화·교재 발췌를 사용할 때는 포함 범위를 표시하고 기존 전송 허용 상태와 요청별 동의를 검증한다. GPT 응답을 초안에 반영할 때는 기존 근거 확인·수정·승인 절차를 거친다. 사용자 승인 뒤 선택한 자료만 보내며, 연결 실패나 한도 초과 시 모델 선택은 사용자에게 맡긴다.
- OCR·키워드 검색·확인된 사실 검수·템플릿 기반 요청서 기본안은 모델 호출 없이 실행한다. Ollama 임베딩을 사용할 수 없을 때는 키워드 검색을 제공한다. GPT 경로는 로컬 생성 모델 다운로드를 요구하지 않도록 직접 실행과 Docker를 함께 검증한다.
