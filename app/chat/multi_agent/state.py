from langgraph.graph import MessagesState


class ChatState(MessagesState):
    next_agent: str
    task: str
    pending_jobs: list[dict]
