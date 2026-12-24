import uuid
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.user_preference.repository import UserPreferenceRepository
from app.user_preference.schema import UserPreferenceModel, UserPreferenceUpdate


def _to_model(row) -> UserPreferenceModel:
    return UserPreferenceModel(**{**row, "_id": str(row["id"])})


class UserPreferenceService:
    """Service for user preference-related business logic."""

    def __init__(self, db: AsyncSession):
        self.db = db
        self.repo = UserPreferenceRepository(db)

    async def get_or_create_preferences(self, user_id: str) -> UserPreferenceModel:
        """Get user preferences or create default if doesn't exist."""
        row = await self.repo.get(uuid.UUID(user_id))

        if not row:
            now = datetime.now(timezone.utc)
            row = await self.repo.insert(
                {
                    "id": uuid.uuid4(),
                    "user_id": uuid.UUID(user_id),
                    "page_size": 5,
                    "is_dark_mode": False,
                    "privacy_mode_enabled": False,
                    "banks_display_order": [],
                    "created_at": now,
                    "updated_at": now,
                }
            )
            await self.db.commit()

        return _to_model(row)

    async def update_preferences(self, user_id: str, pref_data: UserPreferenceUpdate) -> UserPreferenceModel:
        """Update user preferences (upserts, defaulting any unset column per the table schema)."""
        update_data = pref_data.model_dump(exclude_unset=True)
        update_data["updated_at"] = datetime.now(timezone.utc)
        for key in ("banks_display_order", "default_excluded_tags"):
            if update_data.get(key) is not None:
                update_data[key] = [uuid.UUID(str(i)) for i in update_data[key]]
            elif key in update_data:
                del update_data[key]  # explicit null = leave unchanged

        row = await self.repo.upsert(uuid.UUID(user_id), update_data)
        await self.db.commit()

        if row:
            return _to_model(row)
        return await self.get_or_create_preferences(user_id)
