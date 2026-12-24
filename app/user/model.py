"""Database table: users."""

from sqlalchemy import Boolean, Column, DateTime, Table, Text, func

from app.core.database import metadata, uuid_pk

users = Table(
    "users",
    metadata,
    uuid_pk(),
    Column("username", Text, nullable=False, unique=True),
    Column("email", Text, nullable=False, unique=True),
    Column("password", Text, nullable=False),
    Column("is_subscribed_to_emails", Boolean, nullable=False, server_default="true"),
    Column("is_admin", Boolean, nullable=False, server_default="false"),
    Column("chatbot_enabled", Boolean, nullable=False, server_default="false"),
    Column("is_disabled", Boolean, nullable=False, server_default="false"),
    # NULL until the user clicks the confirm-email link (see email_tokens).
    Column("email_verified_at", DateTime(timezone=True)),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)
