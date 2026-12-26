import uuid

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.entry_tag.model import expense_entry_tags
from app.expense.model import expense_entry_tag_links


def _counted_query():
    """Tags plus how many entries use each, in ONE grouped query (no N+1)."""
    return (
        select(
            *expense_entry_tags.c,
            func.count(expense_entry_tag_links.c.expense_entry_id).label("entry_count"),
        )
        .select_from(
            expense_entry_tags.outerjoin(
                expense_entry_tag_links, expense_entry_tag_links.c.tag_id == expense_entry_tags.c.id
            )
        )
        .group_by(expense_entry_tags.c.id)
    )


class EntryTagRepository:
    """Queries for `expense_entry_tags`. Never commits: the calling service does."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def name_taken(self, user_id: uuid.UUID, name: str, exclude_tag_id: uuid.UUID | None = None) -> bool:
        """Case-insensitive duplicate check within one user's tags."""
        query = select(expense_entry_tags.c.id).where(
            expense_entry_tags.c.user_id == user_id,
            func.lower(expense_entry_tags.c.name) == name.lower(),
        )
        if exclude_tag_id is not None:
            query = query.where(expense_entry_tags.c.id != exclude_tag_id)
        return (await self.db.execute(query.limit(1))).first() is not None

    async def insert(self, values: dict) -> None:
        await self.db.execute(expense_entry_tags.insert().values(**values))

    async def list_for_user(self, user_id: uuid.UUID):
        result = await self.db.execute(
            _counted_query()
            .where(expense_entry_tags.c.user_id == user_id)
            .order_by(func.lower(expense_entry_tags.c.name))
        )
        return result.mappings().all()

    async def get(self, user_id: uuid.UUID, tag_id: uuid.UUID):
        result = await self.db.execute(
            _counted_query().where(expense_entry_tags.c.id == tag_id, expense_entry_tags.c.user_id == user_id)
        )
        return result.mappings().first()

    async def get_by_lower_name(self, user_id: uuid.UUID, lower_name: str):
        result = await self.db.execute(
            _counted_query().where(
                expense_entry_tags.c.user_id == user_id, func.lower(expense_entry_tags.c.name) == lower_name
            )
        )
        return result.mappings().first()

    async def names_by_id(self, user_id: uuid.UUID, tag_ids: list[uuid.UUID]) -> dict[uuid.UUID, str]:
        rows = await self.db.execute(
            select(expense_entry_tags.c.id, expense_entry_tags.c.name).where(
                expense_entry_tags.c.id.in_(tag_ids), expense_entry_tags.c.user_id == user_id
            )
        )
        return {r.id: r.name for r in rows.all()}

    async def rename(self, user_id: uuid.UUID, tag_id: uuid.UUID, name: str) -> bool:
        result = await self.db.execute(
            update(expense_entry_tags)
            .where(expense_entry_tags.c.id == tag_id, expense_entry_tags.c.user_id == user_id)
            .values(name=name)
            .returning(expense_entry_tags.c.id)
        )
        return result.first() is not None

    async def is_owned(self, user_id: uuid.UUID, tag_id: uuid.UUID) -> bool:
        result = await self.db.execute(
            select(expense_entry_tags.c.id).where(
                expense_entry_tags.c.id == tag_id, expense_entry_tags.c.user_id == user_id
            )
        )
        return result.first() is not None

    async def count_entries(self, tag_id: uuid.UUID) -> int:
        result = await self.db.execute(
            select(func.count())
            .select_from(expense_entry_tag_links)
            .where(expense_entry_tag_links.c.tag_id == tag_id)
        )
        return result.scalar_one()

    async def delete(self, user_id: uuid.UUID, tag_id: uuid.UUID) -> None:
        await self.db.execute(
            expense_entry_tags.delete().where(
                expense_entry_tags.c.id == tag_id, expense_entry_tags.c.user_id == user_id
            )
        )

    async def list_all_users_tags(self):
        """(id, user_id, name) of every tag in the database. Only for the cleanup script."""
        result = await self.db.execute(
            select(expense_entry_tags.c.id, expense_entry_tags.c.user_id, expense_entry_tags.c.name)
        )
        return result.all()
