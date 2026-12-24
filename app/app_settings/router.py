"""Feature flags (readable by any signed-in user) and the admin-only settings:
AI provider and model, provider API keys, LLM status and usage."""

from fastapi import APIRouter

from app.app_settings.schema import (
    AiConfig,
    FeatureFlags,
    LlmMetricsResponse,
    LlmStatusResponse,
    ProviderKeysStatusResponse,
    ProviderKeyStatus,
    SetProviderKey,
)
from app.core.deps import AdminUser, AppSettingsServiceDep, CurrentUser
from app.core.llm_metrics import get_metrics
from app.core.llm_status import get_last_llm_error

router = APIRouter()
admin_router = APIRouter()


@router.get("/feature-flags", response_model=FeatureFlags)
async def get_feature_flags(current_user: CurrentUser, app_settings: AppSettingsServiceDep):
    flags = await app_settings.get_feature_flags()
    return FeatureFlags(**flags)


@admin_router.get("/ai-config", response_model=AiConfig)
async def get_ai_config(admin_user: AdminUser, app_settings: AppSettingsServiceDep):
    """Admin-only: the currently active chat-LLM provider/model config."""
    config = await app_settings.get_ai_config()
    return AiConfig(**config)


@admin_router.put("/ai-config", response_model=AiConfig)
async def set_ai_config(payload: AiConfig, admin_user: AdminUser, app_settings: AppSettingsServiceDep):
    """Admin-only: switch the chat-LLM provider/model. Takes effect on the
    very next chat turn - no redeploy or restart needed (see
    app/core/llm.py). The provider's API key must already be set in that
    environment's .env; this endpoint only picks which one is used."""
    config = await app_settings.set_ai_config(payload.model_dump(), updated_by=admin_user.id)
    return AiConfig(**config)


@admin_router.get("/feature-flags", response_model=FeatureFlags, name="get_feature_flags")
async def get_admin_feature_flags(admin_user: AdminUser, app_settings: AppSettingsServiceDep):
    """Admin-only: current runtime feature flags."""
    flags = await app_settings.get_feature_flags()
    return FeatureFlags(**flags)


@admin_router.put("/feature-flags", response_model=FeatureFlags)
async def set_feature_flags(payload: FeatureFlags, admin_user: AdminUser, app_settings: AppSettingsServiceDep):
    """Admin-only: toggle runtime feature flags without a redeploy."""
    flags = await app_settings.set_feature_flags(payload.model_dump(), updated_by=admin_user.id)
    return FeatureFlags(**flags)


@admin_router.get("/provider-keys", response_model=ProviderKeysStatusResponse)
async def get_provider_keys(admin_user: AdminUser, app_settings: AppSettingsServiceDep):
    """Admin-only: per-provider API key *status* - never the real key (see
    ProviderKeyStatus). Shows whether each provider is usable right now
    and where that key came from (an admin-set DB value, or a .env
    fallback)."""
    return ProviderKeysStatusResponse(**await app_settings.get_provider_key_statuses())


@admin_router.put("/provider-keys", response_model=ProviderKeyStatus)
async def set_provider_key(payload: SetProviderKey, admin_user: AdminUser, app_settings: AppSettingsServiceDep):
    """Admin-only: set (or, with an empty api_key, clear) one provider's
    API key. Takes effect on the next chat turn - see app/core/llm.py."""
    await app_settings.set_provider_key(payload.provider, payload.api_key, updated_by=admin_user.id)
    # After a clear, this reports whether a .env fallback still makes the
    # provider usable, rather than always claiming "not set".
    return (await app_settings.get_provider_key_statuses())[payload.provider]


@admin_router.get("/llm-status", response_model=LlmStatusResponse)
async def get_llm_status(admin_user: AdminUser):
    """Admin-only: the most recent chat-LLM failure (e.g. a Groq rate
    limit, with the used/limit/retry numbers parsed out), if any - lets
    the dashboard show *why* chat is slow/erroring without reading server
    logs. None once a call has since succeeded."""
    return LlmStatusResponse(last_error=get_last_llm_error())


@admin_router.get("/llm-metrics", response_model=LlmMetricsResponse)
async def get_llm_metrics(admin_user: AdminUser):
    """Admin-only: how many tokens chat requests are actually sending to
    the LLM - recent individual requests plus today/lifetime totals. See
    app/core/llm_metrics.py - process-local and reset on restart, an
    operational view, not a billing system of record."""
    return LlmMetricsResponse(**get_metrics())
