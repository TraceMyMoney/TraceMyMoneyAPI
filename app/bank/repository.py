import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bank.model import banks


class BankRepository:
    """Queries for `banks`. Never commits: the calling service does."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def insert(self, values: dict) -> None:
        await self.db.execute(banks.insert().values(**values))

    async def list_for_user(self, user_id: uuid.UUID, bank_id: uuid.UUID | None = None, name: str | None = None):
        query = select(banks).where(banks.c.user_id == user_id)
        if bank_id:
            query = query.where(banks.c.id == bank_id)
        if name:
            query = query.where(banks.c.name == name)
        return (await self.db.execute(query)).mappings().all()

    async def list_names(self, user_id: uuid.UUID):
        """Just id and name, for matching an SMS to an account."""
        return (await self.db.execute(select(banks.c.id, banks.c.name).where(banks.c.user_id == user_id))).mappings().all()

    async def get(self, user_id: uuid.UUID, bank_id: uuid.UUID):
        result = await self.db.execute(select(banks).where(banks.c.id == bank_id, banks.c.user_id == user_id))
        return result.mappings().first()

    async def get_any_owner(self, bank_id: uuid.UUID):
        """Finds a bank WITHOUT checking who owns it. Prefer `get`."""
        return (await self.db.execute(select(banks).where(banks.c.id == bank_id))).mappings().first()

    async def update(self, user_id: uuid.UUID, bank_id: uuid.UUID, values: dict):
        result = await self.db.execute(
            banks.update()
            .where(banks.c.id == bank_id, banks.c.user_id == user_id)
            .values(**values)
            .returning(*banks.c)
        )
        return result.mappings().first()

    async def delete(self, user_id: uuid.UUID, bank_id: uuid.UUID) -> int:
        result = await self.db.execute(banks.delete().where(banks.c.id == bank_id, banks.c.user_id == user_id))
        return result.rowcount

    async def change_balance(
        self, user_id: uuid.UUID, bank_id: uuid.UUID, amount_change: float, disbursed_change: float, now: datetime
    ):
        result = await self.db.execute(
            banks.update()
            .where(banks.c.id == bank_id, banks.c.user_id == user_id)
            .values(
                current_balance=banks.c.current_balance + amount_change,
                total_disbursed_till_now=banks.c.total_disbursed_till_now + disbursed_change,
                updated_at=now,
            )
            .returning(*banks.c)
        )
        return result.mappings().first()

    async def record_spend(self, bank_id: uuid.UUID, amount: float, updated_at: datetime | None = None) -> None:
        """Take `amount` out of the balance and add it to the disbursed total.
        A negative amount puts money back (a credit, or a deleted expense)."""
        values = {
            "current_balance": banks.c.current_balance - amount,
            "total_disbursed_till_now": banks.c.total_disbursed_till_now + amount,
        }
        if updated_at is not None:
            values["updated_at"] = updated_at
        await self.db.execute(banks.update().where(banks.c.id == bank_id).values(**values))
