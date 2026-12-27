"""Database table: app_settings."""

from sqlalchemy import Column, DateTime, ForeignKey, Table, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID

from app.core.database import metadata

# Generic admin-editable key/value settings store (active LLM provider/
# model, feature flags, etc.) - see app/app_settings/service.py.
# A handful of named keys, not a per-row-per-setting table, since each
# setting is really a small JSON object (e.g. ai_config bundles provider +
# model + generation params together) read/written as a unit.
app_settings = Table(
    "app_settings",
    metadata,
    Column("key", Text, primary_key=True),
    Column("value", JSONB, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_by", UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
)
