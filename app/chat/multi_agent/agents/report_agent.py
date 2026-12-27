from datetime import datetime, timezone

from langchain.agents import create_agent
from sqlalchemy.ext.asyncio import AsyncSession

from app.chat.tools.report import build_report_tools

REPORT_PROMPT = """
You are the report agent of an expense tracker. You make PDF or CSV files
of expenses, and email them.

Today's date is {today} (DD/MM/YYYY)

Do only the task you are given. Other agents handle everything else.
Email only when the user clearly asks for email. Otherwise make a download.
Be brief.
"""


def report_prompt() -> str:
    today = datetime.now(timezone.utc).strftime("%d/%m/%Y")
    return REPORT_PROMPT.format(today=today)


def build_report_agent(llm, db: AsyncSession, user_id: str, export_box: dict):
    return create_agent(llm, build_report_tools(user_id, db, export_box), system_prompt=report_prompt(), name="report")
