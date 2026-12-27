import uuid
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.ingest.model import ingest_tokens, pending_transactions


class IngestRepository:
    """Queries for `ingest_tokens` and `pending_transactions`. Never commits:
    the calling service does."""

    def __init__(self, db: AsyncSession):
        self.db = db

    # ── token ───────────────────────────────────────────────────────────
    async def upsert_token(self, user_id: uuid.UUID, token_hash: str, now: datetime) -> None:
        stmt = pg_insert(ingest_tokens).values(id=uuid.uuid4(), user_id=user_id, token_hash=token_hash, created_at=now)
        stmt = stmt.on_conflict_do_update(
            index_elements=[ingest_tokens.c.user_id],
            set_={"token_hash": token_hash, "created_at": now, "last_used_at": None},
        )
        await self.db.execute(stmt)

    async def delete_token(self, user_id: uuid.UUID) -> int:
        return (await self.db.execute(ingest_tokens.delete().where(ingest_tokens.c.user_id == user_id))).rowcount

    async def get_token(self, user_id: uuid.UUID):
        result = await self.db.execute(select(ingest_tokens).where(ingest_tokens.c.user_id == user_id))
        return result.mappings().first()

    async def get_token_by_hash(self, token_hash: str):
        result = await self.db.execute(select(ingest_tokens).where(ingest_tokens.c.token_hash == token_hash))
        return result.mappings().first()

    async def set_auto_add(self, user_id: uuid.UUID, enabled: bool) -> int:
        result = await self.db.execute(
            update(ingest_tokens).where(ingest_tokens.c.user_id == user_id).values(auto_add=enabled)
        )
        return result.rowcount

    async def get_auto_add(self, user_id: uuid.UUID) -> bool | None:
        return (await self.db.execute(select(ingest_tokens.c.auto_add).where(ingest_tokens.c.user_id == user_id))).scalar()

    async def touch_token(self, token_id: uuid.UUID, now: datetime) -> None:
        await self.db.execute(update(ingest_tokens).where(ingest_tokens.c.id == token_id).values(last_used_at=now))

    # ── pending transactions ────────────────────────────────────────────
    async def insert_pending(self, values: dict) -> None:
        await self.db.execute(pending_transactions.insert().values(**values))

    async def get_pending(self, user_id: uuid.UUID, pending_id: uuid.UUID):
        result = await self.db.execute(
            select(pending_transactions).where(
                pending_transactions.c.id == pending_id, pending_transactions.c.user_id == user_id
            )
        )
        return result.mappings().first()

    async def list_pending(self, user_id: uuid.UUID, status: str):
        result = await self.db.execute(
            select(pending_transactions)
            .where(pending_transactions.c.user_id == user_id, pending_transactions.c.status == status)
            .order_by(pending_transactions.c.txn_date.desc(), pending_transactions.c.created_at.desc())
        )
        return result.mappings().all()

    async def update_pending(self, pending_id: uuid.UUID, values: dict) -> None:
        await self.db.execute(
            update(pending_transactions).where(pending_transactions.c.id == pending_id).values(**values)
        )
