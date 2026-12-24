"""Database table: email_jobs."""

from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, Table, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID

from app.core.database import metadata, uuid_pk

# The email outbox: handlers INSERT, the background worker sends.
email_jobs = Table(
    "email_jobs",
    metadata,
    uuid_pk(),
    Column("user_id", UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("kind", String(30), nullable=False),  # verify_email | reset_password | expense_report
    Column("payload", JSONB, nullable=False, server_default="{}"),
    Column("status", String(10), nullable=False, server_default="pending"),  # pending|sending|sent|failed
    Column("attempts", Integer, nullable=False, server_default="0"),
    Column("run_after", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("last_error", Text),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("sent_at", DateTime(timezone=True)),
    Index("ix_email_jobs_due", "status", "run_after"),
)
