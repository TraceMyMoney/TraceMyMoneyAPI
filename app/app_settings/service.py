"""Generic admin-editable key/value settings (app/app_settings/model.py),
used by the admin dashboard for things that need to change at runtime
without a redeploy: which chat-LLM provider/model is active, and feature
flags. See app/core/llm.py for how ai_config is consumed."""

import uuid
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.app_settings.repository import AppSettingsRepository
from app.app_settings.schema import SUPPORTED_PROVIDERS, ProviderKeyStatus
from app.core.config import settings

AI_CONFIG_KEY = "ai_config"
FEATURE_FLAGS_KEY = "feature_flags"
PROVIDER_KEYS_KEY = "provider_keys"

DEFAULT_AI_CONFIG = {
    "provider": "groq",
    "model": None,  # None -> llm.py falls back to settings.GROQ_MODEL_NAME
    "temperature": None,
    "max_tokens": None,
    "timeout": 20,
    "max_retries": 1,
}

DEFAULT_FEATURE_FLAGS = {
    "jev_fast_path_enabled": True,
    "voice_input_enabled": True,
    "multi_agent_chat_enabled": False,
}


class AppSettingsService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.repo = AppSettingsRepository(db)

    async def get_raw(self, key: str) -> dict | None:
        row = await self.repo.get(key)
        return row["value"] if row else None

    async def set_raw(self, key: str, value: dict, updated_by: str | None = None) -> dict:
        await self.repo.upsert(key, value, uuid.UUID(updated_by) if updated_by else None, datetime.now(timezone.utc))
        await self.db.commit()
        return value

    async def get_ai_config(self) -> dict:
        """The active LLM provider/model config, merged over the defaults
        so a partially-written row (or one written before a new field
        existed) never comes back missing a key."""
        stored = await self.get_raw(AI_CONFIG_KEY) or {}
        return {**DEFAULT_AI_CONFIG, **stored}

    async def set_ai_config(self, config: dict, updated_by: str | None = None) -> dict:
        merged = {**DEFAULT_AI_CONFIG, **config}
        await self.set_raw(AI_CONFIG_KEY, merged, updated_by)
        # The LLM client is cached in-process (app/core/llm.py) - without
        # this, a saved change here wouldn't take effect until the next
        # process restart, defeating the entire point of this feature.
        from app.core.llm import invalidate_llm_cache

        invalidate_llm_cache()
        return merged

    async def get_feature_flags(self) -> dict:
        stored = await self.get_raw(FEATURE_FLAGS_KEY) or {}
        return {**DEFAULT_FEATURE_FLAGS, **stored}

    async def set_feature_flags(self, flags: dict, updated_by: str | None = None) -> dict:
        merged = {**DEFAULT_FEATURE_FLAGS, **flags}
        await self.set_raw(FEATURE_FLAGS_KEY, merged, updated_by)
        return merged

    async def get_provider_keys(self) -> dict:
        """Raw {provider: api_key} - internal use only (app/core/llm.py).
        Never return this dict from an API response; see
        get_provider_key_statuses for what the dashboard
        actually gets back."""
        return await self.get_raw(PROVIDER_KEYS_KEY) or {}

    async def set_provider_key(self, provider: str, api_key: str, updated_by: str | None = None) -> None:
        """Set (or, with an empty string, clear) one provider's stored API
        key - a partial update, leaving every other provider's key
        untouched, unlike set_ai_config/set_feature_flags which replace
        the whole row."""
        current = await self.get_provider_keys()
        if api_key:
            current[provider] = api_key
        else:
            current.pop(provider, None)
        await self.set_raw(PROVIDER_KEYS_KEY, current, updated_by)
        # Same reasoning as set_ai_config - a key change must take effect
        # on the next chat turn, not after a restart.
        from app.core.llm import invalidate_llm_cache

        invalidate_llm_cache()

    async def get_provider_key_statuses(self) -> dict[str, ProviderKeyStatus]:
        """Whether each provider is usable right now and where its key comes
        from. Safe to return to the dashboard: never holds the real key."""
        stored = await self.get_provider_keys()
        return {provider: _key_status(provider, stored) for provider in SUPPORTED_PROVIDERS}


def _mask(key: str) -> str:
    if len(key) <= 4:
        return "••••"
    return f"••••{key[-4:]}"


def _key_status(provider: str, stored: dict) -> ProviderKeyStatus:
    if stored.get(provider):
        return ProviderKeyStatus(configured=True, source="database", masked=_mask(stored[provider]))
    env_key = {
        "groq": settings.GROQ_API_KEY,
        "openai": settings.OPENAI_API_KEY,
        "anthropic": settings.ANTHROPIC_API_KEY,
        "openrouter": settings.OPENROUTER_API_KEY,
    }.get(provider)
    if env_key:
        return ProviderKeyStatus(configured=True, source="env", masked=_mask(env_key))
    return ProviderKeyStatus(configured=False)
