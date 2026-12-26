"""
Tools for the agentic chat assistant (PLAN.md / agent migration).

Unlike the old Text-to-SQL chat (removed), the LLM here never
generates SQL or any other code - it can only call these pre-defined
Python functions with typed arguments. `user_id` is captured in a closure
by `build_tools()` and is never an argument the LLM can set, so there is no
way for a prompt to make a tool act on another user's data; every tool
goes through the same service layer (BankService, ExpenseService,
EntryTagService) the REST API itself uses, which already scopes every
query by user_id.

Most tools here are write tools that call `interrupt()` with a
human-readable summary of the proposed action before doing anything. That
pauses the graph and hands control back to AgentChatService, which
surfaces the proposal to the frontend for the user to approve or reject -
nothing is written to the database until that happens. Exceptions:
- Read-only tools (list_banks, list_tags, list_recent_expenses,
  search_expenses, export_expenses, spending_summary) run immediately,
  nothing to confirm.
- Display-preference tools (set_dark_mode, set_privacy_mode,
  set_page_size, reorder_banks) also run immediately without a pause -
  they're reversible UI settings, not financial data, so a confirmation
  step would just be friction.
"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.chat.tools.bank import build_bank_tools
from app.chat.tools.expense import build_expense_tools
from app.chat.tools.preference import build_preference_tools
from app.chat.tools.registry import TOOL_ORDER
from app.chat.tools.report import build_report_tools
from app.chat.tools.tag import build_tag_tools


def build_tools(user_id: str, db: AsyncSession, export_box: dict | None = None) -> list:
    """Build a fresh set of tool instances bound to this one request's
    user_id and DB session via closure. Call this once per chat turn.
    `export_box` receives a generated file: see build_report_tools."""
    tools = [
        *build_bank_tools(user_id, db),
        *build_tag_tools(user_id, db),
        *build_expense_tools(user_id, db),
        *build_report_tools(user_id, db, export_box),
        *build_preference_tools(user_id, db),
    ]
    return sorted(tools, key=lambda t: TOOL_ORDER.index(t.name))
