# 교육 도서 마케팅 AI 업무 비서

Windows 개인 PC에서 브라우저로 여는 로컬 웹앱입니다. 교육 도서 마케팅 담당자가 교재 자료를 검토하고, 원문에 근거한 홍보 문구를 작성하는 작업실입니다. 광고 성과 자료가 있으면 캠페인에서 선택해 활용할 수 있습니다.

캠페인에 교재 자료를 올리면 요약과 핵심 단어가 나타납니다. 같은 자료로 보도자료 요청서, 보도자료, 15자·21자 배너를 제안받아 피드백으로 다시 다듬을 수 있습니다. **GPT 작업실**에서는 캠페인과 별개로 자유롭게 질문할 수 있습니다. [교재 마케팅 작업실 소개](marketing-ai-assistant-introduction.md)

**홈 → 일정 캘린더**에서 출시일, 자료 마감일, 문구 검토 예정일과 게시·내보내기 기록을 월별로 확인합니다. 날짜를 누르면 그날의 일정이 나타나고, 일정을 누르면 해당 캠페인이나 문구 검토 화면을 엽니다.

캠페인 목록, 문구 목록과 등록 자료 목록에서 항목을 삭제할 수 있습니다. 삭제한 항목은 **설정 → 휴지통**에서 복원합니다. 자료를 삭제하면 모든 버전이 근거 검색과 새 초안 작성에서 제외됩니다. 헤더의 **다크 모드** 버튼으로 어느 화면에서든 밝기 모드를 바꿀 수 있습니다.

## 시작하기

### 내 PC에서 바로 실행

Python 3.13 이상과 Node.js 22를 준비하고, Windows PowerShell에서 프로젝트 폴더로 이동해 실행합니다.

```powershell
cd D:\marketing-ai-assistant
python backend/run.py
```

macOS·Linux의 Bash에서는 프로젝트 폴더에서 `python3 backend/run.py`를 실행합니다. 첫 실행에서 `.env`가 없으면 `.env.example`을 복사하고, Python 가상환경 준비와 웹 화면 빌드를 진행합니다. 준비가 끝나면 기본 브라우저가 열립니다. **홈 → 예시 캠페인 열기**에서 Docker나 Ollama 없이 확인할 수 있습니다.

다시 실행할 때도 같은 명령을 쓰고, 종료는 실행 중인 터미널에서 `Ctrl+C`를 누릅니다. 화면 소스를 수정했다면 `python backend/run.py --build`로 다시 빌드합니다. 서버만 실행할 때는 `--no-browser`를 붙입니다.

### 실행 설정은 `.env`에서 변경

프로젝트 루트의 `.env`에서 아래 값을 바꾸고 앱을 다시 실행합니다. 직접 실행에서는 `.env` 설정이 같은 이름의 터미널 환경변수보다 우선합니다. 상대 경로는 프로젝트 폴더 기준입니다.

| 설정 | 기본값 | 용도 |
| --- | --- | --- |
| `APP_LOCAL_PORT` | `8766` | 직접 실행하는 브라우저 주소의 포트 |
| `APP_DATA_DIR` | `./tmp/local-demo-data` | 직접 실행할 때 SQLite와 자료를 저장하는 폴더 |
| `APP_STATIC_DIR` | `./frontend/dist` | 웹 화면 빌드 결과를 저장하는 폴더 |
| `APP_OLLAMA_URL` | `http://127.0.0.1:11434` | 직접 실행할 때 연결할 로컬 Ollama 주소 |
| `APP_GENERATION_MODEL`, `APP_EMBEDDING_MODEL` | [기본 모델 이름](#모델-파일과-비교-설정) | 두 실행 방식의 생성·임베딩 모델 |
| `APP_TESSERACT`, `APP_TESSDATA_DIR` | 시스템의 `tesseract`, 엔진 기본 데이터 경로 | 직접 실행에서 OCR 설치 위치를 지정할 때 사용 |
| `APP_PORT` | `8765` | Docker로 실행하는 브라우저 주소의 포트 |

직접 실행에서 만든 자료는 `APP_DATA_DIR`에, Docker에서 만든 자료는 Docker 작업 볼륨에 저장됩니다.

### Docker로 실행하는 경우

Docker Desktop을 실행하고 PowerShell에서 `docker version`을 입력합니다. `Server`에 Docker Engine 28 이상이 표시되면 아래 명령을 복사해 실행합니다. 저장소를 다른 폴더에 받았다면 첫 줄의 경로를 바꿉니다.

```powershell
cd D:\marketing-ai-assistant
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
.\scripts\start.ps1 -Build
```

빌드가 끝나면 기본 브라우저가 열립니다. 기본 주소는 `http://127.0.0.1:8765`이며, 실행 스크립트가 브라우저 연결까지 처리합니다. 첫 실행에서는 이미지와 패키지를 내려받습니다. **홈**이 보이면 아래 가상 교재를 바로 확인할 수 있습니다.

| 할 일 | 저장소 폴더에서 실행할 명령 |
| --- | --- |
| 다시 열기 또는 브라우저 연결 갱신 | `.\scripts\start.ps1` |
| 소스 변경을 반영해 다시 빌드 | `.\scripts\start.ps1 -Build` |
| GPT와 PC 자료 도구만 실행 | `.\scripts\start.ps1 -Build -GptOnly` |
| 컨테이너 상태 확인 | `docker compose ps` |
| 앱 종료 | `.\scripts\stop.ps1` |

종료 후에도 작업 데이터와 등록한 모델은 Docker 볼륨에 보관됩니다. `docker version`에서 `Access is denied`가 나오거나 `Server`를 읽지 못하면 [직접 실행](#내-pc에서-바로-실행)으로 진행할 수 있습니다.

### 작업 데이터 백업과 복원

**설정 → 백업·복원 → 작업 데이터 백업 내려받기**에서 ZIP을 저장합니다. ZIP에 캠페인, 자료와 원본, 사실표, 작성본·검토 기록, 광고 성과, 앱의 GPT 대화와 가져온 대화가 들어 있습니다.

다른 작업 공간으로 옮길 때는 같은 메뉴의 **백업 파일로 복원**을 열고 ZIP을 선택해 예약합니다. 앱을 종료하고 다시 실행하면 백업에 들어 있는 작업 공간으로 전환됩니다. 복원 전에는 대상 작업 공간의 ZIP도 내려받아 두세요. 복원이 끝나면 앱 실행 때 새로 열린 브라우저에서 캠페인과 작성본을 확인합니다.

### 인터넷 없이 Windows PC에 설치

배포 폴더를 받았다면 Docker Desktop을 시작하고 그 폴더의 PowerShell에서 아래 명령을 한 번 실행합니다. 이후에는 `.\scripts\start.ps1`으로 엽니다.

```powershell
.\scripts\install-offline.ps1
```

배포 폴더 만드는 법, 해시 확인, 필요한 공간과 업데이트·복구는 [Windows 오프라인 배포 안내](OFFLINE.md)에 있습니다.

### 가상 교재로 따라 하기

1. **홈 → 예시 캠페인 열기**를 누릅니다. **자료 등록·요약 → 교재 자료**에서 준비된 두 자료의 **근거로 사용**을 누릅니다.
2. **사실 확인**에서 `수록 문항 수`의 원문을 열고 편집부 자료에 따라 `120문항`을 선택합니다. 확인자와 선택 사유를 기록합니다.
3. **AI 제안·피드백**에서 만들 문구를 고릅니다. **가상 교재 데모**를 선택하고 **제안 입력 미리보기 → 이 입력으로 제안 요청**을 누릅니다. 예시 캠페인은 모델 설치 없이 따라 할 수 있습니다.
4. 제안을 적용하고 **직접 작성**에서 문구를 편집합니다. **검토·내보내기**에서 **검토 완료로 표시**를 누른 뒤 Word 파일을 내려받습니다. 홈의 **할 일**에서 배너나 앱푸시를 이어서 작성할 수 있습니다.
5. 광고 성과를 연습하려면 **캠페인 설정 → 광고 성과 켜기**를 누른 뒤 **광고 성과 → 파일 가져오기**에서 `advertising.csv`를 고릅니다. **성과 보기**에서 합계와 소재별 지표를 확인합니다. `advertising-duplicate.csv`·`advertising-cp949.csv`는 중복, `advertising-updated.csv`는 수정, `advertising.xlsx`의 `기간 집계` 시트는 겹침 확인에 씁니다. 소재별 표에서 **대체 문구 작성**을 눌러 원천 행과 비교 기간을 연결합니다.

### 캠페인 등록 없이 빠른 작업

1. **홈 → 빠른 작업**에서 문서 요약, 교재 정보 확인, 출간 홍보 묶음 또는 만들 문구를 고릅니다.
2. 참고자료 파일을 올립니다. **문서 요약·핵심 단어**는 AI 모델 연결 없이 표시되며, 요약 문장 아래의 출처를 열어 원문을 확인할 수 있습니다.
3. 문구를 만들 때는 같은 자료로 원하는 작업을 선택합니다. GPT에 보낼 발췌는 전송 전에 미리 볼 수 있습니다. 결과가 나오면 **결과 복사**, **Word 초안 다운로드**(요청서·보도자료) 또는 **피드백으로 다시 제안**을 누릅니다.
4. 새 자료로 시작하려면 **새 작업**을 누릅니다. 저장된 자료와 제안은 **빠른 작업 → 이전 작업**에서 다시 열 수 있습니다.

GPT로 **배너 15자**나 **배너 21자**를 만들면 한 번에 후보 3개를 요청합니다. 결과에서 문구를 골라 복사할 수 있습니다. 캠페인에서는 선택한 문구를 편집본에 적용할 수 있고, 피드백은 선택한 후보를 기준으로 작성합니다. 글자 수나 인용 근거를 확인할 수 없는 후보는 제외됩니다.

#### AI 작업 계획 미리보기

**빠른 작업 → AI 작업 계획**에서 자료를 올린 뒤 “보도자료 요청서와 21자 배너를 준비해 줘”라고 적거나 만들 결과를 고릅니다. **계획 미리보기**를 누르면 작업 순서, 핵심 발췌, 교재명·판본·출간일·문항 수에서 확인할 원문을 보여줍니다. 처리 중인 자료는 완료된 뒤 **계획 다시 보기**로 갱신합니다.

계획이 준비되면 **계획대로 초안 만들기**에서 추천 모델을 사용하거나 **실행 방식**을 바꿀 수 있습니다. **제안 입력 미리보기**를 열어 채널별 입력을 확인한 뒤 요청합니다. GPT로 진행하려면 확정 사실의 각 원문에 전송 권한이 있어야 하며, 미리보기에서 **동의하고 제안 요청**을 누르면 전송을 시작합니다. 모델이나 연결을 바꾼 경우에는 미리보기를 다시 만듭니다.

앱을 다시 열면 **빠른 작업 → AI 작업 계획 → 최근 실행 → 이어서 보기**에서 최근 실행과 결과를 확인할 수 있습니다. 배너만 실패했다면 **이 채널 다시 준비**로 배너의 입력을 다시 확인합니다. GPT 응답을 받기 전에 앱이 중단됐거나 채널을 취소했다면 화면에서 전송 단계에 도달했는지 확인하고 새 입력에 동의한 뒤 요청합니다. 이전 버전에서 만든 초안은 기존 **출간 홍보 묶음** 또는 **문구 편집·검토**에서 확인할 수 있습니다.

완료된 실행에서 요청서와 원하는 배너 후보를 내려받기 목록에 추가합니다. 문구를 편집해 **검토 완료**로 표시했다면 편집본도 목록에서 고를 수 있습니다. 확인 상자를 체크하고 **검토 전달 ZIP 내려받기**를 누르면 요청서 Word, 선택한 배너 TXT, 첨부 파일명과 확인 항목을 담은 검토 목록을 받습니다. 원문이나 확정 사실이 바뀌면 화면의 검토 안내를 따라 최신 자료를 확인합니다. **추천 후속 질문**을 누르면 질문을 미리 채운 화면이 열립니다.

#### 교재 정보부터 출간 홍보 묶음까지

1. 서지 엑셀과 교재 소개 자료를 올리고 **교재 정보 확인**을 엽니다. 교재명, 판본, 대상, 출간일, 구성, 문항 수의 후보를 비교합니다. 원문 링크에서 페이지나 셀을 확인하고 확인자와 선택 사유를 적어 쓸 값을 저장합니다.
2. **출간 홍보 묶음**에서 요청서와 배너 등 필요한 산출물을 고릅니다. 확정 사실과 해당 발췌가 함께 들어갑니다. **제안 입력 미리보기**에서 근거를 확인한 뒤 제안을 요청합니다.
3. 결과를 읽고 내려받을 요청서와 배너 후보를 고릅니다. 요청서에 넣을 부서·담당자, 보도 희망일, 첨부 이미지 파일명을 입력합니다. 부서와 담당자는 다음 작업의 기본값으로 저장할 수 있습니다. 비어 있는 항목은 Word에 ‘확인 필요’로 표시됩니다.
4. **선택한 결과 ZIP 내려받기**를 누르면 고른 Word와 문구 텍스트를 받을 수 있습니다. 첨부 이미지 파일은 요청서에 이름을 기재하고 별도로 전달합니다. 광고 성과 입력 없이 작업을 마칠 수 있으며, 필요하면 **이 작업을 캠페인으로 이어서 관리**합니다.

#### 자료가 바뀌거나 검토를 넘길 때

- **자료 추가 → 등록 위치**에서 기존 자료를 골라 새 버전을 올립니다. **교재 정보 확인** 또는 캠페인의 **사실 확인 → 자료 변경과 문구 영향**에서 이전 값과 새 값을 비교합니다. 새 버전을 적용하고 값을 확정하면 변경된 날짜나 문항 수가 들어간 문단과 배너를 골라 새 편집본에 저장할 수 있습니다.
- **제품군 기준과 승인 문구**에서 이번 교재의 시리즈를 지정합니다. 채널별 브랜드 표기, 금칙어와 선호 표현을 기록하고 **검토 완료**한 문구를 승인 문구 목록에 저장합니다. 다음 작업에서 같은 제품군을 선택하면 문구와 출처를 열어볼 수 있습니다. 예전 문구의 수치와 일정은 출처에서 대조한 뒤 이번 교재의 값으로 작성합니다.
- **공유 폴더에서 고르기**에서 PC로 열 수 있는 공유 드라이브나 동기화 폴더를 선택한 후 등록할 파일만 체크합니다. GPT를 사용할 때는 제안 미리보기에서 보낼 발췌를 별도로 확인합니다.
- 빠른 작업에서 요청서를 골라 **검토 전달 목록과 함께 내려받기**를 누릅니다. 요청서를 편집한 경우 **검토·내보내기 → 검토 전달 ZIP 내려받기**를 사용합니다. ZIP에는 요청서 Word, 선택한 문구, 별도 전달할 첨부 파일명과 확인 항목이 들어갑니다.

#### 인스타그램 게시물 만들기

1. **빠른 작업 → 인스타그램 게시물**에서 교재 상세 JPG 또는 PNG를 올립니다. 스캔이 끝나면 이미지 영역과 핵심 학습 주제를 바탕으로 카드 JPG, 게시글 본문, 해시태그를 자동 제안합니다. 같은 교재 이미지는 해상도가 높은 파일을 우선 사용합니다.
2. 미리보기에서 카드를 넘기고 **더 보기**로 전체 본문을 읽습니다. **카드 편집**에서 이미지 영역·문구·순서를 바꾸거나, Qwen 또는 GPT로 문구를 다듬을 수 있습니다. GPT에는 미리보기에서 동의한 텍스트와 요청만 전송합니다. 비교 카드에 수치를 표시하려면 **교재별 정보 확인**에서 해당 교재 원문과 대조합니다.
3. 미리보기 아래에서 **카드·본문·해시태그 ZIP**, **본문 복사**, **해시태그 복사**, **현재 카드 JPG** 중 필요한 버튼을 누릅니다. ZIP과 JPG를 내려받을 때 현재 편집본을 함께 저장합니다.

자동 제안은 자료에 맞춰 최대 4장으로 시작합니다. **카드 편집 → 카드 추가**를 눌러 게시물 하나에 최대 10장까지 만들 수 있습니다.

**카드 편집 → 배경 색상**에서 표지 색상에 맞추거나 파랑·보라·로즈·초록·샌드 중 하나를 선택할 수 있습니다. **미리보기 갱신**을 누르면 모든 카드에 적용됩니다. 기존에 저장한 게시물에 새 소재 구성을 적용하려면 **최신 스캔 제안으로 바꾸기**를 누릅니다. **카드 공통 표기**에서 시리즈명과 출판사 표기를 바꿀 수 있습니다.

카드를 펼치고 **글꼴과 디자인**에서 제목과 설명에 서로 다른 한글 글꼴과 색상을 지정할 수 있습니다. 앱 실행 환경에 설치된 한글 글꼴이 목록에 표시되며, 글꼴을 새로 설치하면 앱을 재시작해 목록을 갱신합니다. 카드별 배경색, 제목 굵기, 글자 크기, 왼쪽·가운데·오른쪽 정렬, 이미지 배치와 테두리도 조정할 수 있습니다. **배경 표현**에서 그라데이션이나 단색을 선택합니다. 긴 문구는 이미지에 맞게 자동으로 작아질 수 있습니다.

빠른 작업과 캠페인의 참고자료 등록 한도는 PDF 파일당 300MiB, 이미지·Word·Excel 파일당 128MiB, 텍스트 파일당 2MiB이며 한 번에 최대 400MiB입니다. PDF 200페이지, 이미지 2,000만 픽셀, Word·Excel 압축 해제 크기 192MiB 등 형식별 처리 한도도 적용됩니다.

### 캠페인에서 참고자료로 문구를 제안받고 다듬기

1. 신간 캠페인의 **자료 등록·요약 → 교재 자료**에 유관부서에서 받은 리플렛 PDF, 교재 앞부분 PDF, 서지 XLSX를 올립니다. 파일별 요약과 핵심 단어가 처리되는 순서대로 표시됩니다. 요약 문장의 원문 위치를 열 수 있습니다.
2. **이 자료로 AI 제안 받기**를 누르고 만들 문구와 사용할 발췌를 확인합니다. GPT 사용이 승인된 경우, 선택한 발췌의 전송을 허용하고 **제안 입력 미리보기 → 동의하고 제안 요청**을 누릅니다. 교재명·수치 등은 **사실 확인**에서 원문과 비교할 수 있습니다.
3. 문구가 생성되면 인용 근거를 확인합니다. 고칠 점이 있으면 `학습 효과보다 실전 문제 구성부터 소개해 주세요`처럼 입력하고 **피드백으로 다시 제안**을 누릅니다. 수정한 제안에도 전송 전 미리보기가 표시됩니다.
4. 사용할 제안에 **제안을 편집본에 적용 → 편집·검토·내보내기**를 누릅니다. 보도자료 요청서에는 요청 부서와 담당자, 보도 희망일, 이미지·첨부 사항을 채우고 검토를 마친 뒤 Word로 내려받습니다. **보도자료 요청서 작성**의 **원문으로 기본안 채우기**는 모델 없이도 사용할 수 있습니다.

보도자료 요청서는 사내 견본의 기사체를 사용합니다. 목표는 헤드라인 약 35~55자, 리드문 약 120~200자, 본문 약 600~850자와 3~6문단입니다. **AI 제안·피드백**에서 보도자료 요청서와 GPT를 선택하면 서지 엑셀의 책소개·출판사 리뷰 등 상세 설명이 담긴 발췌를 먼저 추천합니다. 제안에 실제 본문 글자 수와 문단 수가 표시됩니다. 마무리는 확인된 책임자 발언, 판매 안내나 향후 계획이 있는 경우 작성합니다. Word에는 상단 요청 정보 표와 헤드라인·리드문·본문·마무리 구획이 포함됩니다.

### Windows에서 실제 AI 모델 연결

Docker로 앱이 실행 중일 때 사용합니다. `models/`에 `Qwen3-0.6B-Q8_0.gguf`와 `Qwen3-Embedding-0.6B-Q8_0.gguf`를 넣고, 기본 `.env`의 모델 이름을 사용한다면 아래 두 줄을 실행합니다. 모델 파일의 배포처와 4B 비교 방법은 [모델 파일과 비교 설정](#모델-파일과-비교-설정)에 있습니다.

```powershell
.\scripts\import-models.ps1
docker compose exec -T app python -m app.cli probe-model --context 4096
```

문항 수 `120`과 임베딩 벡터 길이가 출력되면 연결을 확인한 것입니다. **설정 → AI 연결 → 연결 상태 확인**을 누른 뒤 문구의 **AI 초안**에서 **PC 로컬 모델**을 선택합니다.

### Docker 없이 Windows에서 실제 AI 모델 연결

[앱을 직접 실행](#내-pc에서-바로-실행)하고 Windows용 Ollama를 시작합니다. 앱은 `.env`의 `APP_OLLAMA_URL`에서 모델을 찾습니다. [Windows용 Ollama 안내](https://docs.ollama.com/windows)

`models/`에 기본 생성용·임베딩용 GGUF가 준비돼 있으면 저장소 폴더의 PowerShell에서 모델을 등록합니다. [모델 파일과 비교 설정](#모델-파일과-비교-설정) · [Ollama Modelfile 안내](https://docs.ollama.com/modelfile)

```powershell
ollama create marketing-qwen3:0.6b-q8-0 -f .\models\Modelfile.smoke
ollama create marketing-qwen3:embedding-0.6b-q8-0 -f .\models\Modelfile.embedding
ollama list
```

`ollama list`에 두 모델이 표시되면 **설정 → AI 연결 → 연결 상태 확인**을 누르고, 문구의 **AI 초안**에서 **PC 로컬 모델**을 선택합니다.

### GPT 작업실에서 대화하기

1. 아래 방법으로 GPT를 연결하고 **GPT 작업실 → 새 대화**를 엽니다. 캠페인을 함께 고르면 그 캠페인의 전송 허용 발췌를 선택할 수 있습니다.
2. 질문을 입력하고 **보낼 내용 미리보기 → 동의하고 GPT에 전송**을 누릅니다. 답변은 도착하는 대로 표시됩니다. 이전 문답을 사용할 때는 **최근 대화 포함**과 미리보기를 확인합니다.
3. 대화를 다시 열거나 **추천 후속 질문**을 눌러 이어갈 수 있습니다. 캠페인에 연결된 답변은 **이 답변을 문구에 추가**에서 기존 보도자료 요청서나 채널 문구에 덧붙일 수 있습니다.
4. 기존 ChatGPT 프로젝트는 **ChatGPT 프로젝트·대화 링크**에 주소를 저장해 원본을 엽니다. ChatGPT의 데이터 내보내기를 사용할 수 있다면 ZIP을 풀고 **ChatGPT 대화 가져오기**에서 `conversations.json` 또는 나뉜 대화 JSON을 선택합니다. 가져온 대화는 최근 문맥을 포함하기로 선택하고 전송 내용을 확인할 때 GPT 질문에 사용할 수 있습니다. [ChatGPT 데이터 내보내기](https://help.openai.com/en/articles/7260999-exporting-your-chatgpt-history-and-data)

직접 실행에서는 Ollama와 로컬 모델 설치 없이 GPT 대화, 원문 검색, 보도자료 요청서 기본안을 사용할 수 있습니다. Docker에서는 PowerShell의 `-GptOnly`나 아래 Bash의 `app` 서비스 실행을 사용합니다. Ollama의 임베딩 모델은 의미 검색에, 생성 모델은 **PC 로컬 모델**을 선택한 오프라인 작업에 사용합니다.

### 외부 GPT 연결

#### ChatGPT 계정으로 연결

1. 앱을 열고 **설정 → 외부 GPT → Continue with ChatGPT**를 누릅니다.
2. OpenAI 로그인 화면에서 계정과 워크스페이스를 고르고 앱의 ChatGPT 플랜 사용에 동의합니다.
3. 앱으로 돌아오면 계정에서 제공하는 모델을 선택합니다. 사내 외부 처리 승인을 확인한 뒤 **GPT 사용 허용**을 누릅니다.
4. 상단의 **GPT 작업실**에서 대화를 시작합니다. 캠페인의 **AI 초안**에서도 GPT를 사용할 수 있습니다. **추천 발췌의 GPT 전송 권한**에서 원문을 확인해 필요한 발췌를 허용하면 **원문 발췌 선택**에 표시됩니다.

로그인 방식은 `.env`에 GPT 모델명이나 키 파일 경로를 입력할 필요가 없습니다. 기존 앱 실행 명령을 사용하면 됩니다. 이 연결은 사용 자격이 있는 ChatGPT 계정 또는 워크스페이스에서 동작하며, 앱에서 사용한 요청은 해당 플랜으로 집계됩니다. **설정 → 외부 GPT → ChatGPT 연결 해제**에서 계정 연결을 끊을 수 있습니다. [OpenAI 시작 안내](https://developers.openai.com/siwc/quickstart) · [연결 설계](education-marketing-ai-assistant-design.md#chatgpt-로그인-연결)

#### OpenAI API 키로 연결

PC 로컬 모델만 쓸 때는 아래 두 항목을 비워 둡니다. 조직의 외부 처리 승인과 OpenAI API 키를 받았다면, 저장소 밖에 `openai-api-key.txt`를 만들고 발급받은 키만 한 줄로 저장합니다. [OpenAI API 키 발급 안내](https://developers.openai.com/api/docs/quickstart#create-and-export-an-api-key)

```dotenv
APP_OPENAI_MODEL=gpt-5.4-mini
APP_OPENAI_KEY_FILE=C:/Users/your-name/openai-api-key.txt
```

첫 줄은 API 모델 ID이고, 둘째 줄은 방금 만든 파일의 실제 경로입니다. Docker로 실행할 때는 `.\scripts\start.ps1 -OpenAI`를 사용합니다. **설정 → 외부 GPT**에서 연결을 켠 뒤 발췌·문구·메모의 전송을 허용하고, 요청 미리보기에서 보낼 내용을 확인합니다. [지원 모델](https://developers.openai.com/api/docs/models/gpt-5.4-mini) · [앱의 전송 범위](education-marketing-ai-assistant-ai-technology.md#t28-선택형-gpt-연결)

### macOS와 Linux의 Bash

macOS는 Docker Desktop, Linux는 Docker Engine과 Compose 플러그인을 준비합니다. `docker version`에서 서버가 표시되고 Engine 버전이 28 이상인지 확인합니다. 아래 명령은 두 운영체제에서 공통으로 사용합니다. [macOS Docker 설치](https://docs.docker.com/desktop/setup/install/mac-install/) · [Linux Compose 플러그인 설치](https://docs.docker.com/compose/install/linux/)

```bash
# 저장소 루트에서 최초 빌드·실행
test -f .env || cp .env.example .env
docker compose up -d --build --wait

# 실행된 주소와 일회용 브라우저 연결 토큰을 받습니다.
address=$(docker compose port app 8000)
ticket=$(docker compose exec -T app python -m app.cli browser-ticket)
url="http://${address}/#ticket=${ticket}"
```

```bash
# macOS 기본 브라우저 열기
open "$url"

# Linux 데스크톱 기본 브라우저 열기
xdg-open "$url"
```

둘 중 해당하는 명령만 실행합니다. GPT 작업실과 PC 자료 도구만 시작하려면 첫 Compose 명령 끝에 `app`을 붙여 `docker compose up -d --build --wait app`을 실행하고, 브라우저 열기 명령은 그대로 사용합니다. 브라우저가 자동으로 열리지 않으면 `printf '%s\n' "$url"`로 연결 주소를 표시한 뒤 같은 PC의 브라우저에 붙여넣습니다. 브라우저 연결이 만료되면 토큰 발급부터 다시 진행합니다. 재시작은 `docker compose up -d --wait`, 종료는 `docker compose stop`을 사용합니다. Windows Git Bash에서 컨테이너의 `/models`나 `/tmp`를 명령에 전달할 때는 `export MSYS_NO_PATHCONV=1`로 해당 경로를 유지합니다.

## 모델 파일과 비교 설정

Intel UHD Graphics 630이 있는 PC에서는 Docker Desktop의 Windows GPU 경로를 전제로 하지 않고 **CPU와 Qwen3 0.6B**로 설치와 생성 연결부터 확인합니다. 한국어 초안과 인용 품질을 비교할 때는 같은 샘플로 Qwen3.5 4B를 별도로 실행합니다. 두 모델 모두 생성용이며, 검색 문장의 의미를 비교하는 임베딩은 별도 모델을 사용합니다.

| 용도 | `models/` 아래 둘 GGUF | 등록 이름 |
| --- | --- | --- |
| 첫 실행·연결 시험 | `Qwen3-0.6B-Q8_0.gguf` | `marketing-qwen3:0.6b-q8-0` |
| 생성 품질 비교 | `Qwen3.5-4B-Q4_K_M.gguf` | `marketing-qwen3.5:4b-q4-k-m` |
| 의미 검색용 임베딩 | `Qwen3-Embedding-0.6B-Q8_0.gguf` | `marketing-qwen3:embedding-0.6b-q8-0` |

모델 파일은 프로젝트의 `models/` 폴더에 준비합니다. 기본 실행에서는 0.6B와 임베딩 파일을 사용합니다. 4B를 비교할 때는 파일을 준비하고 `.env`의 `APP_GENERATION_MODEL`을 표의 등록 이름으로 바꾼 뒤 컨테이너를 다시 실행합니다. 다운로드할 파일은 각 모델 배포처에서 확인할 수 있습니다. [Qwen3 0.6B GGUF](https://huggingface.co/Qwen/Qwen3-0.6B-GGUF) · [Qwen3.5 4B GGUF](https://huggingface.co/ggml-org/Qwen3.5-4B-GGUF) · [Qwen3 임베딩 GGUF](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B-GGUF) · [Windows Docker GPU 지원](https://docs.docker.com/desktop/features/gpu/)

Windows에서는 [실제 AI 모델 연결](#windows에서-실제-ai-모델-연결)의 등록 명령을 사용합니다. 4B 모델로 바꿀 때는 `.env` 수정 후 `.\scripts\start.ps1`으로 설정을 반영하고 모델 등록·확인 명령을 다시 실행합니다.

```bash
# macOS·Linux의 Bash에서 기본 모델 등록
docker compose exec -T ollama ollama create marketing-qwen3:0.6b-q8-0 -f /models/Modelfile.smoke
docker compose exec -T ollama ollama create marketing-qwen3:embedding-0.6b-q8-0 -f /models/Modelfile.embedding
docker compose exec -T app python -m app.cli probe-model --context 4096

# 4B 비교가 필요한 경우, .env의 APP_GENERATION_MODEL도 해당 이름으로 바꿉니다.
docker compose exec -T ollama ollama create marketing-qwen3.5:4b-q4-k-m -f /models/Modelfile.quality
docker compose up -d --wait
```

모델 등록 후 **설정 → AI 연결**에서 연결 상태를 확인합니다. 검증 명령은 가상 교재 문항 수의 구조화 응답, 임베딩 벡터 길이, 모델 로딩·교체 시간을 출력합니다. Ollama의 클라우드 기능은 꺼져 있고, 모델 등록은 PC에 준비한 GGUF를 사용합니다.

## 실행 구성

```mermaid
flowchart LR
    Browser[Windows 기본 브라우저] --> App[app · React 화면과 Python FastAPI]
    App --> Workspace[(작업 데이터 볼륨 · SQLite와 파일)]
    App --> Ollama[ollama · PC의 로컬 모델]
    Ollama --> Models[(모델 볼륨)]
```

`app`이 React 화면과 API를 `http://127.0.0.1:8765`에서 함께 제공합니다. `ollama`에는 Docker 내부에서만 접근합니다. 작업 데이터는 `marketing-ai-workspace`, 설치된 모델은 `marketing-ai-ollama` 볼륨에 남아 앱을 다시 실행해도 사용할 수 있습니다.

```text
backend/             Python API, SQLite 저장과 작업 상태, 문서 기술 검증
frontend/            React · TypeScript · Vite 브라우저 화면
docker/              React 빌드와 FastAPI 실행을 묶는 Dockerfile
scripts/             Windows 실행·종료, 모델 등록, 검증 샘플 생성
fixtures/            가상 교재·광고 샘플의 기대 결과
models/              Ollama 모델 등록 설정
docker-compose.yml   app · ollama 서비스와 데이터 볼륨
```

### 제품의 전체 업무 흐름

1. 교재와 판본을 구분해 캠페인을 만들고 PDF·DOCX·스캔 자료를 등록합니다.
2. 앱이 교재명, 대상 학년, 교육과정, 문항 수를 추출합니다. 담당자가 원문을 보며 사실을 확인합니다.
3. 확인한 사실로 보도자료 초안을 쓰고 배너·앱푸시 등 다음 채널 문구로 이어갑니다.
4. 길이와 사실 근거를 검수해 내보내고 실제 게시 결과를 기록합니다.
5. 광고 CSV·XLSX를 받은 경우 **캠페인 설정 → 광고 성과 켜기**에서 등록·비교 기능을 사용합니다. 새 캠페인은 기본 미사용이며, 자료 등록부터 문구 내보내기까지 광고 입력 없이 진행할 수 있습니다. 기능을 끈 뒤에는 **캠페인 설정 → 광고 성과 기록 보기**에서 기존 데이터를 조회합니다.

## 개발과 검증

개발에서는 `backend/`와 `frontend/`를 따로 실행할 수 있습니다. Python 3.13과 Node 22를 기준으로 구성합니다. 검증용 Python 의존성에는 샘플 DOCX·XLSX 생성 도구가 포함됩니다.

```powershell
# 저장소 루트에서 실행
py -3.13 -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -e '.\backend[local]'
& .\.venv\Scripts\python.exe scripts\generate-fixtures.py
& .\.venv\Scripts\python.exe -m unittest discover -s backend\tests -v

Push-Location frontend
npm ci
npm run build
Pop-Location
docker compose config -q
```

macOS·Linux에서는 아래 명령을 사용합니다. `KOREAN_FONT`에는 해당 PC에 설치된 한글 글꼴 파일의 실제 경로를 지정합니다.

```bash
# 저장소 루트에서 실행
python3.13 -m venv .venv
.venv/bin/python -m pip install -e './backend[local]'
KOREAN_FONT='/path/to/installed-korean-font.ttf'
.venv/bin/python scripts/generate-fixtures.py --font "$KOREAN_FONT"
.venv/bin/python -m unittest discover -s backend/tests -v

(cd frontend && npm ci && npm run build)
docker compose config -q
```

브라우저 화면 변경을 직접 실행에 반영할 때는 `python backend/run.py --build`를 사용합니다. Docker에서 빌드한 화면을 확인할 때는 해당 운영체제의 브라우저 연결 명령을 사용합니다.

가상 샘플은 `fixtures/generated/`에 생성합니다. 구판·신판과 편집부·영업부의 문항 수 차이, 한글·숫자 스캔, 회전·크롭 PDF 및 중복·수정 광고 파일을 포함합니다. [샘플 기대 결과](fixtures/expected.json)

```powershell
docker compose exec -T app python -m app.cli check-database
docker compose cp fixtures/generated app:/tmp/fixtures
docker compose exec -T app python -m app.cli probe-documents /tmp/fixtures --preview /tmp/pdf-alignment.png
New-Item -ItemType Directory -Force tmp | Out-Null
docker compose cp app:/tmp/pdf-alignment.png tmp/pdf-alignment.png
```

```bash
# macOS·Linux의 Bash에서 문서 검증
docker compose exec -T app python -m app.cli check-database
docker compose cp fixtures/generated app:/tmp/fixtures
docker compose exec -T app python -m app.cli probe-documents /tmp/fixtures --preview /tmp/pdf-alignment.png
mkdir -p tmp
docker compose cp app:/tmp/pdf-alignment.png tmp/pdf-alignment.png
```

문서 검증 결과에서 예측한 PDF 영역과 실제 표시 위치의 차이, OCR 인식 결과·좌표·신뢰도를 확인합니다. 최초 검증과 파일럿에서는 가상 자료로 실행 흐름을 확인한 뒤 승인된 실무 자료로 품질을 비교합니다.

### 문제가 생기면

| 화면이나 터미널에 나타나는 상태 | 확인할 항목 |
| --- | --- |
| Docker 서버에 연결할 수 없음 | Docker Desktop의 WSL 2 Linux 엔진과 현재 Windows 계정의 Docker 접근 권한을 확인합니다. 데모는 [Docker 없이 실행](#내-pc에서-바로-실행)할 수 있습니다. |
| `App image build failed` | 바로 위 `ERROR` 줄과 실패한 빌드 단계를 확인합니다. 빌드 출력만 다시 보려면 `docker compose --progress plain build app`을 실행합니다. |
| `Container startup failed` | 바로 위 Docker 오류, 컨테이너 상태와 로그를 확인합니다. 상태는 `docker compose ps -a`, 로그는 `docker compose logs --tail 30 app ollama`로 다시 볼 수 있습니다. |
| `marketing-ai-assistant-app-1 exited (1)` | `docker compose logs --tail 40 app`에서 웹앱이 시작 중 남긴 예외를 확인합니다. 저장소 폴더에서 바로 실행할 수 있습니다. |
| `port is already allocated` 또는 `address already in use` | `.env`의 `APP_PORT`를 사용 가능한 번호로 바꾸고 실행 스크립트를 다시 실행합니다. |
| 직접 실행 주소를 이미 사용 중 | 실행 중인 앱을 종료하거나 `.env`의 `APP_LOCAL_PORT`를 바꾼 뒤 다시 실행합니다. |
| 브라우저 연결 만료 | 직접 실행은 `Ctrl+C`로 종료 후 `python backend/run.py`를 다시 실행합니다. Docker는 `.\scripts\start.ps1`을 다시 실행합니다. |
| 모델 등록 필요 | GGUF 파일 이름과 위치, `.env`의 모델 이름을 확인하고 모델 등록 스크립트를 실행합니다. |
| Ollama에 연결할 수 없음 | `docker compose ps`와 `docker compose logs ollama`에서 로컬 엔진 상태를 확인합니다. |

## 관련 문서

- [제품 요구사항](education-marketing-ai-assistant-requirements.md)
- [기술 스택 및 설계](education-marketing-ai-assistant-design.md)
- [T01~T23에서 적용한 AI 기술](education-marketing-ai-assistant-ai-technology.md)
- [작업계획과 진행 현황](education-marketing-ai-assistant-work-plan.md)
- [T01~T05 검증 기록](fixtures/validation-t01-t05.md)
- [T06~T12 검증 기록](fixtures/validation-t06-t12.md)
- [T13~T20 검증 기록](fixtures/validation-t13-t20.md)
- [T21~T23 검증 기록](fixtures/validation-t21-t23.md)
- [T28 검증 기록](fixtures/validation-t28.md)
