"""Database table: user_preferences."""

from sqlalchemy import ARRAY, Boolean, Column, DateTime, ForeignKey, Integer, Numeric, Table, func
from sqlalchemy.dialects.postgresql import UUID

from app.core.database import metadata, uuid_pk

user_preferences = Table(
    "user_preferences",
    metadata,
    uuid_pk(),
    Column("user_id", UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True),
    Column("page_size", Integer, nullable=False, server_default="5"),
    Column("is_dark_mode", Boolean, nullable=False, server_default="false"),
    Column("privacy_mode_enabled", Boolean, nullable=False, server_default="false"),
    Column("banks_display_order", ARRAY(UUID(as_uuid=True)), nullable=False, server_default="{}"),
    Column("default_excluded_tags", ARRAY(UUID(as_uuid=True)), nullable=False, server_default="{}"),
    # Max total debit spend per calendar day before the UI marks the day red. NULL = no limit.
    Column("daily_expense_limit", Numeric(18, 2), nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)
