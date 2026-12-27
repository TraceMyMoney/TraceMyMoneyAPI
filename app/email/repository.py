import uuid
from datetime import datetime

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.email.model import email_jobs

_CLAIM_SQL = text(
    """
    UPDATE email_jobs
       SET status = 'sending',
           attempts = attempts + 1,
           run_after = :lease_until
     WHERE id IN (
            SELECT id FROM email_jobs
             WHERE status IN ('pending', 'sending') AND run_after <= :now
             ORDER BY run_after
             LIMIT :limit
               FOR UPDATE SKIP LOCKED
     )
 RETURNING id, user_id, kind, payload, attempts
    """
)


class EmailJobRepository:
    """Queries for `email_jobs`. Never commits: the caller does."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def insert(self, values: dict) -> None:
        await self.db.execute(email_jobs.insert().values(**values))

    async def count_since(self, user_id: uuid.UUID, kind: str, since: datetime) -> int:
        """How many jobs of this kind the user queued after `since`."""
        result = await self.db.execute(
            select(func.count())
            .select_from(email_jobs)
            .where(email_jobs.c.user_id == user_id, email_jobs.c.kind == kind, email_jobs.c.created_at > since)
        )
        return result.scalar_one()

    async def claim_due(self, now: datetime, lease_until: datetime, limit: int):
        """Atomically take due jobs. SKIP LOCKED: two workers never get the same one."""
        result = await self.db.execute(_CLAIM_SQL, {"now": now, "lease_until": lease_until, "limit": limit})
        return result.mappings().all()

    async def update(self, job_id: uuid.UUID, values: dict) -> None:
        await self.db.execute(email_jobs.update().where(email_jobs.c.id == job_id).values(**values))
