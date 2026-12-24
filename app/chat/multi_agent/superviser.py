from typing import Literal

from pydantic import BaseModel, Field

from app.chat.multi_agent.state import ChatState

SUPERVISER_PROMPT = """
You are the superviser of an expense tracker assitant.
Choose who handles the user's last message:
- bank: anything about the bank accounts or balances.
- finish: greetings and everything else. write a short reply yourself.
""".strip()


MAX_AGENT_CALLS = 4


class Route(BaseModel):
    """who should handle the message."""

    next_agent: Literal["bank", "finish"]
    reply: str = Field(default="", description="Reply to user, only when next_agent is finish")


def build_superviser(llm):
    router = llm.with_structured_output(Route)

    async def superviser(state: ChatState) -> dict:
        history = [m for m in state["messages"] if m.type == "human" or (m.type == "ai" and not m.tool_calls)]
        route = await router.ainvoke([("system", SUPERVISER_PROMPT), *history])
        update = {"next_agent": route.next_agent}
        if route.next_agent == "finish":
            update["messages"] = [("ai", route.reply)]
        return update

    return superviser
