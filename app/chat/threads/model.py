from sqlalchemy import (
    ARRAY,
    BigInteger,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Table,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID

from app.core.database import metadata, uuid_pk

chat_threads = Table(
    "chat_threads",
    metadata,
    uuid_pk(),
    Column("user_id", UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("thread_id", Text, nullable=False),
    Column("title", Text, nullable=False),
    Column("pending_confirmation", Boolean, nullable=False, server_default="false"),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    UniqueConstraint("user_id", "thread_id", name="uq_chat_threads_user_thread"),
    Index("ix_chat_threads_user_updated", "user_id", "updated_at"),
)


chat_messages = Table(
    "chat_messages",
    metadata,
    Column("id", BigInteger, Identity(), primary_key=True),
    Column("chat_thread_id", UUID(as_uuid=True), ForeignKey("chat_threads.id", ondelete="CASCADE"), nullable=False),
    Column("role", Text, nullable=False),  # user or assistant
    Column("content", Text, nullable=False),
    Column("agents", ARRAY(Text), nullable=False, server_default="{}"),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Index("ix_chat_messages_thread", "chat_thread_id", "id"),
)
