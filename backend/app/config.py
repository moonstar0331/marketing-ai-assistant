import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Settings:
    origin: str
    data_dir: Path
    static_dir: Path
    ollama_url: str
    generation_model: str
    embedding_model: str
    openai_model: str = ""
    openai_key_file: Path | None = None

    def __post_init__(self) -> None:
        origin = urlsplit(self.origin)
        if origin.hostname != "127.0.0.1" or not origin.port:
            raise ValueError("APP_ORIGIN must specify a 127.0.0.1 address and port")
        if self.origin != f"http://127.0.0.1:{origin.port}":
            raise ValueError("APP_ORIGIN must be http://127.0.0.1:<port>")

        endpoint = urlsplit(self.ollama_url)
        if endpoint.hostname not in {"ollama", "127.0.0.1"} or endpoint.port is None:
            raise ValueError("APP_OLLAMA_URL must specify the internal Ollama service or local Ollama")
        if self.ollama_url != f"http://{endpoint.hostname}:{endpoint.port}":
            raise ValueError("APP_OLLAMA_URL must be an HTTP origin")

    @property
    def host(self) -> str:
        return urlsplit(self.origin).netloc

    @classmethod
    def from_environment(cls) -> "Settings":
        key_file = os.environ.get("APP_OPENAI_KEY_FILE", "").strip()
        return cls(
            origin=os.environ.get("APP_ORIGIN", "http://127.0.0.1:8765"),
            data_dir=Path(os.environ.get("APP_DATA_DIR", "/data")),
            static_dir=Path(os.environ.get("APP_STATIC_DIR", "/app/web")),
            ollama_url=os.environ.get("APP_OLLAMA_URL", "http://ollama:11434"),
            generation_model=os.environ.get("APP_GENERATION_MODEL", "marketing-qwen3:0.6b-q8-0"),
            embedding_model=os.environ.get("APP_EMBEDDING_MODEL", "marketing-qwen3:embedding-0.6b-q8-0"),
            openai_model=os.environ.get("APP_OPENAI_MODEL", "").strip(),
            openai_key_file=Path(key_file) if key_file else None,
        )
