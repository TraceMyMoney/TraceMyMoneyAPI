"""Builds the agent: LLM + tools + system prompt + conversation memory."""

from langchain.agents import create_agent
from sqlalchemy.ext.asyncio import AsyncSession

from app.chat.agent.memory import checkpointer
from app.chat.agent.prompt import system_prompt
from app.chat.tools import build_tools
from app.core.llm import get_llm

# Maps a Jev-classified chat category to the extra (non-always-included)
# tool names it unlocks for that turn - see build_graph. Purely a token-
# saving optimization (fewer tool schemas sent to the LLM per turn); when
# Jev is unavailable or unsure, every category falls back to the full
# tool list, identical to this feature not existing at all.
ALWAYS_INCLUDED_TOOLS = {
    "list_banks",
    "list_tags",
    "list_recent_expenses",
    "search_expenses",
    "export_expenses",
    "email_expenses",
    "spending_summary",
    "set_dark_mode",
    "set_privacy_mode",
    "set_page_size",
    "reorder_banks",
}
TOOL_CATEGORIES = {
    "expense": {
        "create_expense",
        "delete_expense",
        "delete_expense_entry",
        "edit_expense_entry",
        "bulk_delete_expenses_by_tag",
    },
    "transfer": {"transfer_money"},
    "bank": {"create_bank", "rename_bank", "set_bank_balance", "delete_bank"},
    "tag": {"create_tag", "rename_tag", "delete_tag"},
}


async def build_graph(
    db: AsyncSession, user_id: str, tool_category: str | None = None, export_box: dict | None = None
):
    # Rebuilt per call so tools are always bound to *this* request's db
    # session - only the checkpointer (conversation memory) persists
    # across requests/calls. The LLM client itself is cached inside
    # get_llm() (app/core/llm.py), so this isn't reconstructing a
    # network client every turn - just picking up whatever's currently
    # cached there (or rebuilding it, the first call after an admin
    # changes the provider).
    tools = build_tools(user_id, db, export_box=export_box)
    if tool_category and tool_category in TOOL_CATEGORIES:
        allowed = ALWAYS_INCLUDED_TOOLS | TOOL_CATEGORIES[tool_category]
        tools = [t for t in tools if t.name in allowed]
    llm = await get_llm(db)
    return create_agent(llm, tools, system_prompt=system_prompt(), checkpointer=checkpointer)
