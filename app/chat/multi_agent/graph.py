from langgraph.graph import END, START, StateGraph
from sqlalchemy.ext.asyncio import AsyncSession

from app.chat.multi_agent.agents.bank_agent import build_bank_agent
from app.chat.multi_agent.agents.expense_agent import build_expense_agent
from app.chat.multi_agent.agents.preference_agent import build_preference_agent
from app.chat.multi_agent.agents.report_agent import build_report_agent
from app.chat.multi_agent.agents.supervisor import build_supervisor
from app.chat.multi_agent.agents.tag_agent import build_tag_agent
from app.chat.multi_agent.specialist import create_agent_node
from app.chat.multi_agent.state import ChatState
from app.core.checkpointer import get_checkpointer
from app.core.llm import get_llm


def select_next_node(state: ChatState) -> str:
    return state["next_agent"]


async def build_multi_agent_graph(db: AsyncSession, user_id: str, export_box: dict):
    llm = await get_llm(db)  # it can be groq, openai, anthropic, etc

    builder = StateGraph(ChatState)
    builder.add_node("supervisor", build_supervisor(llm))
    builder.add_node("bank", create_agent_node(build_bank_agent(llm, db, user_id)))
    builder.add_node("tag", create_agent_node(build_tag_agent(llm, db, user_id)))
    builder.add_node("expense", create_agent_node(build_expense_agent(llm, db, user_id)))
    builder.add_node("report", create_agent_node(build_report_agent(llm, db, user_id, export_box)))
    builder.add_node("preference", create_agent_node(build_preference_agent(llm, db, user_id)))

    builder.add_edge(START, "supervisor")
    builder.add_conditional_edges(
        "supervisor",
        select_next_node,
        {
            "bank": "bank",
            "tag": "tag",
            "expense": "expense",
            "report": "report",
            "preference": "preference",
            "finish": END,
        },
    )
    builder.add_edge("bank", "supervisor")
    builder.add_edge("tag", "supervisor")
    builder.add_edge("expense", "supervisor")
    builder.add_edge("report", "supervisor")
    builder.add_edge("preference", "supervisor")

    return builder.compile(checkpointer=get_checkpointer())
