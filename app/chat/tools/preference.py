"""Chatbot tools for display preferences. They apply immediately, without a confirmation."""

from langchain_core.tools import tool
from sqlalchemy.ext.asyncio import AsyncSession

from app.bank.service import BankService
from app.chat.tools.common import resolve_bank_id
from app.user_preference.schema import UserPreferenceUpdate
from app.user_preference.service import UserPreferenceService


def build_preference_tools(user_id: str, db: AsyncSession) -> list:
    bank_service = BankService(db)
    preference_service = UserPreferenceService(db)

    @tool
    async def set_dark_mode(enabled: bool) -> str:
        """Turn dark mode on or off. Applies immediately - it's a display
        preference, not a data change, so no confirmation is needed."""
        await preference_service.update_preferences(user_id, UserPreferenceUpdate(is_dark_mode=enabled))
        return f"Dark mode turned {'on' if enabled else 'off'}."

    @tool
    async def set_privacy_mode(enabled: bool) -> str:
        """Turn privacy mode (hides amounts on screen) on or off. Applies
        immediately, no confirmation needed."""
        await preference_service.update_preferences(user_id, UserPreferenceUpdate(privacy_mode_enabled=enabled))
        return f"Privacy mode turned {'on' if enabled else 'off'}."

    @tool
    async def set_page_size(page_size: int) -> str:
        """Change how many expenses are shown per page (1-100). Applies
        immediately, no confirmation needed."""
        page_size = min(max(page_size, 1), 100)
        await preference_service.update_preferences(user_id, UserPreferenceUpdate(page_size=page_size))
        return f"Page size set to {page_size}."

    @tool
    async def reorder_banks(bank_names_in_order: list[str]) -> str:
        """Reorder how the user's bank accounts are displayed, given their
        names in the desired order. Banks not mentioned keep their
        relative order after the ones listed. Applies immediately, no
        confirmation needed."""
        ids_in_order = []
        for name in bank_names_in_order:
            bid = await resolve_bank_id(bank_service, user_id, name)
            if bid is None:
                return f"No bank account named '{name}' found. Try list_banks."
            ids_in_order.append(bid)
        all_banks = await bank_service.get_banks(user_id)
        remaining = [b.id for b in all_banks if b.id not in ids_in_order]
        await preference_service.update_preferences(
            user_id, UserPreferenceUpdate(banks_display_order=ids_in_order + remaining)
        )
        return "Bank display order updated."

    return [
        set_dark_mode,
        set_privacy_mode,
        set_page_size,
        reorder_banks,
    ]
