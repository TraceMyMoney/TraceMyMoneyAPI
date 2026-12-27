import uuid
from datetime import datetime

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.user.model import users


class UserRepository:
    """Queries for `users`. Never commits: the calling service does."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def insert(self, values: dict) -> None:
        await self.db.execute(users.insert().values(**values))

    async def exists(self, email: str, username: str) -> bool:
        result = await self.db.execute(select(users).where(or_(users.c.email == email, users.c.username == username)))
        return result.first() is not None

    async def get(self, user_id: uuid.UUID):
        return (await self.db.execute(select(users).where(users.c.id == user_id))).mappings().first()

    async def get_by_email(self, email: str):
        return (await self.db.execute(select(users).where(users.c.email == email))).mappings().first()

    async def get_by_email_ignoring_case(self, email: str):
        result = await self.db.execute(select(users).where(func.lower(users.c.email) == email.strip().lower()))
        return result.mappings().first()

    async def get_by_username(self, username: str):
        return (await self.db.execute(select(users).where(users.c.username == username))).mappings().first()

    async def get_email(self, user_id: uuid.UUID) -> str | None:
        """The user's address, or None if the user no longer exists."""
        return (await self.db.execute(select(users.c.email).where(users.c.id == user_id))).scalar()

    async def username_taken(self, username: str, by_other_than: uuid.UUID) -> bool:
        result = await self.db.execute(
            select(users.c.id).where(users.c.username == username, users.c.id != by_other_than)
        )
        return result.first() is not None

    async def email_taken(self, email: str, by_other_than: uuid.UUID) -> bool:
        result = await self.db.execute(select(users.c.id).where(users.c.email == email, users.c.id != by_other_than))
        return result.first() is not None

    async def update(self, user_id: uuid.UUID, values: dict):
        result = await self.db.execute(
            users.update().where(users.c.id == user_id).values(**values).returning(*users.c)
        )
        return result.mappings().first()

    async def page(self, limit: int, offset: int, search: str | None = None):
        """(rows, total) with the newest users first. `total` counts every match."""
        stmt = select(users)
        count_stmt = select(func.count()).select_from(users)
        if search:
            like = f"%{search}%"
            cond = or_(users.c.username.ilike(like), users.c.email.ilike(like))
            stmt = stmt.where(cond)
            count_stmt = count_stmt.where(cond)

        total = (await self.db.execute(count_stmt)).scalar_one()
        result = await self.db.execute(stmt.order_by(users.c.created_at.desc()).limit(limit).offset(offset))
        return result.mappings().all(), total

    async def is_email_verified(self, user_id: uuid.UUID) -> bool:
        result = await self.db.execute(select(users.c.email_verified_at).where(users.c.id == user_id))
        return result.scalar() is not None

    async def mark_email_verified(self, user_id: uuid.UUID, now: datetime) -> None:
        await self.db.execute(
            users.update()
            .where(users.c.id == user_id, users.c.email_verified_at.is_(None))
            .values(email_verified_at=now, updated_at=now)
        )

    async def set_password_and_verify(self, user_id: uuid.UUID, password_hash: str, now: datetime) -> None:
        """Password reset: also verifies the email, unless it already was."""
        await self.db.execute(
            users.update()
            .where(users.c.id == user_id)
            .values(
                password=password_hash,
                email_verified_at=func.coalesce(users.c.email_verified_at, now),
                updated_at=now,
            )
        )
