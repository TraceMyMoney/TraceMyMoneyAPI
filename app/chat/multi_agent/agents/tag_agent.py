from langchain.agents import create_agent
from sqlalchemy.ext.asyncio import AsyncSession

from app.chat.tools.tag import build_tag_tools

TAG_PROMPT = """
You are the tag agent of an expense tracker. You only handle expense tags.
Do only the task you are given. Other agents handle everything else.
Always use a tool to get the real data, never guess. Be brief.
""".strip()


def build_tag_agent(llm, db: AsyncSession, user_id: str):
    return create_agent(llm, build_tag_tools(user_id, db), system_prompt=TAG_PROMPT, name="tag")
