"""Database tables: expenses, expense_entries, expense_entry_tag_links."""

from sqlalchemy import Column, DateTime, ForeignKey, Integer, Numeric, Table, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID

from app.core.database import metadata, uuid_pk

expenses = Table(
    "expenses",
    metadata,
    uuid_pk(),
    Column("user_id", UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("bank_id", UUID(as_uuid=True), ForeignKey("banks.id", ondelete="CASCADE"), nullable=False),
    Column("bank_name", Text, nullable=False),
    Column("day", Text, nullable=False),
    Column("expense_total", Numeric(18, 2), nullable=False, server_default="0"),
    Column("remaining_amount_till_now", Numeric(18, 2), nullable=False, server_default="0"),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    UniqueConstraint("bank_id", "user_id", "created_at", name="uq_expenses_bank_user_created_at"),
)

expense_entries = Table(
    "expense_entries",
    metadata,
    uuid_pk(),
    Column("ee_id", Text, nullable=False, unique=True),
    Column("expense_id", UUID(as_uuid=True), ForeignKey("expenses.id", ondelete="CASCADE"), nullable=False),
    Column("amount", Numeric(18, 2), nullable=False),
    Column("description", Text, nullable=False, server_default=""),
    Column("expense_entry_type", Text, nullable=False, server_default="expense"),
    Column("position", Integer, nullable=False, server_default="0"),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

expense_entry_tag_links = Table(
    "expense_entry_tag_links",
    metadata,
    Column(
        "expense_entry_id",
        UUID(as_uuid=True),
        ForeignKey("expense_entries.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "tag_id",
        UUID(as_uuid=True),
        ForeignKey("expense_entry_tags.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)
