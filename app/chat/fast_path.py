"""Simple commands answered without calling the main LLM."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.bank.service import BankService
from app.core.jev_insights import classify_fast_path
from app.entry_tag.service import EntryTagService
from app.user_preference.schema import UserPreferenceUpdate
from app.user_preference.service import UserPreferenceService


async def try_fast_path(db: AsyncSession, user_id: str, question: str) -> dict | None:
    """Handles a small set of simple, parameter-free commands (display
    preference toggles, plain bank/tag listings) directly via Jev
    classification - zero Groq tokens spent, no agent/LLM call at
    all. Returns None when the message doesn't confidently match one
    of these (see jev_insights.classify_fast_path), and the caller
    should fall through to the normal ask() flow.

    Deliberately bypasses the checkpointer entirely - these aren't
    part of any multi-turn flow worth remembering (nothing here ever
    needs a follow-up), so the small loss (the main agent won't later
    recall "did I turn on dark mode" if asked) is an acceptable
    trade for skipping Groq outright on these."""
    from app.app_settings.service import AppSettingsService

    flags = await AppSettingsService(db).get_feature_flags()
    if not flags.get("jev_fast_path_enabled", True):
        return None

    action = await classify_fast_path(question)
    if action is None:
        return None

    if action in ("dark_mode_on", "dark_mode_off", "privacy_mode_on", "privacy_mode_off"):
        pref_service = UserPreferenceService(db)
        is_on = action.endswith("_on")
        if action.startswith("dark_mode"):
            await pref_service.update_preferences(user_id, UserPreferenceUpdate(is_dark_mode=is_on))
            answer = f"Dark mode turned {'on' if is_on else 'off'}."
        else:
            await pref_service.update_preferences(user_id, UserPreferenceUpdate(privacy_mode_enabled=is_on))
            answer = f"Privacy mode turned {'on' if is_on else 'off'}."
        return {"answer": answer, "pending_confirmation": False, "risk": None}

    if action == "list_banks":
        banks = await BankService(db).get_banks(user_id)
        answer = (
            "\n".join(
                f"- {b.name}: current balance ₹{b.current_balance:.2f}, "
                f"total disbursed ₹{b.total_disbursed_till_now:.2f}"
                for b in banks
            )
            if banks
            else "No bank accounts found."
        )
        return {"answer": answer, "pending_confirmation": False, "risk": None}

    if action == "list_tags":
        tags = await EntryTagService(db).get_tags(user_id)
        answer = "\n".join(f"- {t.name}" for t in tags) if tags else "No tags found."
        return {"answer": answer, "pending_confirmation": False, "risk": None}

    return None
