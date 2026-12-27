import uuid
from datetime import datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.chat.threads.model import chat_messages, chat_threads


class ChatThreadRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get(self, user_id: uuid.UUID, thread_id: str):
        query = select(chat_threads).where(chat_threads.c.user_id == user_id, chat_threads.c.thread_id == thread_id)
        return (await self.db.execute(query)).mappings().first()

    async def list_recent(self, user_id: uuid.UUID, limit: int, offset: int):
        query = (
            select(chat_threads.c.thread_id, chat_threads.c.title, chat_threads.c.updated_at)
            .where(chat_threads.c.user_id == user_id)
            .order_by(chat_threads.c.updated_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return (await self.db.execute(query)).mappings().all()

    async def create_or_touch(self, user_id: uuid.UUID, thread_id: str, title: str) -> uuid.UUID:
        """Create the thread, or only refresh `updated_at` when it already exists"""
        statement = (
            pg_insert(chat_threads)
            .values(id=uuid.uuid4(), user_id=user_id, thread_id=thread_id, title=title)
            .on_conflict_do_update(constraint="uq_chat_threads_user_thread", set_={"updated_at": func.now()})
            .returning(chat_threads.c.id)
        )
        return (await self.db.execute(statement)).scalar_one()

    async def set_pending_confirmation(self, chat_thread_id: uuid.UUID, pending: bool) -> None:
        await self.db.execute(
            update(chat_threads)
            .where(chat_threads.c.id == chat_thread_id)
            .values(pending_confirmation=pending, updated_at=func.now())
        )

    async def add_message(self, chat_thread_id: uuid.UUID, role: str, content: str, agents: list[str]) -> None:
        await self.db.execute(
            chat_messages.insert().values(chat_thread_id=chat_thread_id, role=role, content=content, agents=agents)
        )

    async def list_messages(self, chat_thread_id: uuid.UUID, limit: int):
        """The newest `limit` messages, oldest first."""
        query = (
            select(chat_messages)
            .where(chat_messages.c.chat_thread_id == chat_thread_id)
            .order_by(chat_messages.c.id.desc())
            .limit(limit)
        )
        return (await self.db.execute(query)).mappings().all()[::-1]

    async def delete(self, user_id: uuid.UUID, thread_id: str) -> bool:
        statement = delete(chat_threads).where(chat_threads.c.user_id == user_id, chat_threads.c.thread_id == thread_id)
        return (await self.db.execute(statement)).rowcount > 0

    async def delete_older_than(self, user_id: uuid.UUID, cutoff: datetime) -> list[str]:
        statement = (
            delete(chat_threads)
            .where(chat_threads.c.user_id == user_id, chat_threads.c.updated_at < cutoff)
            .returning(chat_threads.c.thread_id)
        )
        return list((await self.db.execute(statement)).scalars().all())
