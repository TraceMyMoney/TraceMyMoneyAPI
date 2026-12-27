import uuid
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import is_valid_id
from app.core.security import get_password_hash, verify_password
from app.user.repository import UserRepository
from app.user.schema import UserCreate, UserModel, UserUpdate


class UserService:
    """Service for user-related business logic."""

    def __init__(self, db: AsyncSession):
        self.db = db
        self.repo = UserRepository(db)

    async def create_user(self, user_data: UserCreate) -> UserModel:
        """Create a new user."""
        if await self.repo.exists(user_data.email, user_data.username):
            raise ValueError("User already exists either with given username or email")

        now = datetime.now(timezone.utc)
        new_id = uuid.uuid4()
        values = {
            "id": new_id,
            "username": user_data.username,
            "email": user_data.email,
            "password": get_password_hash(user_data.password),
            "is_subscribed_to_emails": user_data.is_subscribed_to_emails,
            "created_at": now,
            "updated_at": now,
        }
        await self.repo.insert(values)
        await self.db.commit()

        return UserModel(**{**values, "_id": str(new_id)})

    async def get_user_by_id(self, user_id: str) -> UserModel | None:
        """Get user by ID."""
        if not is_valid_id(user_id):
            return None

        row = await self.repo.get(uuid.UUID(user_id))
        if row:
            return UserModel(**{**row, "_id": str(row["id"])})
        return None

    async def get_email(self, user_id: str) -> str | None:
        """Just the user's address, or None if the user does not exist."""
        if not is_valid_id(user_id):
            return None
        return await self.repo.get_email(uuid.UUID(user_id))

    async def get_user_by_email(self, email: str) -> UserModel | None:
        """Get user by email."""
        row = await self.repo.get_by_email(email)
        if row:
            return UserModel(**{**row, "_id": str(row["id"])})
        return None

    async def get_user_by_username(self, username: str) -> UserModel | None:
        """Get user by username."""
        row = await self.repo.get_by_username(username)
        if row:
            return UserModel(**{**row, "_id": str(row["id"])})
        return None

    async def update_user(self, user_id: str, user_data: UserUpdate) -> UserModel | None:
        """Update user."""
        if not is_valid_id(user_id):
            return None

        update_data = user_data.model_dump(exclude_unset=True)

        if "password" in update_data:
            update_data["password"] = get_password_hash(update_data.pop("password"))

        update_data["updated_at"] = datetime.now(timezone.utc)

        row = await self.repo.update(uuid.UUID(user_id), update_data)
        await self.db.commit()

        if row:
            return UserModel(**{**row, "_id": str(row["id"])})
        return None

    async def update_profile(self, user_id: str, username: str | None, email: str | None) -> UserModel:
        """Change a user's own username / email, keeping both unique."""
        values: dict = {}
        if username is not None:
            if await self.repo.username_taken(username, by_other_than=uuid.UUID(user_id)):
                raise ValueError("That username is already taken")
            values["username"] = username
        if email is not None:
            if await self.repo.email_taken(email, by_other_than=uuid.UUID(user_id)):
                raise ValueError("That email is already in use")
            values["email"] = email
        if values:
            values["updated_at"] = datetime.now(timezone.utc)
            await self.repo.update(uuid.UUID(user_id), values)
            await self.db.commit()
        return await self.get_user_by_id(user_id)

    async def change_password(self, user_id: str, current_password: str, new_password: str) -> None:
        user = await self.get_user_by_id(user_id)
        if not user or not verify_password(current_password, user.password):
            raise ValueError("Current password is incorrect")
        await self.repo.update(
            uuid.UUID(user_id),
            {"password": get_password_hash(new_password), "updated_at": datetime.now(timezone.utc)},
        )
        await self.db.commit()

    async def list_all_users(
        self, page_number: int = 1, per_page: int = 5, search: str | None = None
    ) -> tuple[list[dict], int]:
        """Paginated user list - admin dashboard only (see
        app/user/router.py). Returns raw rows, not UserModel -
        some legacy/migrated accounts (e.g. a 3-char username) don't meet
        UserModel's current validators, which would otherwise make the
        whole listing 500 just because one old row fails validation on
        construction; the admin schema (AdminUserItem) has no such
        constraint. Returns (rows, total_count) - total reflects the
        search filter, not the whole table, so the UI can page through
        just the matching set."""
        skip = max(0, (page_number - 1) * per_page)
        rows, total = await self.repo.page(per_page, skip, search.strip() if search else None)
        return [{**row, "id": str(row["id"])} for row in rows], total

    async def set_chatbot_enabled(self, user_id: str, enabled: bool) -> dict | None:
        """Grant/revoke one user's access to the AI chatbot - admin-only.
        Returns a raw row for the same reason as list_all_users above."""
        return await self._update_flag(user_id, chatbot_enabled=enabled)

    async def set_is_admin(self, user_id: str, is_admin: bool) -> dict | None:
        """Grant/revoke admin access - admin-only. Deliberately doesn't stop
        an admin from revoking their own access (no extra special-casing);
        if that locks everyone out, it's recoverable directly in the DB,
        same as any other misconfiguration."""
        return await self._update_flag(user_id, is_admin=is_admin)

    async def set_is_disabled(self, user_id: str, is_disabled: bool) -> dict | None:
        """Lock/unlock a user's account entirely - admin-only. Enforced on
        every authenticated request (app/core/deps.get_current_user), not
        just login, so disabling takes effect immediately even for an
        already-logged-in session."""
        return await self._update_flag(user_id, is_disabled=is_disabled)

    async def _update_flag(self, user_id: str, **values) -> dict | None:
        if not is_valid_id(user_id):
            return None
        row = await self.repo.update(uuid.UUID(user_id), {**values, "updated_at": datetime.now(timezone.utc)})
        await self.db.commit()
        if row:
            return {**row, "id": str(row["id"])}
        return None

    async def authenticate_user(self, username: str, password: str) -> UserModel | None:
        """Authenticate user by username and password."""
        user = await self.get_user_by_username(username)
        if not user:
            return None
        if not verify_password(password, user.password):
            return None
        return user
