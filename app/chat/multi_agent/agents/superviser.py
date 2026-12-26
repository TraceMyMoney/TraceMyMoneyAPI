from typing import Literal

from langchain_core.messages import AIMessage
from pydantic import BaseModel, Field

from app.chat.multi_agent.state import ChatState

SUPERVISER_PROMPT = """
You are the superviser of an expense tracker assitant.
Choose who handles the user's last message:
- bank: anything about the bank accounts or balances.
- tag: anything about the expense tags
- expense: anything about the expenses
- report: downloading or emailing expenses as a PDF or CSV file
- anything else, or no work left: do not use the Route, just reply to the user.

Rules :
- Give one agent one task at a time. If the use asked for two things,
  choose the second agent after the first one has answered.
- Never repeat a task that is done, failed or was cancelled by the user.
- When all work is done, your reply must include every agent's result.
- Never make up the user's data. If no agent can help, say so !
- Earlier answers in this chat may be out of date. When the user asks for
  data again, send that to the agent again. Never copy it from earlier message.
""".strip()


MAX_AGENT_CALLS = 4


class Route(BaseModel):
    """who should handle the message."""

    next_agent: Literal["bank", "tag", "expense", "report"]
    task: str = Field(default="", description="What the agent must do, with all names and amounts.")


def get_current_turn_replies(messages: list) -> list:
    answers = []
    for message in reversed(messages):
        if message.type == "human":
            break
        answers.append(message)
    return answers[::-1]


def filter_previous_turn_replies(messages: list) -> list:
    """return every user message, plus the replies to the latest one"""
    latest_user_message_index = max(i for i, m in enumerate(messages) if m.type == "human")
    filtered_messages = []
    for index, message in enumerate(messages):
        if index >= latest_user_message_index:
            filtered_messages.append(message)
        elif message.type == "human":
            filtered_messages.append(message)
            filtered_messages.append(AIMessage("This request has already been completed"))
    return filtered_messages


def build_superviser(llm):
    router_agent = llm.bind_tools([Route])

    async def superviser(state: ChatState) -> dict:
        # messages = [("system", SUPERVISER_PROMPT), *filter_previous_turn_replies(state["messages"])]
        answers = get_current_turn_replies(state["messages"])
        conversation = filter_previous_turn_replies(state["messages"])
        if answers:
            conversation = state["messages"][-(len(answers) + 1) :]
        messages = [("system", SUPERVISER_PROMPT), *conversation]

        if len(answers) >= MAX_AGENT_CALLS:
            return {"next_agent": "finish"}

        if answers:
            messages.append(
                (
                    "human",
                    "The agent has answered, but the user cannot see that answer. "
                    "If something is left to do, use Route. "
                    "If not, write the full answer using only what the agents said.",
                )
            )

        response = await router_agent.ainvoke(messages)
        if not response.tool_calls:
            print("[superviser] Finish !")
            return {"next_agent": "finish", "messages": [("ai", response.content)]}

        route = Route(**response.tool_calls[0]["args"])
        print(f"[superviser] {route.next_agent}: {route.task}")
        return {"next_agent": route.next_agent, "task": route.task}

    return superviser
