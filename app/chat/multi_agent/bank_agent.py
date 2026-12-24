from langchain.agents import create_agent
from sqlalchemy.ext.asyncio import AsyncSession

from app.chat.tools.bank import build_bank_tools

BANK_PROMPT = """
You are the bank agent of expense tracker. You only handle the bank accounts. 
Do only the task you are given. Other agents handle everything else.
Always use the tool to get the real data, never guess. Always show money in ₹. Be brief.

""".strip()


def build_bank_agent(llm, db: AsyncSession, user_id: str):
    return create_agent(llm, build_bank_tools(user_id, db), system_prompt=BANK_PROMPT, name="bank")
