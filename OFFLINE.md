# Windows 오프라인 배포와 복구

배포 폴더 한 개에 Linux x64 앱·Ollama 이미지, CPU용 Qwen 생성·임베딩 모델, 실행 스크립트와 파일 검증 목록을 담습니다. 받는 PC에는 WSL 2를 사용하는 Docker Desktop과 Docker Engine 28 이상을 준비합니다. 처음 받기 전에 [Docker Desktop Windows 설치 조건](https://docs.docker.com/desktop/setup/install/windows-install/)과 [조직의 Docker Desktop 사용 조건](https://docs.docker.com/subscription/desktop-license/)을 확인합니다.

## 배포 담당자

인터넷과 Docker 엔진을 사용할 수 있는 PC에서 저장소 루트의 PowerShell을 열고 실행합니다.

```powershell
.\scripts\package-offline.ps1 -Version 0.2.0
```

`models/`에 공식 [생성용 GGUF](https://huggingface.co/Qwen/Qwen3-0.6B-GGUF/blob/main/Qwen3-0.6B-Q8_0.gguf)와 [임베딩용 GGUF](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B-GGUF/blob/main/Qwen3-Embedding-0.6B-Q8_0.gguf)를 준비합니다. 스크립트가 두 모델의 원본 SHA-256을 대조하고 앱 이미지와 Ollama 0.40.21 이미지를 `images.tar`에 저장합니다. `release.json`에는 플랫폼, 이미지 ID·크기, 파일별 크기·SHA-256이 들어갑니다. 완성된 `tmp/release/marketing-ai-assistant-0.2.0` 폴더를 전달하고 `release.json`의 SHA-256을 별도로 공유합니다. 새 빌드에는 새 버전을 사용합니다. [Docker 이미지 저장](https://docs.docker.com/reference/cli/docker/image/save/)

배포 폴더의 크기에 Docker가 이미지 레이어를 풀 공간, 모델 등록 시 볼륨에 복사하는 약 1.2 GiB, 작업 데이터, 생성하려는 ZIP 백업 용량을 더해 여유 공간을 잡습니다. 백업을 복원할 때는 업로드한 ZIP과 검증용 임시 데이터가 함께 저장됩니다. 기본 생성 모델은 Qwen3 0.6B, 문맥은 4,096 토큰입니다. Ollama는 CPU 기본 구성에서 한 번에 모델 하나를 메모리에 올립니다.

## 받는 PC에서 설치와 실행

배포 폴더를 복사하고 Docker Desktop을 시작한 뒤, 배포 폴더에서 아래 명령을 실행합니다. 배포 담당자가 알려 준 값과 비교한 후 설치합니다.

```powershell
Get-FileHash .\release.json -Algorithm SHA256
.\scripts\install-offline.ps1
```

설치가 배포 파일을 검증하고, 로컬 이미지 두 개를 로드하고, 모델 등록과 생성·임베딩 점검을 마친 뒤 브라우저를 엽니다. 오프라인 Compose 설정은 `pull_policy: never`를 두 서비스에 적용합니다. 이후에는 `.\scripts\start.ps1`로 열고 `.\scripts\stop.ps1`로 종료합니다. 실행 파일 검증만 하려면 `.\scripts\install-offline.ps1 -VerifyOnly`를 사용합니다. [Docker 이미지 로드](https://docs.docker.com/reference/cli/docker/image/load/) · [Compose 서비스 설정](https://docs.docker.com/reference/compose-file/services/)

브라우저 연결이나 포트에 문제가 생기면 `docker compose ps -a`와 `docker compose logs --tail 40 app ollama`를 확인합니다. 포트가 이미 사용 중이면 배포 폴더의 `.env`에서 `APP_PORT`를 변경합니다. 별도의 시험 작업 공간이 필요하면 설치 전에 `APP_WORKSPACE_VOLUME`을 다른 이름으로 지정합니다.

## 업데이트와 복구

1. 기존 앱에서 작업 데이터 ZIP을 저장합니다. 현재 화면에서는 **설정 → 백업·복원 → 작업 데이터 백업 내려받기**를 사용합니다.
2. 기존 폴더에서 `.\scripts\stop.ps1`을 실행합니다. 새 배포 폴더의 `.env`에서 기존 포트와 작업 볼륨 이름을 사용하고 설치합니다. 새 스키마가 필요하면 앱은 볼륨에서 이전 DB를 스냅샷으로 보관한 뒤 별도 복사본을 마이그레이션합니다.
3. 새 PC·시험 볼륨에서는 **백업 파일로 복원**을 열어 ZIP을 선택하고 예약합니다. **종료 → 실행**으로 새 브라우저 세션을 열어 캠페인, 광고 성과, 출처 파일과 작성본을 확인합니다.
4. 업데이트된 앱을 되돌려야 하면 현재 작업의 ZIP도 먼저 저장합니다. 현재 앱을 종료하고 아래 명령으로 볼륨에 보관된 직전 DB를 복원합니다. 그 뒤 이전 배포 폴더에서 해당 버전을 실행합니다. 현재 DB는 `/data/.maintenance/before-rollback.sqlite3`에 별도로 보관됩니다.

```powershell
docker compose -f docker-compose.yml -f docker/compose.offline.yml run --rm --no-deps --no-build app python -m app.cli restore-previous
```

위 롤백 명령은 현재 배포의 앱 이미지가 이미 로드되어 있어야 합니다. 배포 폴더의 `.env`에 있는 `APP_IMAGE`를 `release.json`의 앱 태그와 일치시켜 실행합니다.

## 배포 고지

Qwen 생성·임베딩 모델은 각각 원 배포자가 표시한 Apache-2.0을 따릅니다. Ollama 소스와 해당 이미지의 사용 조건 및 포함된 구성요소 고지를 확인합니다. 묶음의 `licenses/`에는 Qwen에 적용되는 Apache-2.0과 해당 Ollama 릴리스의 라이선스 텍스트가 들어갑니다. 앱 이미지에는 Python, Debian 패키지, Tesseract와 Python·JavaScript 의존성이 포함되며 재배포 담당자가 조직의 배포 범위를 검토합니다. [Qwen 생성 모델](https://huggingface.co/Qwen/Qwen3-0.6B-GGUF) · [Qwen 임베딩 모델](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B-GGUF) · [Ollama 릴리스 라이선스](https://github.com/ollama/ollama/blob/v0.40.21/LICENSE)
