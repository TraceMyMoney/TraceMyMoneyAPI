import uuid
from datetime import datetime

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.model import email_tokens


class EmailTokenRepository:
    """Queries for `email_tokens`. Never commits: the calling service does."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def retire_unused(self, user_id: uuid.UUID, purpose: str, now: datetime) -> None:
        await self.db.execute(
            text("UPDATE email_tokens SET used_at = :now WHERE user_id = :uid AND purpose = :p AND used_at IS NULL"),
            {"now": now, "uid": user_id, "p": purpose},
        )

    async def insert(self, user_id: uuid.UUID, purpose: str, token_hash: str, expires_at: datetime) -> None:
        await self.db.execute(
            email_tokens.insert().values(
                id=uuid.uuid4(), user_id=user_id, purpose=purpose, token_hash=token_hash, expires_at=expires_at
            )
        )

    async def consume(self, token_hash: str, purpose: str, now: datetime) -> uuid.UUID | None:
        """Atomically use a token. Returns the user id, or None if it is unknown,
        expired, already used, or for a different purpose."""
        row = (
            await self.db.execute(
                text(
                    """
                    UPDATE email_tokens SET used_at = :now
                     WHERE token_hash = :h AND purpose = :p AND used_at IS NULL AND expires_at > :now
                 RETURNING user_id
                    """
                ),
                {"now": now, "h": token_hash, "p": purpose},
            )
        ).first()
        return row[0] if row else None

    async def user_of_used_token(self, token_hash: str, purpose: str) -> uuid.UUID | None:
        """The user id behind a token that exists but was already used (expiry is
        not checked on purpose: this only keeps a double-clicked link friendly)."""
        row = (
            await self.db.execute(
                select(email_tokens.c.user_id).where(
                    email_tokens.c.token_hash == token_hash,
                    email_tokens.c.purpose == purpose,
                    email_tokens.c.used_at.is_not(None),
                )
            )
        ).first()
        return row[0] if row else None
