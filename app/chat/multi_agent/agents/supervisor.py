import logging
from typing import Literal

from langchain_core.messages import AIMessage
from pydantic import BaseModel, Field

from app.chat.multi_agent.guards.topic import is_on_topic
from app.chat.multi_agent.state import ChatState

SUPERVISOR_PROMPT = """
You are the supervisor of an expense tracker assistant.
Use Plan once, listing every job needed for user's latest message:
- bank: anything about bank accounts or balances
- tag: anything about expense tags
- expense: anything about expenses, topups, transfers or spending
- report: downloading or emailing expenses as a PDF or CSV file
- preference: dark mode, privacy mode, page size or the order of bank accounts

Rules:
- One job for each things the user asked. Never add a job they did not ask for.
- Put all names, amounts and dates in the task.
- Earlier requests are already completed. Do not plan them again.
- For greetings, or if no agent can help, do not use the plan. Just reply.
- If your last message asked a question, the user's reply finishes that earlier request. Plan it with all its details.
- Never ask the user for details yourself. If something is missing, still plan the job: the agent knows today's date and will ask if it needs to.
""".strip()

OUT_OF_SCOPE_REPLY = "I can only help with your banks, expenses, tags, reports and display settings."


MAX_AGENT_CALLS = 4

logger = logging.getLogger(__name__)


class Job(BaseModel):
    """One piece of work for one agent."""

    next_agent: Literal["bank", "tag", "expense", "report", "preference"]
    task: str = Field(default="", description="What the agent must do, with all names and amounts.")


class Plan(BaseModel):
    """Every job needed for the user's latest message, in order."""

    jobs: list[Job]


def get_current_turn_replies(messages: list) -> list:
    answers = []
    for message in reversed(messages):
        if message.type == "human":
            break
        answers.append(message)
    return answers[::-1]


def filter_previous_turn_replies(messages: list) -> list:
    """Keep every user message, the last reply before the newest one, and the newest turn."""
    user_indexes = [i for i, m in enumerate(messages) if m.type == "human"]
    latest_index = user_indexes[-1]
    previous_index = user_indexes[-2] if len(user_indexes) > 1 else None

    filtered_messages = []
    for index, message in enumerate(messages):
        if index >= latest_index - 1:
            filtered_messages.append(message)
        elif message.type == "human":
            filtered_messages.append(message)
            if index != previous_index:
                filtered_messages.append(AIMessage("This request has already been completed"))
    return filtered_messages


def build_supervisor(llm):
    planner = llm.bind_tools([Plan])

    async def supervisor(state: ChatState) -> dict:
        is_new_request = state["messages"][-1].type == "human"
        if is_new_request:
            message = state["messages"][-1].content
            previous_reply = state["messages"][-2].content if len(state["messages"]) > 1 else ""
            if not await is_on_topic(llm, message, previous_reply):
                return {"next_agent": "finish", "messages": [("ai", OUT_OF_SCOPE_REPLY)]}
            conversation = filter_previous_turn_replies(state["messages"])
            response = await planner.ainvoke([["system", SUPERVISOR_PROMPT], *conversation])
            if not response.tool_calls:
                return {"next_agent": "finish", "messages": [("ai", response.content)]}
            jobs = [job.model_dump() for tool_call in response.tool_calls for job in Plan(**tool_call["args"]).jobs][
                :MAX_AGENT_CALLS
            ]
            logger.info(f"[supervisor] plan: {[job['next_agent'] for job in jobs]}")
        else:
            jobs = state["pending_jobs"]

        if jobs:
            job, *remaining_jobs = jobs
            return {"next_agent": job["next_agent"], "task": job["task"], "pending_jobs": remaining_jobs}

        replies = get_current_turn_replies(state["messages"])
        if len(replies) == 1:
            return {"next_agent": "finish"}

        answer = "\n\n".join(reply.content for reply in replies) or "Sorry, I could not work out what to do."
        return {"next_agent": "finish", "messages": [("ai", answer)]}

    return supervisor
