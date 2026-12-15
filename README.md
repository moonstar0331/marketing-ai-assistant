# 교육 도서 마케팅 AI 업무 비서

Windows 개인 PC에서 브라우저로 여는 로컬 웹앱입니다. 교육 도서 마케팅 담당자가 교재 자료를 검토하고, 원문에 근거한 홍보 문구를 작성하고, 광고 성과를 다음 작업에 연결하는 것이 목표입니다.

현재 교재·판본·캠페인 관리, 자료 일괄 등록, OCR 보정과 근거 검색, 사실표 검토, 로컬 AI 초안 작성과 채널별 검수·내보내기를 사용할 수 있습니다. 개인 홈에서 출시·마감·검토 일정과 다음 업무를 확인합니다. 앞으로 진행할 광고 성과 분석은 [작업계획](education-marketing-ai-assistant-work-plan.md)에, 마케팅 업무 관점의 설명은 [교재 마케팅 작업실 소개](marketing-ai-assistant-introduction.md)에 정리했습니다.

## 제품의 전체 업무 흐름

1. 교재와 판본을 구분해 캠페인을 만들고 PDF·DOCX·스캔 자료를 등록합니다.
2. 앱이 교재명, 대상 학년, 교육과정, 문항 수를 추출합니다. 담당자가 원문을 보며 사실을 확인합니다.
3. 확인한 사실로 보도자료 초안을 쓰고 배너·앱푸시 등 다음 채널 문구로 이어갑니다.
4. 길이와 사실 근거를 검수해 내보내고 실제 게시 결과를 기록합니다.
5. 광고 CSV·XLSX를 가져와 성과를 비교하고 개선할 소재를 선택합니다. 이 단계는 T21~T23에서 구현할 예정입니다.

### 가상 교재로 따라 하기

1. **개인 홈**에서 **가상 교재 데모 열기**를 누른 뒤 준비된 두 자료를 **검색 승인**합니다.
2. **사실표**에서 `수록 문항 수`의 두 원문을 열고 가상의 편집부 자료에 따라 `120문항`을 선택합니다. 확인자와 선택 사유를 기록합니다.
3. **산출물**에서 보도자료를 만든 뒤 **AI 초안 제안**의 입력 미리보기를 확인하고, **이 입력으로 실행**을 누릅니다. 데모는 설치된 생성 모델 없이 체험할 수 있습니다. Ollama 모델을 등록한 뒤에는 같은 화면에서 **PC 로컬 모델**을 선택할 수 있습니다.
4. 제안과 현재 편집본을 비교하고 적용합니다. 편집·검수 후 **검토 완료**를 저장하고 Word 파일을 다운로드합니다. 개인 홈의 다음 업무에서 15자 배너나 앱푸시를 이어서 작성할 수 있습니다.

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

## 시작하기

### Windows PowerShell

Docker Desktop을 WSL 2 백엔드로 실행할 수 있는 Windows PC가 필요합니다. 사내 PC에서 Docker 실행 권한과 사용 조건을 확인하고 Docker Desktop이 실행 중인지 확인합니다. `docker version`의 서버 항목에서 Docker Engine 28 이상을 확인할 수 있습니다. 기본 검증 브라우저는 Edge입니다.

저장소 루트에서 최초 소스 빌드와 실행을 진행합니다.

```powershell
Copy-Item .env.example .env
.\scripts\start.ps1 -Build
```

이미지를 다시 빌드할 필요가 없으면 `.\scripts\start.ps1`을 실행합니다. 스크립트가 올바른 로컬 포트로 브라우저를 열고 짧은 수명의 연결 토큰을 교환합니다. 포트가 겹치면 `.env`의 `APP_PORT` 값을 바꿔 다시 실행합니다. 종료할 때는 `.\scripts\stop.ps1`을 사용합니다. 이 스크립트는 컨테이너를 중지하고 작업 데이터와 모델을 보존합니다.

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

둘 중 해당하는 명령만 실행합니다. 데스크톱 실행 명령이 없는 환경에서는 같은 PC의 브라우저에 주소를 직접 열 수 있습니다. 브라우저 연결이 만료되면 토큰 발급 명령을 다시 실행합니다. 재시작은 `docker compose up -d --wait`, 종료는 `docker compose stop`을 사용합니다. Windows Git Bash에서 컨테이너의 `/models`나 `/tmp`를 명령에 전달할 때는 `export MSYS_NO_PATHCONV=1`로 해당 경로를 유지합니다.

### 첫 테스트 PC의 모델 선택

Intel UHD Graphics 630이 있는 PC에서는 Docker Desktop의 Windows GPU 경로를 전제로 하지 않고 **CPU와 Qwen3 0.6B**로 설치와 생성 연결부터 확인합니다. 한국어 초안과 인용 품질을 비교할 때는 같은 샘플로 Qwen3.5 4B를 별도로 실행합니다. 두 모델 모두 생성용이며, 검색 문장의 의미를 비교하는 임베딩은 별도 모델을 사용합니다.

| 용도 | `models/` 아래 둘 GGUF | 등록 이름 |
| --- | --- | --- |
| 첫 실행·연결 시험 | `Qwen3-0.6B-Q8_0.gguf` | `marketing-qwen3:0.6b-q8-0` |
| 생성 품질 비교 | `Qwen3.5-4B-Q4_K_M.gguf` | `marketing-qwen3.5:4b-q4-k-m` |
| 의미 검색용 임베딩 | `Qwen3-Embedding-0.6B-Q8_0.gguf` | `marketing-qwen3:embedding-0.6b-q8-0` |

모델 파일은 프로젝트의 `models/` 폴더에 준비합니다. 기본 실행에서는 0.6B와 임베딩 파일을 사용합니다. 4B를 비교할 때는 파일을 준비하고 `.env`의 `APP_GENERATION_MODEL`을 표의 등록 이름으로 바꾼 뒤 컨테이너를 다시 실행합니다. 다운로드할 파일은 각 모델 배포처에서 확인할 수 있습니다. [Qwen3 0.6B GGUF](https://huggingface.co/Qwen/Qwen3-0.6B-GGUF) · [Qwen3.5 4B GGUF](https://huggingface.co/ggml-org/Qwen3.5-4B-GGUF) · [Qwen3 임베딩 GGUF](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B-GGUF) · [Windows Docker GPU 지원](https://docs.docker.com/desktop/features/gpu/)

```powershell
.\scripts\import-models.ps1
docker compose exec -T app python -m app.cli probe-model --context 4096
```

```bash
# macOS·Linux의 Bash에서 기본 모델 등록
docker compose exec -T ollama ollama create marketing-qwen3:0.6b-q8-0 -f /models/Modelfile.smoke
docker compose exec -T ollama ollama create marketing-qwen3:embedding-0.6b-q8-0 -f /models/Modelfile.embedding
docker compose exec -T app python -m app.cli probe-model --context 4096

# 4B 비교가 필요한 경우, .env의 APP_GENERATION_MODEL도 해당 이름으로 바꿉니다.
docker compose exec -T ollama ollama create marketing-qwen3.5:4b-q4-k-m -f /models/Modelfile.quality
docker compose up -d --wait
```

모델 등록 후 브라우저의 **상태 새로고침** 버튼을 누르면 연결 상태가 바뀝니다. 검증 명령은 가상 교재 문항 수의 구조화 응답, 임베딩 벡터 길이, 모델 로딩·교체 시간을 출력합니다. Ollama의 클라우드 기능은 꺼져 있고, 모델 등록은 PC에 준비한 GGUF를 사용합니다.

## 개발과 검증

개발에서는 `backend/`와 `frontend/`를 따로 실행할 수 있습니다. Python 3.13과 Node 22를 기준으로 구성합니다. 검증용 Python 의존성에는 샘플 DOCX·XLSX 생성 도구가 포함됩니다.

```powershell
# 저장소 루트에서 실행
py -3.13 -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -e '.\backend[fixtures]'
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
.venv/bin/python -m pip install -e './backend[fixtures]'
KOREAN_FONT='/path/to/installed-korean-font.ttf'
.venv/bin/python scripts/generate-fixtures.py --font "$KOREAN_FONT"
.venv/bin/python -m unittest discover -s backend/tests -v

(cd frontend && npm ci && npm run build)
docker compose config -q
```

Vite 개발 서버를 사용할 때 브라우저 주소는 `http://127.0.0.1:5173`입니다. 이 주소에 맞게 백엔드의 `APP_ORIGIN`을 설정하면 Vite가 같은 출처의 `/api` 요청을 FastAPI에 전달합니다. Docker로 빌드한 화면을 확인할 때는 해당 운영체제의 브라우저 연결 명령을 사용합니다.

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
| Docker 서버에 연결할 수 없음 | Docker Desktop의 Linux 컨테이너 엔진과 현재 Windows 계정의 Docker 접근 권한을 확인합니다. |
| 주소를 이미 사용 중 | `.env`의 `APP_PORT`를 바꾸고 실행 스크립트를 다시 실행합니다. |
| 브라우저 연결 만료 | Windows 실행 스크립트를 다시 실행해 새 로컬 세션으로 연결합니다. |
| 모델 등록 필요 | GGUF 파일 이름과 위치, `.env`의 모델 이름을 확인하고 모델 등록 스크립트를 실행합니다. |
| Ollama에 연결할 수 없음 | `docker compose ps`와 `docker compose logs ollama`에서 로컬 엔진 상태를 확인합니다. |

## 관련 문서

- [제품 요구사항](education-marketing-ai-assistant-requirements.md)
- [기술 스택 및 설계](education-marketing-ai-assistant-design.md)
- [T01~T20에서 적용한 AI 기술](education-marketing-ai-assistant-ai-technology.md)
- [작업계획과 진행 현황](education-marketing-ai-assistant-work-plan.md)
- [T01~T05 검증 기록](fixtures/validation-t01-t05.md)
- [T06~T12 검증 기록](fixtures/validation-t06-t12.md)
- [T13~T20 검증 기록](fixtures/validation-t13-t20.md)
