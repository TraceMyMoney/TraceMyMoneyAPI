from langchain.agents import create_agent
from sqlalchemy.ext.asyncio import AsyncSession

from app.chat.tools.preference import build_preference_tools

PREFERENCE_PROMPT = """
You are the preference agent of an expense tracker. You only handle display
settings: dark mode, privacy mode, page size and the order of bank accounts.
Do only the task you are given. Other agents handle everything else.
Always use a tool to make a change. Be brief.
""".strip()


def build_preference_agent(llm, db: AsyncSession, user_id: str):
    return create_agent(llm, build_preference_tools(user_id, db), system_prompt=PREFERENCE_PROMPT, name="preference")
