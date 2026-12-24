import uuid
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.bank.repository import BankRepository
from app.bank.schema import BankCreate, BankModel, BankUpdate
from app.core.dates import parse_date_string, to_utc_aware
from app.core.ids import is_valid_id


def _to_model(row) -> BankModel:
    return BankModel(**{**row, "_id": str(row["id"]), "user_id": str(row["user_id"])})


class BankService:
    """Service for bank-related business logic."""

    def __init__(self, db: AsyncSession):
        self.db = db
        self.repo = BankRepository(db)

    async def create_bank(self, user_id: str, bank_data: BankCreate) -> BankModel:
        """Create a new bank."""
        bank_dict = bank_data.model_dump(exclude={"created_at"})

        if bank_data.created_at:
            try:
                created_at = to_utc_aware(parse_date_string(bank_data.created_at))
            except Exception:
                created_at = datetime.now(timezone.utc)
        else:
            created_at = datetime.now(timezone.utc)

        new_id = uuid.uuid4()
        values = {
            "id": new_id,
            "user_id": uuid.UUID(user_id),
            **bank_dict,
            "created_at": created_at,
            "updated_at": datetime.now(timezone.utc),
        }
        await self.repo.insert(values)
        await self.db.commit()

        return BankModel(**{**values, "_id": str(new_id), "user_id": user_id})

    async def get_banks(self, user_id: str, bank_id: str | None = None, name: str | None = None) -> list[BankModel]:
        """Get banks for a user with optional filters."""
        bank_uuid = uuid.UUID(bank_id) if bank_id and is_valid_id(bank_id) else None
        return [_to_model(row) for row in await self.repo.list_for_user(uuid.UUID(user_id), bank_uuid, name)]

    async def get_bank_by_id(self, user_id: str, bank_id: str) -> BankModel | None:
        """Get a specific bank."""
        if not is_valid_id(bank_id):
            return None
        row = await self.repo.get(uuid.UUID(user_id), uuid.UUID(bank_id))
        return _to_model(row) if row else None

    async def update_bank(self, user_id: str, bank_id: str, bank_data: BankUpdate) -> BankModel | None:
        """Update a bank."""
        if not is_valid_id(bank_id):
            return None

        update_data = bank_data.model_dump(exclude_unset=True)
        update_data["updated_at"] = datetime.now(timezone.utc)

        row = await self.repo.update(uuid.UUID(user_id), uuid.UUID(bank_id), update_data)
        await self.db.commit()
        return _to_model(row) if row else None

    async def delete_bank(self, user_id: str, bank_id: str) -> bool:
        """
        Delete a bank and all associated expenses.

        Expense deletion is now handled by `ON DELETE CASCADE` on
        expenses.bank_id (see alembic/versions/330acedcd320_initial_schema.py),
        fixing the Mongo-era bug where BankService deleted from the wrong
        collection (`db.expenses`) and orphaned expenses (PLAN.md bug #2).
        """
        if not is_valid_id(bank_id):
            return False

        deleted = await self.repo.delete(uuid.UUID(user_id), uuid.UUID(bank_id))
        await self.db.commit()
        return deleted > 0

    async def update_bank_balance(
        self, user_id: str, bank_id: str, amount_change: float, disbursed_change: float
    ) -> BankModel | None:
        """Update bank balance and total disbursed."""
        if not is_valid_id(bank_id):
            return None

        row = await self.repo.change_balance(
            uuid.UUID(user_id), uuid.UUID(bank_id), amount_change, disbursed_change, datetime.now(timezone.utc)
        )
        await self.db.commit()
        return _to_model(row) if row else None
