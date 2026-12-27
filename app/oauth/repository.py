import uuid
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.oauth.model import oauth_clients, oauth_codes, oauth_tokens
from app.user.model import users


class OAuthRepository:
    """Queries for the OAuth tables. Never commits: the calling service does."""

    def __init__(self, db: AsyncSession):
        self.db = db

    # ── clients ─────────────────────────────────────────────────────────
    async def upsert_client(self, client_id: str, client_name: str, redirect_uris: list[str]) -> None:
        stmt = pg_insert(oauth_clients).values(
            id=uuid.uuid4(), client_id=client_id, client_name=client_name, redirect_uris=redirect_uris
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=[oauth_clients.c.client_id],
            set_={"client_name": client_name, "redirect_uris": redirect_uris},
        )
        await self.db.execute(stmt)

    async def get_client(self, client_id: str):
        result = await self.db.execute(select(oauth_clients).where(oauth_clients.c.client_id == client_id))
        return result.mappings().first()

    # ── codes ───────────────────────────────────────────────────────────
    async def insert_code(self, values: dict) -> None:
        await self.db.execute(oauth_codes.insert().values(id=uuid.uuid4(), **values))

    async def consume_code(self, raw_code: str):
        """Atomically mark a code used, so two exchanges of it cannot both succeed."""
        result = await self.db.execute(
            update(oauth_codes)
            .where(oauth_codes.c.code == raw_code, oauth_codes.c.used.is_(False))
            .values(used=True)
            .returning(oauth_codes)
        )
        return result.mappings().first()

    # ── tokens ──────────────────────────────────────────────────────────
    async def insert_token(self, values: dict) -> None:
        await self.db.execute(oauth_tokens.insert().values(id=uuid.uuid4(), **values))

    async def get_token_with_user(self, token_hash: str):
        result = await self.db.execute(
            select(oauth_tokens, users.c.username, users.c.email, users.c.is_disabled)
            .join(users, users.c.id == oauth_tokens.c.user_id)
            .where(oauth_tokens.c.token_hash == token_hash)
        )
        return result.mappings().first()

    async def touch_token(self, token_id: uuid.UUID, now: datetime) -> None:
        await self.db.execute(update(oauth_tokens).where(oauth_tokens.c.id == token_id).values(last_used_at=now))

    async def list_live_tokens(self, user_id: uuid.UUID, now: datetime):
        result = await self.db.execute(
            select(oauth_tokens, oauth_clients.c.client_name)
            .join(oauth_clients, oauth_clients.c.id == oauth_tokens.c.client_id)
            .where(
                oauth_tokens.c.user_id == user_id,
                oauth_tokens.c.revoked.is_(False),
                oauth_tokens.c.expires_at > now,
            )
            .order_by(oauth_tokens.c.created_at.desc())
        )
        return result.mappings().all()

    async def revoke_token(self, user_id: uuid.UUID, token_id: uuid.UUID) -> int:
        result = await self.db.execute(
            update(oauth_tokens)
            .where(oauth_tokens.c.id == token_id, oauth_tokens.c.user_id == user_id, oauth_tokens.c.revoked.is_(False))
            .values(revoked=True)
        )
        return result.rowcount
