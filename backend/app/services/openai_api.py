import asyncio
import hmac
import json
import re
import secrets
from contextlib import aclosing, asynccontextmanager

import httpx

from app.config import Settings
from app.db.documents import Conflict
from app.services.chatgpt_signin import ChatGPTSignIn

RESPONSES_URL = "https://api.openai.com/v1/responses"
MODEL_NAME = re.compile(r"gpt-[a-z0-9][a-z0-9.-]{0,100}")
API_KEY = re.compile(r"[A-Za-z0-9._-]{12,512}")


class OpenAIRequestError(RuntimeError):
    pass


class OpenAI:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
        self.settings = settings
        self.transport = transport
        self.chatgpt = ChatGPTSignIn(settings.origin, settings.data_dir, transport)
        self._connection_secret = secrets.token_bytes(32)

    @property
    def model(self) -> str:
        profile = self.chatgpt.active()
        return profile["model"] if profile else self.settings.openai_model

    @property
    def binding(self) -> str:
        profile = self.chatgpt.active()
        return f"chatgpt:{profile['connection']}" if profile else "api_key"

    def _key(self) -> str | None:
        path = self.settings.openai_key_file
        if not path or not MODEL_NAME.fullmatch(self.settings.openai_model):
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
        if profile := self.chatgpt.active():
            return bool(profile["model"] and profile["credentials"])
        return self._key() is not None

    def api_key_revision(self, credential: str | None = None) -> str | None:
        key = credential if credential is not None else self._key()
        return hmac.digest(self._connection_secret, key.encode(), "sha256").hex() if key else None

    def payload(self, messages: list[dict], schema: dict, model: str, binding: str, *, output_limit: int = 1800) -> dict:
        text = {"format": {"type": "json_schema", "name": "marketing_proposal", "strict": True, "schema": schema}}
        if binding.startswith("chatgpt:"):
            return {"model": model, "instructions": messages[0]["content"], "input": messages[1:],
                    "store": False, "stream": True, "text": text}
        return {
            "model": model, "input": messages, "store": False, "max_output_tokens": output_limit, "text": text,
        }

    async def authorization(self, binding: str, model: str) -> str:
        if binding != self.binding or model != self.model:
            raise Conflict("GPT 연결 계정 또는 모델이 변경되었습니다. 요청을 다시 미리 봐 주세요.")
        if binding.startswith("chatgpt:"):
            return await self.chatgpt.access_token(binding.partition(":")[2], model)
        key = self._key()
        if key is None:
            raise Conflict("GPT 연결 설정을 확인해 주세요. 전송에 사용할 키 또는 모델이 준비되지 않았습니다.")
        return key

    @asynccontextmanager
    async def _request(self, payload: dict, key: str):
        try:
            async with asyncio.timeout(120), httpx.AsyncClient(timeout=httpx.Timeout(90, connect=10), trust_env=False,
                                         follow_redirects=False, transport=self.transport) as client:
                headers = {"Authorization": f"Bearer {key}"}
                async with client.stream("POST", RESPONSES_URL, headers=headers, json=payload) as response:
                    response.raise_for_status()
                    yield response
        except httpx.HTTPStatusError as error:
            code = error.response.status_code
            if code in {401, 403}:
                if "max_output_tokens" not in payload:
                    raise OpenAIRequestError("ChatGPT 연결 또는 이 계정의 모델 사용 권한을 확인해 주세요.") from None
                raise OpenAIRequestError("GPT API 인증 또는 모델 사용 권한을 확인해 주세요.") from None
            if code == 429:
                if "max_output_tokens" not in payload:
                    raise OpenAIRequestError("ChatGPT 플랜의 사용 한도를 확인해 주세요.") from None
                raise OpenAIRequestError("GPT API 사용 한도에 도달했습니다. 프로젝트 한도와 결제 상태를 확인해 주세요.") from None
            raise OpenAIRequestError("GPT가 요청을 처리하지 못했습니다. 모델 설정과 서비스 상태를 확인해 주세요.") from None
        except (httpx.HTTPError, TimeoutError):
            raise OpenAIRequestError("GPT API에 연결하지 못했습니다. 인터넷 연결을 확인해 주세요.") from None

    async def generate(self, payload: dict, key: str) -> tuple[dict, dict]:
        async with self._request(payload, key) as response:
            if payload.get("stream"):
                async with aclosing(_response_events(response)) as events:
                    async for kind, value in events:
                        if kind == "completed":
                            result = value
                            break
            else:
                result = json.loads(await response.aread())
        content, usage, _ = _response_text(result)
        return json.loads(content), usage

    async def chat(self, payload: dict, key: str):
        async with self._request(payload, key) as response:
            async with aclosing(_response_events(response)) as events:
                async for kind, value in events:
                    if kind == "completed":
                        answer, _, phase = _response_text(value, structured=False)
                        yield kind, (answer, phase)
                    else:
                        yield kind, value


def _response_text(result: dict, *, structured: bool = True) -> tuple[str, dict, str | None]:
    if not isinstance(result, dict) or result.get("status") != "completed":
        raise ValueError("Incomplete external response")
    output = result.get("output")
    if not isinstance(output, list) or not all(isinstance(item, dict) for item in output):
        raise ValueError("Invalid external output")
    messages = [item for item in output if item.get("type") != "reasoning" and item.get("phase") != "commentary"]
    if not messages or (structured and len(messages) != 1) or any(
            item.get("type") != "message" or item.get("role") != "assistant" for item in messages):
        raise ValueError("Unexpected external response")
    final = [item for item in messages if item.get("phase") == "final_answer"]
    texts = []
    for message in final or messages:
        content = message.get("content")
        if not isinstance(content, list) or not content or (structured and len(content) != 1):
            raise ValueError("Invalid external response content")
        for part in content:
            if not isinstance(part, dict) or part.get("type") != "output_text" or not isinstance(part.get("text"), str):
                raise ValueError("Refused or invalid external response")
            texts.append(part["text"])
    usage = result.get("usage") or {}
    if not isinstance(usage, dict):
        raise ValueError("Invalid external usage")
    return "\n\n".join(texts), {key: usage.get(key) for key in ("input_tokens", "output_tokens")}, "final_answer" if final else None


async def _response_events(response: httpx.Response):
    data, length = [], 0
    commentary = set()
    async for line in response.aiter_lines():
        length += len(line)
        if length > 1_048_576:
            raise OpenAIRequestError("ChatGPT 응답의 분량이 너무 큽니다.")
        if line.startswith("data:"):
            data.append(line[5:].lstrip())
        elif not line and data:
            raw = "\n".join(data)
            data.clear()
            if raw == "[DONE]":
                break
            event = json.loads(raw)
            if not isinstance(event, dict):
                raise ValueError("Invalid streaming event")
            if event["type"] == "response.completed":
                yield "completed", event["response"]
                return
            if event["type"] == "response.output_item.added" and (event.get("item") or {}).get("phase") == "commentary":
                commentary.add(event.get("output_index"))
            if (event["type"] == "response.output_text.delta" and isinstance(event.get("delta"), str)
                    and event.get("output_index") not in commentary):
                yield "delta", event["delta"]
            if event["type"] in {"response.failed", "response.incomplete", "error"}:
                issue = (event.get("response", {}).get("error") or {}).get("code") or event.get("code", "")
                if isinstance(issue, str) and issue.startswith("subscription_sharing_usage_"):
                    raise OpenAIRequestError("ChatGPT 플랜의 사용 가능 여부와 한도를 확인해 주세요.")
                break
    raise OpenAIRequestError("ChatGPT 응답이 완료되기 전에 연결이 끝났습니다.")
