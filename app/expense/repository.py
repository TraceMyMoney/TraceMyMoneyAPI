import uuid
from datetime import date, datetime

from sqlalchemy import and_, case, false, func, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dates import parse_date_string, to_utc_aware
from app.core.ids import is_valid_id, valid_uuids
from app.core.schemas import AdvancedSearchParams
from app.expense.model import expense_entries, expense_entry_tag_links, expenses


def _entry_filter(params: AdvancedSearchParams):
    """The WHERE clause for an expense search. It never includes the user:
    callers must always AND `expenses.user_id` themselves."""
    e, ee, links = expenses, expense_entries, expense_entry_tag_links
    other_conditions = []

    if params.advanced_search:
        if params.search_by_tags:
            tag_uuids = valid_uuids(params.search_by_tags)
            other_conditions.append(
                ee.c.id.in_(select(links.c.expense_entry_id).where(links.c.tag_id.in_(tag_uuids)))
                if tag_uuids
                else false()
            )

        if params.search_by_keyword:
            other_conditions.append(ee.c.description.ilike(f"%{params.search_by_keyword}%"))

        if params.search_by_bank_ids:
            bank_uuids = valid_uuids(params.search_by_bank_ids)
            other_conditions.append(e.c.bank_id.in_(bank_uuids) if bank_uuids else false())

        if params.search_by_daterange:
            date_cond = [e.c.created_at >= to_utc_aware(parse_date_string(params.search_by_daterange.start_date))]
            if params.search_by_daterange.end_date:
                date_cond.append(e.c.created_at <= to_utc_aware(parse_date_string(params.search_by_daterange.end_date)))
            other_conditions.append(and_(*date_cond))
    else:
        if params.bank_id and is_valid_id(params.bank_id):
            other_conditions.append(e.c.bank_id == uuid.UUID(params.bank_id))

    combiner = or_ if params.operator == "or" else and_
    # The current user's own data is always required, regardless of
    # `operator` - this is NOT part of the and/or-combined group. (Fixes
    # a cross-user data leak present in the original Mongo aggregation,
    # which OR'd the user_id match together with the other filters, so
    # `operator=or` with e.g. a matching bank_id could return other
    # users' expenses too. See PLAN.md.)
    entry_filter = combiner(*other_conditions) if other_conditions else true()

    # Excluded tags are a "must not" rule, so they always apply on top of
    # the and/or group instead of being combined into it: with
    # operator=or, an entry carrying an excluded tag must still be hidden.
    if params.exclude_tags:
        exclude_uuids = valid_uuids(params.exclude_tags)
        if exclude_uuids:
            entry_filter = and_(entry_filter, ~_has_any_tag(exclude_uuids))
    return entry_filter


def _has_any_tag(tag_ids: list[uuid.UUID]):
    """EXISTS check on one entry, so an entry with several tags is never double-counted."""
    links = expense_entry_tag_links
    return (
        select(links.c.expense_entry_id)
        .where(links.c.expense_entry_id == expense_entries.c.id, links.c.tag_id.in_(tag_ids))
        .correlate(expense_entries)
        .exists()
    )


class ExpenseRepository:
    """Queries for `expenses`, `expense_entries` and their tag links. Never
    commits: the calling service does, so a balance change stays atomic."""

    def __init__(self, db: AsyncSession):
        self.db = db

    # ── expenses ────────────────────────────────────────────────────────
    async def get(self, user_id: uuid.UUID, expense_id: uuid.UUID):
        result = await self.db.execute(
            select(expenses).where(expenses.c.id == expense_id, expenses.c.user_id == user_id)
        )
        return result.mappings().first()

    async def find_id_at(self, user_id: uuid.UUID, bank_id: uuid.UUID, created_at: datetime) -> uuid.UUID | None:
        """The expense row of this bank at exactly this timestamp (one row per bank and day)."""
        result = await self.db.execute(
            select(expenses.c.id).where(
                expenses.c.bank_id == bank_id, expenses.c.user_id == user_id, expenses.c.created_at == created_at
            )
        )
        return result.scalar()

    async def previous_remaining_amount(self, user_id: uuid.UUID, bank_id: uuid.UUID, before: datetime):
        """`remaining_amount_till_now` of the closest earlier expense, or None if there is none."""
        result = await self.db.execute(
            select(expenses.c.remaining_amount_till_now)
            .where(expenses.c.bank_id == bank_id, expenses.c.user_id == user_id, expenses.c.created_at < before)
            .order_by(expenses.c.created_at.desc())
            .limit(1)
        )
        return result.scalar()

    async def list_ids_after(self, user_id: uuid.UUID, bank_id: uuid.UUID, after: datetime) -> list[uuid.UUID]:
        result = await self.db.execute(
            select(expenses.c.id).where(
                expenses.c.bank_id == bank_id, expenses.c.user_id == user_id, expenses.c.created_at > after
            )
        )
        return [r.id for r in result.all()]

    async def insert(self, values: dict) -> None:
        await self.db.execute(expenses.insert().values(**values))

    async def add_to_total(
        self, expense_id: uuid.UUID, amount: float, remaining_amount: float, now: datetime
    ) -> None:
        """Change the row's total by `amount` (negative to reduce) and set its remaining amount."""
        await self.db.execute(
            expenses.update()
            .where(expenses.c.id == expense_id)
            .values(
                expense_total=expenses.c.expense_total + amount,
                remaining_amount_till_now=remaining_amount,
                updated_at=now,
            )
        )

    async def shift_remaining_amount(self, expense_ids: list[uuid.UUID], change: float) -> None:
        """Move the remaining amount of later expenses after an earlier one changed."""
        if not expense_ids:
            return
        await self.db.execute(
            expenses.update()
            .where(expenses.c.id.in_(expense_ids))
            .values(remaining_amount_till_now=expenses.c.remaining_amount_till_now + change)
        )

    async def delete(self, expense_id: uuid.UUID) -> int:
        return (await self.db.execute(expenses.delete().where(expenses.c.id == expense_id))).rowcount

    # ── entries ─────────────────────────────────────────────────────────
    async def insert_entry(self, values: dict) -> None:
        await self.db.execute(expense_entries.insert().values(**values))

    async def list_entries(self, expense_id: uuid.UUID):
        result = await self.db.execute(
            select(expense_entries).where(expense_entries.c.expense_id == expense_id).order_by(expense_entries.c.position)
        )
        return result.mappings().all()

    async def get_entry(self, expense_id: uuid.UUID, ee_id: str):
        result = await self.db.execute(
            select(expense_entries).where(expense_entries.c.expense_id == expense_id, expense_entries.c.ee_id == ee_id)
        )
        return result.mappings().first()

    async def get_owned_entry(self, user_id: uuid.UUID, expense_id: uuid.UUID, ee_id: str):
        """(id, description) of an entry, only if its expense belongs to the user."""
        result = await self.db.execute(
            select(expense_entries.c.id, expense_entries.c.description)
            .select_from(expense_entries.join(expenses, expenses.c.id == expense_entries.c.expense_id))
            .where(expenses.c.id == expense_id, expenses.c.user_id == user_id, expense_entries.c.ee_id == ee_id)
        )
        return result.first()

    async def count_entries(self, expense_id: uuid.UUID) -> int:
        result = await self.db.execute(
            select(func.count()).select_from(expense_entries).where(expense_entries.c.expense_id == expense_id)
        )
        return result.scalar_one()

    async def update_entry_description(self, entry_id: uuid.UUID, description: str) -> None:
        await self.db.execute(
            expense_entries.update().where(expense_entries.c.id == entry_id).values(description=description)
        )

    async def delete_entry(self, entry_id: uuid.UUID) -> None:
        await self.db.execute(expense_entries.delete().where(expense_entries.c.id == entry_id))

    # ── tag links ───────────────────────────────────────────────────────
    async def link_tags(self, entry_id: uuid.UUID, tag_ids: list[uuid.UUID]) -> None:
        if tag_ids:
            await self.db.execute(
                expense_entry_tag_links.insert(),
                [{"expense_entry_id": entry_id, "tag_id": tid} for tid in tag_ids],
            )

    async def unlink_all_tags(self, entry_id: uuid.UUID) -> None:
        await self.db.execute(
            expense_entry_tag_links.delete().where(expense_entry_tag_links.c.expense_entry_id == entry_id)
        )

    async def tag_ids_by_entry(self, entry_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[str]]:
        """{entry id: [tag id, ...]} for many entries in one query (no N+1)."""
        tag_map: dict = {}
        if not entry_ids:
            return tag_map
        links = expense_entry_tag_links
        result = await self.db.execute(
            select(links.c.expense_entry_id, links.c.tag_id).where(links.c.expense_entry_id.in_(entry_ids))
        )
        for link in result.all():
            tag_map.setdefault(link.expense_entry_id, []).append(str(link.tag_id))
        return tag_map

    # ── search ──────────────────────────────────────────────────────────
    async def search(self, user_id: uuid.UUID, params: AdvancedSearchParams):
        """One page of matching expenses joined with their matching entries.
        Returns (rows, total_count, non_topup_total, topup_total)."""
        e, ee = expenses, expense_entries
        entry_filter = _entry_filter(params)

        # Pagination and totals are computed in SQL against just the matching
        # expense ids, instead of pulling every matching expense+entry row
        # into Python on every request (that previously meant a full
        # join+load of a user's entire expense history just to show 5 rows -
        # the dominant cost on initial page load for accounts with real
        # history).
        id_stmt = (
            select(e.c.id, e.c.created_at)
            .distinct()
            .select_from(e.join(ee, ee.c.expense_id == e.c.id))
            .where(e.c.user_id == user_id, entry_filter)
            .order_by(e.c.created_at.desc())
        )
        total_count = (await self.db.execute(select(func.count()).select_from(id_stmt.subquery()))).scalar_one()

        skip = (params.page_number - 1) * params.per_page
        page_ids = [r.id for r in (await self.db.execute(id_stmt.limit(params.per_page).offset(skip))).all()]

        totals = (
            await self.db.execute(
                select(
                    func.coalesce(func.sum(case((ee.c.amount > 0, ee.c.amount), else_=0)), 0).label("non_topup_total"),
                    func.coalesce(func.sum(case((ee.c.amount < 0, ee.c.amount), else_=0)), 0).label("topup_total"),
                )
                .select_from(e.join(ee, ee.c.expense_id == e.c.id))
                .where(e.c.user_id == user_id, entry_filter)
            )
        ).one()

        rows = []
        if page_ids:
            stmt = (
                select(
                    e.c.id.label("expense_id"),
                    e.c.user_id.label("expense_user_id"),
                    e.c.bank_name,
                    e.c.day,
                    e.c.remaining_amount_till_now,
                    e.c.created_at.label("expense_created_at"),
                    func.date(e.c.created_at).label("expense_day"),
                    ee.c.id.label("entry_pk"),
                    ee.c.ee_id,
                    ee.c.amount,
                    ee.c.description,
                    ee.c.expense_entry_type,
                    ee.c.created_at.label("entry_created_at"),
                )
                .select_from(e.join(ee, ee.c.expense_id == e.c.id))
                .where(e.c.id.in_(page_ids), entry_filter)
                .order_by(e.c.created_at.desc(), ee.c.position.asc())
            )
            rows = (await self.db.execute(stmt)).mappings().all()

        return rows, total_count, float(totals.non_topup_total), float(totals.topup_total)

    async def debit_totals_by_day(self, user_id: uuid.UUID, days: set[date]) -> dict[date, float]:
        """Total debit spend per calendar day, across all banks."""
        day_col = func.date(expenses.c.created_at)
        result = await self.db.execute(
            select(
                day_col.label("day"),
                func.coalesce(
                    func.sum(case((expense_entries.c.amount > 0, expense_entries.c.amount), else_=0)), 0
                ).label("total"),
            )
            .select_from(expenses.join(expense_entries, expense_entries.c.expense_id == expenses.c.id))
            .where(expenses.c.user_id == user_id, day_col.in_(days))
            .group_by(day_col)
        )
        return {r.day: float(r.total) for r in result.all()}

    # ── aggregates ──────────────────────────────────────────────────────
    async def debit_totals_by_tag(self, user_id: uuid.UUID, bank_id: uuid.UUID | None = None):
        e, ee, links = expenses, expense_entries, expense_entry_tag_links
        stmt = (
            select(
                links.c.tag_id,
                func.sum(case((ee.c.amount > 0, ee.c.amount), else_=0)).label("tags_wise_summation"),
            )
            .select_from(e.join(ee, ee.c.expense_id == e.c.id).join(links, links.c.expense_entry_id == ee.c.id))
            .where(e.c.user_id == user_id)
        )
        if bank_id:
            stmt = stmt.where(e.c.bank_id == bank_id)
        return (await self.db.execute(stmt.group_by(links.c.tag_id))).all()

    async def analytics(
        self,
        user_id: uuid.UUID,
        bank_ids: list[uuid.UUID],
        tag_ids: list[uuid.UUID],
        exclude_tag_ids: list[uuid.UUID],
        start_date: date | None,
        end_date: date | None,
        keyword: str | None,
    ):
        """Debit spend grouped three ways: (by_bank, daily, by_tag) rows."""
        e, ee, links = expenses, expense_entries, expense_entry_tag_links
        spend = func.sum(case((ee.c.amount > 0, ee.c.amount), else_=0))
        day_col = func.date(e.c.created_at)

        conditions = [e.c.user_id == user_id]
        if bank_ids:
            conditions.append(e.c.bank_id.in_(bank_ids))
        if start_date:
            conditions.append(day_col >= start_date)
        if end_date:
            conditions.append(day_col <= end_date)
        if keyword:
            conditions.append(ee.c.description.ilike(f"%{keyword}%"))
        if tag_ids:
            conditions.append(_has_any_tag(tag_ids))
        if exclude_tag_ids:
            conditions.append(~_has_any_tag(exclude_tag_ids))

        base_join = e.join(ee, ee.c.expense_id == e.c.id)
        by_bank_stmt = (
            select(e.c.bank_name, spend.label("total"))
            .select_from(base_join)
            .where(and_(*conditions))
            .group_by(e.c.bank_name)
            .order_by(spend.desc())
        )
        daily_stmt = (
            select(day_col.label("day"), spend.label("total"))
            .select_from(base_join)
            .where(and_(*conditions))
            .group_by(day_col)
            .order_by(day_col)
        )
        by_tag_stmt = (
            select(links.c.tag_id, spend.label("total"))
            .select_from(base_join.join(links, links.c.expense_entry_id == ee.c.id))
            .where(and_(*conditions))
            .group_by(links.c.tag_id)
            .order_by(spend.desc())
        )
        by_bank = (await self.db.execute(by_bank_stmt)).all()
        daily = (await self.db.execute(daily_stmt)).all()
        by_tag = (await self.db.execute(by_tag_stmt)).all()
        return by_bank, daily, by_tag
