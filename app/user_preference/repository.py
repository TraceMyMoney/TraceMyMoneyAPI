import uuid

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.user_preference.model import user_preferences


class UserPreferenceRepository:
    """Queries for `user_preferences`. Never commits: the calling service does."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def get(self, user_id: uuid.UUID):
        result = await self.db.execute(select(user_preferences).where(user_preferences.c.user_id == user_id))
        return result.mappings().first()

    async def insert(self, values: dict):
        result = await self.db.execute(user_preferences.insert().values(**values).returning(*user_preferences.c))
        return result.mappings().first()

    async def upsert(self, user_id: uuid.UUID, update_data: dict):
        """Update the row, or create it with table defaults for anything unset."""
        stmt = pg_insert(user_preferences).values(id=uuid.uuid4(), user_id=user_id, **update_data)
        stmt = stmt.on_conflict_do_update(
            index_elements=[user_preferences.c.user_id],
            set_=dict(update_data),
        ).returning(*user_preferences.c)
        return (await self.db.execute(stmt)).mappings().first()

    async def remove_excluded_tag(self, user_id: uuid.UUID, tag_id: uuid.UUID) -> None:
        """Drop a tag from `default_excluded_tags` (that array has no foreign key)."""
        await self.db.execute(
            update(user_preferences)
            .where(user_preferences.c.user_id == user_id)
            .values(default_excluded_tags=func.array_remove(user_preferences.c.default_excluded_tags, tag_id))
        )
