import json
import math
import time

import httpx

from app.config import Settings


class Ollama:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def status(self) -> dict:
        configured = [self.settings.generation_model, self.settings.embedding_model]
        try:
            async with httpx.AsyncClient(base_url=self.settings.ollama_url, timeout=3, trust_env=False) as client:
                response = await client.get("/api/tags")
                response.raise_for_status()
                installed = {model["name"] for model in response.json()["models"]}
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return {"state": "unavailable", "models": configured, "missing": []}
        missing = [model for model in configured if model not in installed]
        return {"state": "models_missing" if missing else "ready", "models": configured, "missing": missing}

    async def embed(self, passages: list[str]) -> list[list[float]]:
        async with httpx.AsyncClient(base_url=self.settings.ollama_url, timeout=45, trust_env=False) as client:
            response = await client.post(
                "/api/embed", json={"model": self.settings.embedding_model, "input": passages, "truncate": False},
            )
            response.raise_for_status()
            vectors = response.json()["embeddings"]
        if len(vectors) != len(passages) or any(not vector or not all(math.isfinite(value) for value in vector) for vector in vectors):
            raise ValueError("Invalid embedding response")
        return vectors

    async def generate(self, messages: list[dict], schema: dict) -> tuple[dict, dict]:
        fields = schema.get("properties", {}).get("fields", {}).get("properties", {})
        long_post = "hashtags" in fields and "title5" in fields
        options = {"num_ctx": 6144 if long_post else 4096, "num_predict": 2400 if long_post else 1000, "temperature": 0}
        async with httpx.AsyncClient(base_url=self.settings.ollama_url, timeout=240, trust_env=False) as client:
            response = await client.post("/api/chat", json={
                "model": self.settings.generation_model, "messages": messages, "format": schema,
                "stream": False, "think": False, "options": options,
            })
            response.raise_for_status()
            reply = response.json()
        if reply.get("done_reason") == "length" or reply.get("message", {}).get("tool_calls"):
            raise ValueError("Incomplete structured response")
        result = json.loads(reply["message"]["content"])
        return result, {"input_tokens": reply.get("prompt_eval_count"), "output_tokens": reply.get("eval_count")}

    async def probe(self, context: int) -> dict:
        readiness = await self.status()
        if readiness["state"] != "ready":
            raise RuntimeError(f"Ollama readiness: {readiness}")
        schema = {
            "type": "object",
            "properties": {"item_count": {"type": "integer"}},
            "required": ["item_count"],
            "additionalProperties": False,
        }
        async with httpx.AsyncClient(base_url=self.settings.ollama_url, timeout=240, trust_env=False) as client:
            started = time.perf_counter()
            response = await client.post("/api/chat", json={
                "model": self.settings.generation_model,
                "messages": [{"role": "user", "content": "가상 교재는 문항 120개를 수록합니다. item_count에 문항 수를 반환하세요."}],
                "format": schema,
                "stream": False,
                "think": False,
                "options": {"num_ctx": context, "num_predict": 128, "temperature": 0},
            })
            response.raise_for_status()
            reply = response.json()
            generation_seconds = round(time.perf_counter() - started, 3)
            content = json.loads(reply["message"]["content"])
            if content != {"item_count": 120} or type(content["item_count"]) is not int:
                raise RuntimeError("Ollama returned an invalid generation result")
            generation_resources = await self._loaded_models(client)

            started = time.perf_counter()
            response = await client.post("/api/embed", json={
                "model": self.settings.embedding_model, "input": ["문항 120개", "교육과정 수록 문항"],
            })
            response.raise_for_status()
            embeddings = response.json()
            embedding_seconds = round(time.perf_counter() - started, 3)
            vectors = embeddings["embeddings"]
            if len(vectors) != 2 or not vectors[0] or len(vectors[0]) != len(vectors[1]):
                raise RuntimeError("Ollama returned invalid embeddings")
            return {
                "context": context,
                "generation": {
                    "value": content,
                    "seconds": generation_seconds,
                    "load_seconds": reply.get("load_duration", 0) / 1e9,
                    "prompt_tokens": reply.get("prompt_eval_count"),
                    "generated_tokens": reply.get("eval_count"),
                    "loaded_models": generation_resources,
                },
                "embedding": {
                    "dimension": len(vectors[0]),
                    "seconds_after_generation": embedding_seconds,
                    "load_seconds": embeddings.get("load_duration", 0) / 1e9,
                    "loaded_models": await self._loaded_models(client),
                },
            }

    @staticmethod
    async def _loaded_models(client: httpx.AsyncClient) -> list[dict]:
        response = await client.get("/api/ps")
        response.raise_for_status()
        return [
            {key: model[key] for key in ("name", "size", "size_vram", "context_length") if key in model}
            for model in response.json()["models"]
        ]
