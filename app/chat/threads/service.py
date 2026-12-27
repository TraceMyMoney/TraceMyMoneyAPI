import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.chat.threads.repository import ChatThreadRepository
from app.core.checkpointer import forget_thread
from app.core.config import settings

TITLE_LENGTH = 60
MESSAGE_LIMIT = 200


class ChatThreadService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.repo = ChatThreadRepository(db)

    async def record_question(self, user_id: str, thread_id: str, question: str) -> None:
        title = " ".join(question.split())[:TITLE_LENGTH]
        chat_thread_id = await self.repo.create_or_touch(uuid.UUID(user_id), thread_id, title)
        await self.repo.add_message(chat_thread_id, "user", question, [])
        await self.db.commit()

    async def record_reply(self, user_id: str, thread_id: str, reply: dict) -> None:
        await self.db.rollback()  # a failed chat run can leave the transaction broken
        thread = await self.repo.get(uuid.UUID(user_id), thread_id)
        if thread is None:
            return

        await self.repo.add_message(thread["id"], "assistant", str(reply["answer"]), reply.get("agents") or [])
        await self.repo.set_pending_confirmation(thread["id"], bool(reply.get("pending_confirmation")))
        await self.db.commit()

    async def list_threads(self, user_id: str, limit: int, offset: int):
        await self._delete_expired(user_id)
        return await self.repo.list_recent(uuid.UUID(user_id), limit, offset)

    async def get_thread(self, user_id: str, thread_id: str) -> dict | None:
        thread = await self.repo.get(uuid.UUID(user_id), thread_id)
        if thread is None:
            return None
        return {**thread, "messages": await self.repo.list_messages(thread["id"], MESSAGE_LIMIT)}

    async def delete_thread(self, user_id: str, thread_id: str) -> bool:
        deleted = await self.repo.delete(uuid.UUID(user_id), thread_id)
        await self.db.commit()
        if deleted:
            await forget_thread(user_id, thread_id)
        return deleted

    async def _delete_expired(self, user_id: str) -> None:
        cutoff = datetime.now(timezone.utc) - timedelta(days=settings.CHAT_HISTORY_RETENTION_DAYS)
        expired = await self.repo.delete_older_than(uuid.UUID(user_id), cutoff)
        await self.db.commit()
        for thread_id in expired:
            await forget_thread(user_id, thread_id)
