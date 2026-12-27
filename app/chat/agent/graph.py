"""Builds the agent: LLM + tools + system prompt + conversation memory."""

from langchain.agents import create_agent
from sqlalchemy.ext.asyncio import AsyncSession

from app.chat.agent.prompt import system_prompt
from app.chat.tools import build_tools
from app.chat.tools.registry import ALWAYS_INCLUDED_TOOLS, TOOL_CATEGORIES
from app.core.checkpointer import get_checkpointer
from app.core.llm import get_llm


async def build_graph(db: AsyncSession, user_id: str, tool_category: str | None = None, export_box: dict | None = None):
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
    return create_agent(llm, tools, system_prompt=system_prompt(), checkpointer=get_checkpointer())
