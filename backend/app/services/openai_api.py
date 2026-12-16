import json
import re

import httpx

from app.config import Settings
from app.db.documents import Conflict

RESPONSES_URL = "https://api.openai.com/v1/responses"
MODEL_NAME = re.compile(r"gpt-[a-z0-9][a-z0-9.-]{0,100}")
API_KEY = re.compile(r"[A-Za-z0-9._-]{12,512}")


class OpenAIRequestError(RuntimeError):
    pass


class OpenAI:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
        self.settings = settings
        self.model = settings.openai_model
        self.transport = transport

    def _key(self) -> str | None:
        path = self.settings.openai_key_file
        if not path or not MODEL_NAME.fullmatch(self.model):
            return None
        try:
            resolved = path.resolve()
            if any(resolved.is_relative_to(directory.resolve()) for directory in (self.settings.data_dir, self.settings.static_dir)):
                return None
            with resolved.open(encoding="utf-8-sig") as secret:
                key = secret.read(513).strip()
            return key if API_KEY.fullmatch(key) else None
        except (OSError, ValueError, RuntimeError):
            return None

    def configured(self) -> bool:
        return self._key() is not None

    def payload(self, messages: list[dict], schema: dict) -> dict:
        return {
            "model": self.model, "input": messages, "store": False, "max_output_tokens": 1800,
            "text": {"format": {"type": "json_schema", "name": "marketing_proposal", "strict": True, "schema": schema}},
        }

    async def generate(self, payload: dict) -> tuple[dict, dict]:
        key = self._key()
        if key is None:
            raise Conflict("GPT 연결 설정을 확인해 주세요. 전송에 사용할 키 또는 모델이 준비되지 않았습니다.")
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(90, connect=10), trust_env=False,
                                         follow_redirects=False, transport=self.transport) as client:
                response = await client.post(RESPONSES_URL, headers={"Authorization": f"Bearer {key}"}, json=payload)
                response.raise_for_status()
        except httpx.HTTPStatusError as error:
            code = error.response.status_code
            if code in {401, 403}:
                raise OpenAIRequestError("GPT API 인증 또는 모델 사용 권한을 확인해 주세요.") from None
            if code == 429:
                raise OpenAIRequestError("GPT API 사용 한도에 도달했습니다. 프로젝트 한도와 결제 상태를 확인해 주세요.") from None
            raise OpenAIRequestError("GPT가 요청을 처리하지 못했습니다. 모델 설정과 서비스 상태를 확인해 주세요.") from None
        except httpx.HTTPError:
            raise OpenAIRequestError("GPT API에 연결하지 못했습니다. 인터넷 연결을 확인해 주세요.") from None

        result = response.json()
        if not isinstance(result, dict) or result.get("status") != "completed":
            raise ValueError("Incomplete external response")
        output = result.get("output")
        if not isinstance(output, list) or not all(isinstance(item, dict) for item in output):
            raise ValueError("Invalid external output")
        messages = [item for item in output if item.get("type") != "reasoning"]
        if len(messages) != 1 or messages[0].get("type") != "message" or messages[0].get("role") != "assistant":
            raise ValueError("Unexpected external response")
        content = messages[0].get("content")
        if not isinstance(content, list) or len(content) != 1 or not isinstance(content[0], dict) or content[0].get("type") != "output_text":
            raise ValueError("Refused or invalid external response")
        usage = result.get("usage") or {}
        if not isinstance(usage, dict):
            raise ValueError("Invalid external usage")
        return json.loads(content[0]["text"]), {key: usage.get(key) for key in ("input_tokens", "output_tokens")}
