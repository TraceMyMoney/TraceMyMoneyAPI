"""Database table: banks."""

from sqlalchemy import Column, DateTime, ForeignKey, Numeric, String, Table, func
from sqlalchemy.dialects.postgresql import UUID

from app.core.database import metadata, uuid_pk

banks = Table(
    "banks",
    metadata,
    uuid_pk(),
    Column("user_id", UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("name", String(20), nullable=False),
    Column("initial_balance", Numeric(18, 2), nullable=False, server_default="0"),
    Column("current_balance", Numeric(18, 2), nullable=False, server_default="0"),
    Column("total_disbursed_till_now", Numeric(18, 2), nullable=False, server_default="0"),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)
