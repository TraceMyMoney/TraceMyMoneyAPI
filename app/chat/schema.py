from pydantic import BaseModel


class ChatRequest(BaseModel):
    """A new question, OR a response to a pending confirmation (set
    `confirm` instead of `question` in that case - the agent remembers
    what it proposed via `thread_id`)."""

    thread_id: str
    question: str | None = None
    confirm: bool | None = None
