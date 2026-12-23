# 교재 마케팅 작업실 OCR 및 MCP 검토

세로형 교재 이미지의 OCR 개선 실험과 당시 MCP 도입 후보를 기록한다. 구현과 후속 작업 상태는 [작업계획](../product/education-marketing-ai-assistant-work-plan.md#ocr-품질과-외부-도구-연동)에서 확인한다.

## OCR에서 확인한 문제와 개선 결과

기존에는 이미지의 긴 변을 3,000픽셀에 맞춘 뒤 모든 픽셀에 같은 명암 기준을 적용하고, 전체를 하나의 텍스트 블록으로 인식했다. 워드마스터 상세 이미지의 원본 폭 940픽셀은 OCR에 들어가기 전에 약 269픽셀로 줄었다. 교재 표지, 색 배경과 작은 표가 함께 있는 세로형 홍보 이미지에서는 이 과정에서 작은 글씨가 뭉개졌다.

세로형 이미지를 높이 1,200픽셀의 겹치는 구간으로 읽도록 개선했다. 세 견본에서 원래 가로 해상도를 보존하고, 회색조 입력과 흩어진 글을 찾는 Tesseract `PSM 11`을 사용했다. 구간 사이의 겹침은 원본 좌표로 대조해 같은 줄이 반복되는 것을 줄였다. [이미지 OCR 구현](../../backend/app/ingestion/pages.py) · [Tesseract 이미지 품질과 페이지 분할 설정](https://tesseract-ocr.github.io/tessdoc/ImproveQuality.html)

| 확인한 세로형 홍보 이미지 | 원본 크기 | 기존 OCR | 바뀐 OCR |
| --- | --- | --- | --- |
| 본 통합과학 수능실전 500제 | 700 × 8,899 | 2/6 | 5/6 |
| 워드마스터 중등 BASIC | 940 × 10,475 | 1/5 | 4/5 |
| 필 국어 어휘 중등 심화 | 940 × 11,320 | 0/5 | 3/5 |
| 합계 | 이미지 3개 | 3/16 | 12/16 |

눈으로 확인한 제목·교재명·수록 정보 등 16개 문구가 나오는지 비교했다. 공백과 구두점은 제외했으며, 모든 글자나 모든 페이지를 채점한 인식률은 아니다. 같은 개발 PC와 Tesseract에서 시험한 처리 시간은 기존 약 1.1~1.4초에서 분할 방식 약 4.9~7.4초로 늘었다. 앱의 문서 처리 경로에서도 세 이미지에 대해 같은 문구 검출 결과를 확인했다. 잡음으로 보이는 영역과 검토 필요 표시는 남아 있으므로 수치·단위·교재명은 원문을 연다. [겹침과 좌표 회귀 검증](../../backend/tests/test_long_image_ocr.py)

### PDF와 개별 실패는 유형에 따라 처리한다

- **텍스트가 포함된 PDF**. 앱은 글자를 먼저 추출하고, 필요한 이미지 영역만 OCR로 읽는다. 실무 샘플 PDF 6종의 첫 페이지 중 5개에서 블록을 얻었다. 나머지 한 쪽은 렌더링을 확인했을 때 의도된 공백 페이지였다. 이 점검에서는 보고된 실패 PDF를 재현하지 못했다. 검증한 A5 전단을 이미지로 변환해 비교했을 때는 기존 옵션과 다른 옵션 모두 확인 문구 9개를 찾았다. 이 결과로 PDF 전체의 인식률을 판단할 수는 없다. [PDF 처리 코드](../../backend/app/ingestion/pages.py)
- **스캔·복합 PDF**. 기존 OCR 렌더링 목표는 300dpi이며 큰 페이지는 픽셀·변 길이 제한을 적용한다. 스캔이 기울었거나 배경이 고르지 않으면 방향 보정과 적응형 이진화가 비교 대상이다. 실무 세로 이미지에서는 Sauvola 이진화가 회색조보다 문구를 더 잘 찾지 못했으므로, 문서 유형별 실패 사례에서 가설을 다시 검증한다. [Tesseract 개선 가이드](https://tesseract-ocr.github.io/tessdoc/ImproveQuality.html)
- **처리 실패**. 직접 실행에서 Tesseract 실행 파일이나 `kor`·`eng` 데이터 경로를 먼저 확인한다. `.env`의 `APP_TESSERACT`는 실행 파일, `APP_TESSDATA_DIR`는 언어 파일을 담은 폴더다. Docker는 이미지를 구성할 때 해당 언어 팩을 설치한다. 페이지 단위 작업의 제한 시간은 120초다. PDF에서 일부 이미지 영역에 시간이 오래 걸리면 페이지 전체의 텍스트를 잃을 수 있으므로, 원래 PDF 글자와 완료한 영역은 보존하고 실패 영역만 기록·재시도할 수 있도록 우선 보완한다. [직접 실행 설정](../../README.md#실행-설정은-env에서-변경) · [Docker OCR 패키지](../../docker/app.Dockerfile) · [작업 제한 시간](../../backend/app/services/ingestion.py)

Windows 직접 실행에서 다음 명령의 파일과 폴더 경로를 `.env`에 적은 값으로 맞추면 설치 상태를 확인할 수 있다.

```powershell
& 'C:/Program Files/Tesseract-OCR/tesseract.exe' --tessdata-dir 'C:/Program Files/Tesseract-OCR/tessdata' --list-langs
```

Docker에서는 앱을 실행한 뒤 `docker compose exec -T app tesseract --list-langs`를 사용할 수 있다. 개선은 새로 OCR을 수행하는 세로 이미지에 적용된다. 실패한 파일은 **남은 항목 재시도**로 실행한다. 처리 완료된 같은 파일을 다시 올리면 기존 파일로 판별되므로, 기존 근거와 보정본을 보존하며 새 버전을 만드는 **다시 읽기** 기능을 다음 작업으로 둔다.

### 인식률을 더 높일 후보

| 우선순위 | 후보 | 비교할 내용 |
| --- | --- | --- |
| 1 | Tesseract 유지, 문서 유형별 전처리 | 현재 이미지 개선을 바탕으로 PDF의 복합 페이지 실패를 분리한다. 저품질 영역에서만 방향 보정, 명암 보정, `PSM 3/6/11`, `tessdata_best`를 비교한다. [Tesseract 언어 모델](https://tesseract-ocr.github.io/tessdoc/Data-Files.html) |
| 2 | PaddleOCR 한국어 모델을 로컬 CPU에서 비교 | `korean_PP-OCRv5_mobile_rec`과 글자 영역 검출을 리플렛·표지·스캔 교재에 비교한다. 정확도가 오른 문서 유형만 선택적으로 처리하고, 모델 다운로드와 메모리 부담을 측정한다. [PaddleOCR 한국어 모델](https://huggingface.co/PaddlePaddle/korean_PP-OCRv5_mobile_rec) |
| 3 | 승인된 예외 자료의 클라우드 OCR 비교 | 한국어를 지원하는 Azure Document Intelligence Read/Layout와 NAVER CLOVA OCR을 후보로 둔다. 문서 전체 분류와 표 구조가 필요한지 확인하고, 사내에서 반출을 허용한 파일로만 비교한다. [Azure 한국어 지원](https://learn.microsoft.com/en-us/azure/ai-services/document-intelligence/language-support-ocr) · [CLOVA OCR 지원 환경](https://guide.ncloud-docs.com/docs/clovaocr-spec) |

현장 비교에서는 PDF의 페이지 유형과 실제 실패 이유를 분류한 뒤, 문서 원문에서 만든 정답과 한글 문자 오류율, **교재명·출간일·문항 수·단위의 정확 일치율**, 처리 실패 비율, 페이지당 시간과 메모리를 비교한다. OCR이 뽑은 숫자는 자동으로 사실 확정하지 않고 화면에서 원문 위치를 확인한 뒤 사용한다.

## 이 프로젝트에 적용할 MCP

MCP는 앱이 다른 서비스의 검색·조회 같은 기능을 일관된 방식으로 호출할 수 있게 하는 규격이다. 이 프로젝트에서 효과가 큰 지점은 OCR 엔진 교체보다 **이미 받은 자료를 캠페인에 옮기기**, **출시·검토 일정을 모으기**, **보고서 데이터를 가져오기**다. [MCP 구조](https://modelcontextprotocol.io/docs/learn/architecture)

| 적용 순서 | 후보 | 작업실에서 달라지는 일 |
| --- | --- | --- |
| 1 | 사내 공유 폴더. Google Workspace는 Drive MCP, Microsoft 365는 Work IQ MCP 또는 Graph | 편집부 폴더나 파일 링크에서 원하는 PDF·XLSX·이미지를 선택해 캠페인에 등록한다. 앱의 기존 원본 저장, 중복 검사, OCR, 사실 확인 단계가 이어진다. Google Drive MCP에는 파일 내용 조회 도구가 있다. Microsoft는 신규 MCP에 Work IQ를 안내하므로 사내 테넌트에서 사용 가능 범위를 확인하고, 폴더·파일 선택에 필요한 동작은 Graph로도 구성할 수 있다. [Drive 도구 목록](https://developers.google.com/workspace/guides/mcp-server-tools) · [Work IQ MCP 안내](https://learn.microsoft.com/en-us/microsoft-agent-365/tooling-servers-overview) · [Graph 폴더 조회](https://learn.microsoft.com/en-us/graph/api/driveitem-list-children?view=graph-rest-1.0) |
| 2 | Google Calendar MCP 또는 Outlook 일정 조회 | 캠페인의 출시·자료 마감·검토 일정 옆에, 사용자가 고른 캘린더의 관련 일정을 읽기 전용으로 표시한다. 고른 기간과 캘린더만 조회하고, 시간대·반복 일정·종일 일정·중복을 검증한다. [Google Calendar MCP](https://developers.google.com/workspace/guides/mcp-server-tools) · [Outlook 일정 조회 권한](https://learn.microsoft.com/en-us/exchange/sharing/manage-calendar-delegate-access) |
| 3 | Google Analytics MCP | 교재 상세 페이지의 유입, 가입·구매 등 등록된 주요 이벤트를 캠페인 결과와 함께 확인한다. 광고 클릭·비용·매체별 전환은 현재 광고 CSV·엑셀 집계와 연결하고, GA4 집계와 지표 정의를 맞춘다. [Google Analytics MCP](https://developers.google.com/analytics/devguides/MCP) |
| 후속 | 작업실의 읽기 전용 MCP 서버 | 다른 허용된 AI 앱에서 작업실의 캠페인 목록, 승인 근거 검색, 마감일, 검토한 산출물 조회가 필요할 때 기존 백엔드 조회 기능을 도구로 공개한다. 사용자와 캠페인 단위 접근 범위를 지정해 사내 파일럿으로 시작한다. [MCP 구조와 도구](https://modelcontextprotocol.io/docs/learn/architecture) |

자료 수집은 **사용자가 파일 선택 → FastAPI가 해당 서비스에서 파일 조회 → 로컬에 저장하고 OCR → 필요할 때 승인한 발췌로 GPT 요청** 순서가 적합하다. 파일 조회에 사용하는 조직 계정 권한과 GPT 전송 동의는 각각 받는다. 선택한 폴더와 목록·다운로드 등 필요한 도구만 백엔드에서 제공한다. [Google Workspace MCP 설정](https://developers.google.com/workspace/guides/configure-mcp-servers) · [Drive OAuth 권한](https://developers.google.com/workspace/drive/api/guides/api-specific-auth)

현재 앱의 **Sign in with ChatGPT**를 통한 플랜 호출은 OpenAI가 실행하는 MCP 도구나 커넥터를 지원하지 않는다. 따라서 초기 연동은 로컬 FastAPI가 선택한 파일과 일정을 가져오는 형태로 진행하고, 지금 사용하는 GPT 초안 호출과 결합한다. 별도의 OpenAI API 키 경로에서는 OpenAI의 원격 MCP 도구 호출을 쓸 수 있지만, 공급자에 데이터를 넘기는 흐름과 승인을 따로 설계해야 한다. ChatGPT 플러그인 디렉터리에 있는 앱을 설치하는 것과 이 로컬 웹앱에 MCP를 추가하는 것도 별개다. [ChatGPT 플랜 호출 제한](https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations) · [OpenAI API MCP 가이드](https://developers.openai.com/api/docs/guides/tools-connectors-mcp)
