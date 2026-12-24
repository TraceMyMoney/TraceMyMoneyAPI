import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.app_settings.model import app_settings


class AppSettingsRepository:
    """Queries for `app_settings`. Never commits: the calling service does."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def get(self, key: str):
        result = await self.db.execute(select(app_settings).where(app_settings.c.key == key))
        return result.mappings().first()

    async def upsert(self, key: str, value: dict, updated_by: uuid.UUID | None, now: datetime) -> None:
        stmt = pg_insert(app_settings).values(key=key, value=value, updated_at=now, updated_by=updated_by)
        stmt = stmt.on_conflict_do_update(
            index_elements=[app_settings.c.key],
            set_={
                "value": stmt.excluded.value,
                "updated_at": stmt.excluded.updated_at,
                "updated_by": stmt.excluded.updated_by,
            },
        )
        await self.db.execute(stmt)
