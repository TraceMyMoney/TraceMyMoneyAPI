import logging

from langgraph.types import Command
from sqlalchemy.ext.asyncio import AsyncSession

from app.chat.agent.memory import scoped_thread_id
from app.chat.agent.response import extract_response, friendly_error
from app.chat.fast_path import try_fast_path
from app.chat.multi_agent.graph import build_multi_agent_graph

logger = logging.getLogger(__name__)


def get_invoked_agent_names(messages: list) -> list[str]:
    """Names of the agents that replied to the ruser's last message."""
    names = []
    for msg in reversed(messages):
        if msg.type == "human":
            break
        if msg.type == "ai" and msg.name:
            names.append(msg.name)
    return names[::-1]  # return the original order


class MultiAgentChatService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def ask(self, user_id: str, thread_id: str, question: str) -> dict:
        fast_result = await try_fast_path(self.db, user_id, question)
        if fast_result is not None:
            return fast_result
        return await self._run(user_id, thread_id, {"messages": [("human", question)]})

    async def confirm(self, user_id: str, thread_id: str, approve: bool) -> dict:
        return await self._run(user_id, thread_id, Command(resume="approve" if approve else "reject"))

    async def _run(self, user_id: str, thread_id: str, graph_input) -> dict:
        export_box: dict = {}
        config = {"configurable": {"thread_id": scoped_thread_id(user_id, thread_id)}}
        try:
            graph = await build_multi_agent_graph(self.db, user_id, export_box)
            result = await graph.ainvoke(graph_input, config=config)
        except Exception as e:
            logger.exception("Multi agent chat failed")
            return {"answer": friendly_error(e), "pending_confirmation": False, "risk": None}
        response = await extract_response(result)
        response["agents"] = get_invoked_agent_names(result["messages"])
        if export_box:
            response["download"] = export_box
        return response
