from pydantic import BaseModel, field_validator

# Every provider build_llm() (app/core/llm.py) knows how to construct.
SUPPORTED_PROVIDERS = ("groq", "openai", "anthropic", "openrouter")


class AiConfig(BaseModel):
    """Which chat-LLM provider/model is active - see app/core/llm.py.
    `model=None` means "use that provider's configured default"."""

    provider: str = "groq"
    model: str | None = None
    temperature: float | None = None
    max_tokens: int | None = None
    timeout: int = 20
    max_retries: int = 1

    @field_validator("provider")
    @classmethod
    def _known_provider(cls, v: str) -> str:
        if v not in SUPPORTED_PROVIDERS:
            raise ValueError(f"Unknown provider '{v}' - must be one of {SUPPORTED_PROVIDERS}")
        return v


class FeatureFlags(BaseModel):
    jev_fast_path_enabled: bool = True
    voice_input_enabled: bool = True
    multi_agent_chat_enabled: bool = False


class ProviderKeyStatus(BaseModel):
    """Never carries the real key - just whether one is set (in the DB or
    via a .env fallback) and a masked hint, so the dashboard can show
    "configured" without the raw secret ever round-tripping back out over
    the network."""

    configured: bool
    source: str | None = None  # "database" | "env" | None
    masked: str | None = None  # e.g. "sk-...wxyz"


class ProviderKeysStatusResponse(BaseModel):
    groq: ProviderKeyStatus
    openai: ProviderKeyStatus
    anthropic: ProviderKeyStatus
    openrouter: ProviderKeyStatus


class SetProviderKey(BaseModel):
    provider: str
    api_key: str  # empty string clears the DB-stored key (falls back to .env, if any)

    @field_validator("provider")
    @classmethod
    def _known_provider(cls, v: str) -> str:
        if v not in SUPPORTED_PROVIDERS:
            raise ValueError(f"Unknown provider '{v}' - must be one of {SUPPORTED_PROVIDERS}")
        return v


class LlmQuotaStatus(BaseModel):
    limit: int
    used: int
    requested: int
    retry_after_seconds: int


class LlmErrorStatus(BaseModel):
    provider: str
    message: str
    at: str
    quota: LlmQuotaStatus | None = None


class LlmStatusResponse(BaseModel):
    last_error: LlmErrorStatus | None = None


class LlmMetricEntry(BaseModel):
    at: str
    provider: str
    model: str | None = None
    input_tokens: int
    output_tokens: int
    total_tokens: int
    category: str | None = None


class LlmMetricsTotals(BaseModel):
    requests: int
    input_tokens: int
    output_tokens: int
    total_tokens: int


class LlmMetricsResponse(BaseModel):
    recent: list[LlmMetricEntry]
    today: LlmMetricsTotals
    lifetime: LlmMetricsTotals
