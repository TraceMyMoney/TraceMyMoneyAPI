import logging

from langchain_core.callbacks import UsageMetadataCallbackHandler
from langgraph.types import Command
from sqlalchemy.ext.asyncio import AsyncSession

from app.chat.agent.response import extract_response, friendly_error
from app.chat.fast_path import try_fast_path
from app.chat.multi_agent.graph import build_multi_agent_graph
from app.core.checkpointer import multi_agent_thread_id
from app.core.llm import current_model, current_provider
from app.core.llm_metrics import record_request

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


def record_token_usage(usage_by_model: dict) -> None:
    """Save the tokens used by all the AI calls of one request."""
    input_tokens = sum(usage["input_tokens"] for usage in usage_by_model.values())
    output_tokens = sum(usage["output_tokens"] for usage in usage_by_model.values())
    if input_tokens or output_tokens:
        record_request(current_provider(), current_model(), input_tokens, output_tokens, None)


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
        async for event in self._events(user_id, thread_id, graph_input):
            pass
        event.pop("type")  # the last event is always the result
        return event

    async def stream_ask(self, user_id: str, thread_id: str, question: str):
        fast_result = await try_fast_path(self.db, user_id, question)
        if fast_result is not None:
            yield {"type": "result", **fast_result}
            return
        async for event in self._events(user_id, thread_id, {"messages": [("human", question)]}):
            yield event

    async def stream_confirm(self, user_id: str, thread_id: str, approve: bool):
        command = Command(resume="approve" if approve else "reject")
        async for event in self._events(user_id, thread_id, command):
            yield event

    async def _events(self, user_id: str, thread_id: str, graph_input):
        export_box: dict = {}
        usage_counter = UsageMetadataCallbackHandler()
        config = {
            "configurable": {"thread_id": multi_agent_thread_id(user_id, thread_id)},
            "callbacks": [usage_counter],
        }
        try:
            graph = await build_multi_agent_graph(self.db, user_id, export_box)
            if isinstance(graph_input, Command):
                paused = await graph.aget_state(config)
                for agent_name in paused.next:
                    yield {"type": "agent", "name": agent_name}

            async for update in graph.astream(graph_input, config=config, stream_mode="updates"):
                next_agent = (update.get("supervisor") or {}).get("next_agent")
                if next_agent and next_agent != "finish":
                    yield {"type": "agent", "name": next_agent}

            state = await graph.aget_state(config)
            result = dict(state.values)
            if state.interrupts:
                result["__interrupt__"] = state.interrupts
            response = await extract_response(result)
        except Exception as e:
            logger.exception("Multi agent chat failed")
            yield {"type": "result", "answer": friendly_error(e), "pending_confirmation": False, "risk": None}
            return
        finally:
            record_token_usage(usage_counter.usage_metadata)

        response["agents"] = get_invoked_agent_names(result["messages"])
        if export_box:
            response["download"] = export_box
        yield {"type": "result", **response}
