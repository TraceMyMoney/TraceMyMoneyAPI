"""
Agentic chat service (PLAN.md agent migration) - replaces the old
Text-to-SQL chat (removed) with a LangGraph tool-calling agent.

Architecture, and why it's safe:
  - Tools (app/chat/tools/) are plain Python functions, not
    LLM-generated SQL. The LLM can only call these with typed arguments;
    `user_id` is bound into each tool via closure and is never an argument
    the LLM controls, so there's no way for a prompt to make a tool act on
    another user's data.
  - Write tools (create_expense, delete_expense, create_tag) call
    `interrupt()` before doing anything, pausing the graph and handing a
    human-readable proposal back to the caller. Nothing is written until
    the user explicitly approves via `confirm()` below.
  - Conversation memory is separate per user: see app/chat/agent/memory.py.
"""

import logging

from langgraph.types import Command
from sqlalchemy.ext.asyncio import AsyncSession

from app.chat.agent.graph import build_graph
from app.chat.agent.memory import scoped_thread_id
from app.chat.agent.response import extract_response, friendly_error, record_turn_token_usage
from app.chat.fast_path import try_fast_path
from app.core.jev_insights import classify_chat_category

logger = logging.getLogger(__name__)


class AgentChatService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def ask(self, user_id: str, thread_id: str, question: str) -> dict:
        fast_result = await try_fast_path(self.db, user_id, question)
        if fast_result is not None:
            return fast_result

        # Jev-based category routing (see tools/registry.py +
        # jev_insights.classify_chat_category) - purely a token-saving
        # optimization for the tool schemas sent this turn. Only applied
        # here, never in confirm() below: confirm() resumes a specific
        # already-paused tool call via the checkpointer, so it must always
        # see the full tool list that was present when that call paused,
        # or the resume could fail to find it.
        category = await classify_chat_category(question)
        export_box: dict = {}
        graph = await build_graph(self.db, user_id, tool_category=category, export_box=export_box)
        config = {"configurable": {"thread_id": scoped_thread_id(user_id, thread_id)}}
        # Captured before invoking - see record_turn_token_usage's
        # docstring on why this is needed (the checkpointer makes
        # ainvoke() return the FULL cumulative thread history, not just
        # this turn's new messages).
        prior_state = await graph.aget_state(config)
        prior_message_count = len(prior_state.values.get("messages", [])) if prior_state.values else 0
        try:
            result = await graph.ainvoke({"messages": [("user", question)]}, config=config)
        except Exception as e:
            logger.exception("Agent chat ask() failed")
            return {"answer": friendly_error(e), "pending_confirmation": False, "risk": None}
        record_turn_token_usage(prior_message_count, result, category)
        response = await extract_response(result)
        if export_box:
            response["download"] = export_box
        return response

    async def confirm(self, user_id: str, thread_id: str, approve: bool) -> dict:
        # export_expenses never pauses for confirmation (it's read-only,
        # see tools/report.py), so confirm() never needs an export_box - this
        # resumes whatever write action was paused, not a fresh turn.
        graph = await build_graph(self.db, user_id)
        config = {"configurable": {"thread_id": scoped_thread_id(user_id, thread_id)}}
        prior_state = await graph.aget_state(config)
        prior_message_count = len(prior_state.values.get("messages", [])) if prior_state.values else 0
        try:
            result = await graph.ainvoke(Command(resume="approve" if approve else "reject"), config=config)
        except Exception as e:
            logger.exception("Agent chat confirm() failed")
            return {"answer": friendly_error(e), "pending_confirmation": False, "risk": None}
        record_turn_token_usage(prior_message_count, result, category=None)
        return await extract_response(result)

    async def stream_ask(self, user_id: str, thread_id: str, question: str):
        yield {"type": "result", **await self.ask(user_id, thread_id, question)}

    async def stream_confirm(self, user_id: str, thread_id: str, approve: bool):
        yield {"type": "result", **await self.confirm(user_id, thread_id, approve)}
