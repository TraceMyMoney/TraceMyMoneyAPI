"""Database table: email_tokens."""

from sqlalchemy import Column, DateTime, ForeignKey, Index, String, Table, func
from sqlalchemy.dialects.postgresql import UUID

from app.core.database import metadata, uuid_pk

# One-time verify-email / reset-password links. Only the sha256 hash is stored.
email_tokens = Table(
    "email_tokens",
    metadata,
    uuid_pk(),
    Column("user_id", UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("purpose", String(20), nullable=False),  # "verify" | "reset"
    Column("token_hash", String(64), nullable=False, unique=True),
    Column("expires_at", DateTime(timezone=True), nullable=False),
    Column("used_at", DateTime(timezone=True)),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Index("ix_email_tokens_user_purpose", "user_id", "purpose"),
)
