from datetime import datetime

from pydantic import BaseModel


class ChatThreadSummary(BaseModel):
    thread_id: str
    title: str
    updated_at: datetime


class ChatThreadList(BaseModel):
    threads: list[ChatThreadSummary]


class ChatMessage(BaseModel):
    role: str
    content: str
    agents: list[str]
    created_at: datetime


class ChatThreadDetail(BaseModel):
    thread_id: str
    title: str
    pending_confirmation: bool
    messages: list[ChatMessage]
