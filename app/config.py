"""Read database settings from the environment and project .env file."""

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values

ENV_FILE = Path(__file__).resolve().parents[1] / ".env"


@dataclass(frozen=True)
class DatabaseSettings:
    host: str
    port: int
    name: str
    user: str
    password: str = field(repr=False)


def load_settings() -> DatabaseSettings:
    """Read fresh settings without changing the process environment."""
    values = {**dotenv_values(ENV_FILE, interpolate=False), **os.environ}
    for key in ("DB_HOST", "DB_NAME", "DB_USER"):
        if not (values.get(key) or "").strip():
            raise ValueError(f"Set {key} in .env or your environment.")

    try:
        port = int(values.get("DB_PORT") or "")
    except ValueError:
        raise ValueError("DB_PORT must be an integer.") from None
    if not 1 <= port <= 65535:
        raise ValueError("DB_PORT must be between 1 and 65535.")

    return DatabaseSettings(
        host=values["DB_HOST"],
        port=port,
        name=values["DB_NAME"],
        user=values["DB_USER"],
        password=values.get("DB_PASSWORD") or "",
    )


@dataclass(frozen=True)
class EmbeddingSettings:
    model: str = "BAAI/bge-small-en-v1.5"
    dimension: int = 384
    batch_size: int = 32
    device: str = "cpu"
    query_instruction: str = "Represent this sentence for searching relevant passages:"

    def __post_init__(self) -> None:
        if not self.model.strip() or self.dimension != 384 or self.batch_size < 1:
            raise ValueError("Expected a model name, dimension 384 and positive batch size.")
        if self.device not in {"cpu", "mps"}:
            raise ValueError("EMBEDDING_DEVICE must be cpu or mps.")


def load_embedding_settings() -> EmbeddingSettings:
    """Load embedding options independently of database credentials."""
    values = {**dotenv_values(ENV_FILE, interpolate=False), **os.environ}
    defaults = EmbeddingSettings()
    return EmbeddingSettings(
        model=values.get("EMBEDDING_MODEL") or defaults.model,
        dimension=int(values.get("EMBEDDING_DIMENSION", "384")),
        batch_size=int(values.get("EMBEDDING_BATCH_SIZE", "32")),
        device=values.get("EMBEDDING_DEVICE", "cpu"),
        query_instruction=values.get("EMBEDDING_QUERY_INSTRUCTION", defaults.query_instruction) or "",
    )


@dataclass(frozen=True)
class GroqSettings:
    api_key: str = field(default="", repr=False)
    model: str = "openai/gpt-oss-20b"
    temperature: float = 0.2
    max_completion_tokens: int = 800
    timeout_seconds: float = 30
    context_tokens: int = 2000

    def __post_init__(self) -> None:
        if not self.model.strip() or not 0 <= self.temperature <= 2:
            raise ValueError("Invalid Groq model or temperature.")
        if not 0 < self.timeout_seconds < float("inf"):
            raise ValueError("Groq timeout must be positive and finite.")
        if not 0 < self.max_completion_tokens < self.context_tokens <= 131072:
            raise ValueError("Invalid Groq completion or context budget.")


def load_groq_settings() -> GroqSettings:
    values = {**dotenv_values(ENV_FILE, interpolate=False), **os.environ}
    try:
        return GroqSettings(
            api_key=(values.get("GROQ_API_KEY") or "").strip(),
            model=values.get("GROQ_MODEL") or GroqSettings.model,
            temperature=float(values.get("GROQ_TEMPERATURE", "0.2")),
            max_completion_tokens=int(values.get("GROQ_MAX_COMPLETION_TOKENS", GroqSettings.max_completion_tokens)),
            timeout_seconds=float(values.get("GROQ_TIMEOUT_SECONDS", "30")),
            context_tokens=int(values.get("GROQ_CONTEXT_TOKENS", GroqSettings.context_tokens)),
        )
    except (ValueError, TypeError):
        raise ValueError("Check the Groq configuration values.") from None


@dataclass(frozen=True)
class ApiSettings:
    host: str = "127.0.0.1"
    port: int = 8000
    origins: tuple[str, ...] = ("http://localhost:8501", "http://127.0.0.1:8501")
    question_limit: int = 2000
    feedback_limit: int = 1500

    def __post_init__(self) -> None:
        from urllib.parse import urlsplit

        if self.host not in ("localhost", "127.0.0.1") or not 1 <= self.port <= 65535:
            raise ValueError("Use a loopback host and valid local port.")
        if not 1 <= self.question_limit <= 2000 or not 1 <= self.feedback_limit <= 1500:
            raise ValueError("Invalid API length limits.")
        for origin in self.origins:
            url = urlsplit(origin)
            if (url.scheme not in ("http", "https") or url.hostname not in ("localhost", "127.0.0.1")
                    or url.username or url.path or url.query or url.fragment):
                raise ValueError("Only local frontend origins are allowed.")


def load_api_settings() -> ApiSettings:
    values = {**dotenv_values(ENV_FILE, interpolate=False), **os.environ}
    origins = values.get("API_ALLOWED_ORIGINS", ",".join(ApiSettings.origins)) or ""
    return ApiSettings(
        host=values.get("API_HOST", ApiSettings.host),
        port=int(values.get("API_PORT", 8000)),
        origins=tuple(x.strip() for x in origins.split(",") if x.strip()),
        question_limit=int(values.get("API_MAX_QUESTION_LENGTH", 2000)),
        feedback_limit=int(values.get("API_MAX_FEEDBACK_LENGTH", 1500)),
    )
