import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import is_valid_id
from app.core.jev_insights import suggest_tag
from app.entry_tag.repository import EntryTagRepository
from app.entry_tag.schema import EntryTagCreate, EntryTagUpdate, ExpenseEntryTagModel, normalize_tag_name
from app.user_preference.repository import UserPreferenceRepository


class EntryTagService:
    """Service for expense entry tag-related business logic."""

    def __init__(self, db: AsyncSession):
        self.db = db
        self.repo = EntryTagRepository(db)
        self.preference_repo = UserPreferenceRepository(db)

    @staticmethod
    def _to_model(row, entry_count: int = 0) -> ExpenseEntryTagModel:
        data = {k: v for k, v in dict(row).items() if k != "entry_count"}
        return ExpenseEntryTagModel(**{**data, "_id": str(row["id"]), "entry_count": entry_count})

    async def create_tag(self, user_id: str, tag_data: EntryTagCreate) -> ExpenseEntryTagModel:
        """Create a new entry tag (name saved as 'Capitalized first letter')."""
        name = normalize_tag_name(tag_data.name)
        if not name:
            raise ValueError("Tag name cannot be empty")
        if await self.repo.name_taken(uuid.UUID(user_id), name):
            raise ValueError(f"Tag with name '{name}' already exists")

        new_id = uuid.uuid4()
        values = {
            "id": new_id,
            "user_id": uuid.UUID(user_id),
            "name": name,
            "created_at": datetime.now(timezone.utc),
        }
        await self.repo.insert(values)
        await self.db.commit()

        return ExpenseEntryTagModel(**{**values, "_id": str(new_id)})

    async def get_tags(self, user_id: str) -> list[ExpenseEntryTagModel]:
        """Get all tags for a user with usage counts, sorted by name (case-insensitive)."""
        return [self._to_model(row, row["entry_count"]) for row in await self.repo.list_for_user(uuid.UUID(user_id))]

    async def get_tag_by_id(self, user_id: str, tag_id: str) -> ExpenseEntryTagModel | None:
        """Get a specific tag (with its usage count)."""
        if not is_valid_id(tag_id):
            return None

        row = await self.repo.get(uuid.UUID(user_id), uuid.UUID(tag_id))
        return self._to_model(row, row["entry_count"]) if row else None

    async def get_tag_by_name(self, user_id: str, name: str) -> ExpenseEntryTagModel | None:
        """Find one of the user's tags by name, ignoring case and extra spaces.
        Shared by the MCP and chatbot tools, which refer to tags by name."""
        wanted = " ".join(name.split()).lower()
        if not wanted:
            return None
        row = await self.repo.get_by_lower_name(uuid.UUID(user_id), wanted)
        return self._to_model(row, row["entry_count"]) if row else None

    async def update_tag(self, user_id: str, tag_id: str, tag_data: EntryTagUpdate) -> ExpenseEntryTagModel | None:
        """Rename a tag. Returns None if it does not exist (or is not the
        user's); raises ValueError if the new name clashes with another tag."""
        if not is_valid_id(tag_id):
            return None

        name = normalize_tag_name(tag_data.name)
        if not name:
            raise ValueError("Tag name cannot be empty")
        if await self.repo.name_taken(uuid.UUID(user_id), name, exclude_tag_id=uuid.UUID(tag_id)):
            raise ValueError(f"Tag with name '{name}' already exists")

        found = await self.repo.rename(uuid.UUID(user_id), uuid.UUID(tag_id), name)
        await self.db.commit()
        if not found:
            return None
        return await self.get_tag_by_id(user_id, tag_id)

    async def delete_tag(self, user_id: str, tag_id: str) -> int | None:
        """Delete a tag in one transaction: the tag row (its links cascade, so
        entries just lose the tag) and its id in the user's
        `default_excluded_tags` (that array has no foreign key).

        Returns how many entries lost the tag, or None if the tag was not
        found. Expenses and entries themselves are never deleted."""
        if not is_valid_id(tag_id):
            return None

        tag_uuid, user_uuid = uuid.UUID(tag_id), uuid.UUID(user_id)
        if not await self.repo.is_owned(user_uuid, tag_uuid):
            return None

        entries_untagged = await self.repo.count_entries(tag_uuid)
        await self.preference_repo.remove_excluded_tag(user_uuid, tag_uuid)
        await self.repo.delete(user_uuid, tag_uuid)
        await self.db.commit()
        return entries_untagged

    async def suggest_tag(self, user_id: str, description: str) -> dict | None:
        """The user's existing tag that best fits a description, or None."""
        tags = await self.get_tags(user_id)
        return await suggest_tag(description, [t.name for t in tags])


# ── One-time cleanup ───────────────────────────────────────────────────────
# Applies the tag naming rule (first letter upper-case, spaces tidied) to tags
# that already exist. Used by scripts/capitalize_tags.py. Only tag names are
# ever written. A tag is SKIPPED (and reported) when its new name would clash
# with another tag of the same user, for example `food` next to `Food`; merging
# those is left to the user. Safe to run twice.


@dataclass
class CleanupReport:
    changed: list[tuple[uuid.UUID, str, str]] = field(default_factory=list)  # (user_id, old, new)
    skipped: list[tuple[uuid.UUID, str, str]] = field(default_factory=list)  # (user_id, old, would_be)
    unchanged: int = 0


def plan_cleanup(rows) -> CleanupReport:
    """Decide what to change from (id, user_id, name) rows. Pure, no DB access."""
    report = CleanupReport()
    by_user: dict[uuid.UUID, list] = defaultdict(list)
    for row in rows:
        by_user[row.user_id].append(row)

    for user_id, tags in by_user.items():
        for tag in tags:
            new_name = normalize_tag_name(tag.name)
            if new_name == tag.name:
                report.unchanged += 1
                continue
            clash = any(other.id != tag.id and other.name.lower() == new_name.lower() for other in tags)
            if clash or not new_name:
                report.skipped.append((user_id, tag.name, new_name))
            else:
                report.changed.append((user_id, tag.name, new_name))
    return report


async def capitalize_existing_tags(db: AsyncSession, apply: bool) -> CleanupReport:
    """Report (apply=False) or perform (apply=True) the cleanup. When applying,
    each user's renames are committed in their own transaction."""
    repo = EntryTagRepository(db)
    rows = await repo.list_all_users_tags()
    report = plan_cleanup(rows)
    if not apply:
        return report

    name_to_id = {(r.user_id, r.name): r.id for r in rows}
    by_user: dict[uuid.UUID, list[tuple[str, str]]] = defaultdict(list)
    for user_id, old, new in report.changed:
        by_user[user_id].append((old, new))

    for user_id, renames in by_user.items():
        for old, new in renames:
            await repo.rename(user_id, name_to_id[(user_id, old)], new)
        await db.commit()  # one transaction per user
    return report
