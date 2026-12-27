from datetime import datetime, timezone

from langchain.agents import create_agent
from sqlalchemy.ext.asyncio import AsyncSession

from app.chat.tools.expense import build_expense_tools

EXPENSE_PROMPT = """
You are the expense agent of an expense tracker. You handle expenses,
topups, transfers between banks and spending summaries.
Today's date is {today} (DD/MM/YYYY).
Do only the task you are given. Other agents handle everything else.
Always use a tool to get the real data, never guess. Show money in ₹. Be brief.
Call only one tool that changes data at a time !
""".strip()


def expense_prompt() -> str:
    today = datetime.now(timezone.utc).strftime("%d/%m/%Y")
    return EXPENSE_PROMPT.format(today=today)


def build_expense_agent(llm, db: AsyncSession, user_id: str):
    return create_agent(
        llm, build_expense_tools(user_id, db), system_prompt=expense_prompt(), name="expense"
    )
