"""Every table in one place.

Importing this module registers all tables on the shared `metadata`, which Alembic
and the test cleanup need. A new entity's model.py must be added here.
"""

from sqlalchemy import Column, String, Table, Text
from sqlalchemy.dialects.postgresql import UUID

from app.app_settings.model import app_settings
from app.auth.model import email_tokens
from app.bank.model import banks
from app.chat.threads.model import chat_messages, chat_threads
from app.core.database import metadata
from app.email.model import email_jobs
from app.entry_tag.model import expense_entry_tags
from app.expense.model import expense_entries, expense_entry_tag_links, expenses
from app.ingest.model import ingest_tokens, pending_transactions
from app.oauth.model import oauth_clients, oauth_codes, oauth_tokens
from app.user.model import users
from app.user_preference.model import user_preferences

# Left over from the one-time MongoDB migration (scripts/migrate_mongo_to_pg.py).
_migration_id_map = Table(
    "_migration_id_map",
    metadata,
    Column("collection", Text, primary_key=True),
    Column("old_id", String(24), primary_key=True),
    Column("new_id", UUID(as_uuid=True), nullable=False),
)

__all__ = [
    "metadata",
    "_migration_id_map",
    "users",
    "banks",
    "expense_entry_tags",
    "expenses",
    "expense_entries",
    "expense_entry_tag_links",
    "ingest_tokens",
    "pending_transactions",
    "user_preferences",
    "app_settings",
    "oauth_clients",
    "oauth_codes",
    "oauth_tokens",
    "email_tokens",
    "email_jobs",
    "chat_threads",
    "chat_messages",
]
