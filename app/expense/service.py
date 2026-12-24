import uuid
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.bank.repository import BankRepository
from app.core.dates import parse_date_string, to_utc_aware
from app.core.ids import is_valid_id, valid_uuids
from app.core.schemas import AdvancedSearchParams
from app.entry_tag.repository import EntryTagRepository
from app.expense.repository import ExpenseRepository
from app.expense.schema import (
    ExpenseCreate,
    ExpenseEntryCreate,
    ExpenseEntryModel,
    ExpenseEntryUpdate,
    ExpenseModel,
)


class ExpenseService:
    """Service for expense-related business logic."""

    def __init__(self, db: AsyncSession):
        self.db = db
        self.repo = ExpenseRepository(db)
        self.bank_repo = BankRepository(db)
        self.tag_repo = EntryTagRepository(db)

    async def _link_tags(self, entry_pk: uuid.UUID, entry_tag_ids: list[str]) -> None:
        """Best-effort tag linking: silently skips IDs that aren't valid UUIDs
        (matches the Mongo-era behavior of never validating entry_tags)."""
        await self.repo.link_tags(entry_pk, valid_uuids(entry_tag_ids))

    async def find_expense_id_for_day(self, user_id: str, bank_id: str, date_str: str | None = None) -> str | None:
        """Look up the existing expenses row (if any) for this bank+day, so
        callers can append to it via add_expense_entries instead of hitting
        create_expense's one-row-per-bank-per-day guard. date_str uses the
        same format as ExpenseCreate.created_at; omit it for today."""
        created_at = to_utc_aware(parse_date_string(date_str)) if date_str else datetime.now(timezone.utc)
        expense_id = await self.repo.find_id_at(uuid.UUID(user_id), uuid.UUID(bank_id), created_at)
        return str(expense_id) if expense_id else None

    async def create_expense(self, user_id: str, expense_data: ExpenseCreate) -> ExpenseModel:
        """Create a new expense with entries."""
        uid = uuid.UUID(user_id)
        bank_id = uuid.UUID(expense_data.bank_id)

        bank_row = await self.bank_repo.get_any_owner(bank_id)
        if not bank_row:
            raise ValueError("Bank not found for the corresponding id")

        if expense_data.created_at:
            created_at = to_utc_aware(parse_date_string(expense_data.created_at))
        else:
            created_at = datetime.now(timezone.utc)

        if await self.repo.find_id_at(uid, bank_id, created_at):
            raise ValueError(
                "An expense entry already exists for this bank on that date. "
                "Open the existing row to add more entries to it."
            )

        previous_remaining = await self.repo.previous_remaining_amount(uid, bank_id, created_at)
        after_expense_ids = await self.repo.list_ids_after(uid, bank_id, created_at)

        entries: list[ExpenseEntryModel] = []
        total_amount = 0.0
        for entry_data in expense_data.expenses:
            ee_id = f"ee_{uuid.uuid4().hex[:12]}"
            entry = ExpenseEntryModel(
                ee_id=ee_id,
                amount=entry_data.amount,
                description=entry_data.description,
                entry_tags=entry_data.entry_tags,
                expense_entry_type=entry_data.type,
                created_at=created_at,
            )
            entries.append(entry)
            total_amount += entry.amount

        opening_balance = previous_remaining if previous_remaining is not None else bank_row["current_balance"]
        remaining_balance = float(opening_balance) - total_amount

        new_id = uuid.uuid4()
        now = datetime.now(timezone.utc)
        await self.repo.insert(
            {
                "id": new_id,
                "user_id": uid,
                "bank_id": bank_id,
                "bank_name": bank_row["name"],
                "day": created_at.strftime("%A"),
                "expense_total": total_amount,
                "remaining_amount_till_now": remaining_balance,
                "created_at": created_at,
                "updated_at": now,
            }
        )

        for position, entry in enumerate(entries):
            entry_pk = uuid.uuid4()
            await self.repo.insert_entry(
                {
                    "id": entry_pk,
                    "ee_id": entry.ee_id,
                    "expense_id": new_id,
                    "amount": entry.amount,
                    "description": entry.description,
                    "expense_entry_type": entry.expense_entry_type.value,
                    "position": position,
                    "created_at": created_at,
                }
            )
            await self._link_tags(entry_pk, entry.entry_tags)

        await self.bank_repo.record_spend(bank_id, total_amount, updated_at=now)
        await self.repo.shift_remaining_amount(after_expense_ids, -total_amount)

        await self.db.commit()

        return ExpenseModel(
            id=str(new_id),
            user_id=user_id,
            bank=str(bank_id),
            bank_name=bank_row["name"],
            day=created_at.strftime("%A"),
            expenses=entries,
            expense_total=total_amount,
            remaining_amount_till_now=remaining_balance,
            created_at=created_at,
            updated_at=now,
        )

    async def get_expenses(self, user_id: str, params: AdvancedSearchParams) -> tuple[list[dict], int, float, float]:
        """
        Get expenses with advanced search and pagination.
        Returns: (expenses, total_count, non_topup_total, topup_total)
        """
        uid = uuid.UUID(user_id)
        rows, total_count, non_topup_total, topup_total = await self.repo.search(uid, params)
        tag_map = await self.repo.tag_ids_by_entry([r["entry_pk"] for r in rows])

        grouped: dict = {}
        for r in rows:
            eid = r["expense_id"]
            if eid not in grouped:
                grouped[eid] = {
                    "_id": str(eid),
                    "id": str(eid),
                    "user_id": str(r["expense_user_id"]),
                    "bank_name": r["bank_name"],
                    "day": r["day"],
                    "remaining_amount_till_now": float(r["remaining_amount_till_now"]),
                    "created_at": r["expense_created_at"],
                    "_day": r["expense_day"],
                    "expense_total": 0.0,
                    "topup_expense_total": 0.0,
                    "expenses": [],
                }
            amount = float(r["amount"])
            if amount > 0:
                grouped[eid]["expense_total"] += amount
            else:
                grouped[eid]["topup_expense_total"] += amount
            grouped[eid]["expenses"].append(
                {
                    "ee_id": r["ee_id"],
                    "amount": amount,
                    "description": r["description"],
                    "entry_tags": tag_map.get(r["entry_pk"], []),
                    "expense_entry_type": r["expense_entry_type"],
                    "created_at": r["entry_created_at"],
                }
            )

        paginated_expenses = list(grouped.values())
        await self._attach_day_totals(uid, paginated_expenses)

        return paginated_expenses, total_count, non_topup_total, topup_total

    async def _attach_day_totals(self, uid: uuid.UUID, expense_rows: list[dict]) -> None:
        """Set `day_total` on each expense row: the user's total debit spend for that
        calendar day across ALL banks, ignoring search filters, excluded tags and
        pagination (the daily limit is about real spending). One grouped query for
        the days on this page. The day is `func.date(created_at)`, the same rule the
        analytics daily totals use."""
        days = {row["_day"] for row in expense_rows}
        if not days:
            return
        totals = await self.repo.debit_totals_by_day(uid, days)
        for row in expense_rows:
            row["day_total"] = totals.get(row.pop("_day"), 0.0)

    async def get_expense_by_id(self, user_id: str, expense_id: str) -> ExpenseModel | None:
        """Get a single expense by ID."""
        if not is_valid_id(expense_id):
            return None

        uid = uuid.UUID(user_id)
        eid = uuid.UUID(expense_id)

        expense_row = await self.repo.get(uid, eid)
        if not expense_row:
            return None

        entry_rows = await self.repo.list_entries(eid)
        tag_map = await self.repo.tag_ids_by_entry([r["id"] for r in entry_rows])

        entry_models = [
            ExpenseEntryModel(
                ee_id=r["ee_id"],
                amount=float(r["amount"]),
                description=r["description"],
                entry_tags=tag_map.get(r["id"], []),
                expense_entry_type=r["expense_entry_type"],
                created_at=r["created_at"],
            )
            for r in entry_rows
        ]

        return ExpenseModel(
            id=str(expense_row["id"]),
            user_id=str(expense_row["user_id"]),
            bank=str(expense_row["bank_id"]),
            bank_name=expense_row["bank_name"],
            day=expense_row["day"],
            expenses=entry_models,
            expense_total=float(expense_row["expense_total"]),
            remaining_amount_till_now=float(expense_row["remaining_amount_till_now"]),
            created_at=expense_row["created_at"],
            updated_at=expense_row["updated_at"],
        )

    async def add_expense_entries(
        self, user_id: str, expense_id: str, entries: list[ExpenseEntryCreate]
    ) -> dict | None:
        """Add new entries to an existing expense."""
        if not is_valid_id(expense_id):
            return None

        uid = uuid.UUID(user_id)
        eid = uuid.UUID(expense_id)

        expense_row = await self.repo.get(uid, eid)
        if not expense_row:
            return None

        after_expense_ids = await self.repo.list_ids_after(uid, expense_row["bank_id"], expense_row["created_at"])

        existing_count = await self.repo.count_entries(eid)

        total_added = 0.0
        for offset, entry_data in enumerate(entries):
            ee_id = f"ee_{uuid.uuid4().hex[:12]}"
            entry_pk = uuid.uuid4()
            await self.repo.insert_entry(
                {
                    "id": entry_pk,
                    "ee_id": ee_id,
                    "expense_id": eid,
                    "amount": entry_data.amount,
                    "description": entry_data.description,
                    "expense_entry_type": entry_data.type.value,
                    "position": existing_count + offset,
                    "created_at": expense_row["created_at"],
                }
            )
            await self._link_tags(entry_pk, entry_data.entry_tags)
            total_added += entry_data.amount

        remaining_balance = float(expense_row["remaining_amount_till_now"]) - total_added
        await self.repo.add_to_total(eid, total_added, remaining_balance, datetime.now(timezone.utc))
        await self.bank_repo.record_spend(expense_row["bank_id"], total_added)
        await self.repo.shift_remaining_amount(after_expense_ids, -total_added)

        await self.db.commit()
        return {"id": str(eid)}

    async def update_expense_entry(self, user_id: str, update_data: ExpenseEntryUpdate) -> dict | None:
        """Update a specific expense entry."""
        if not is_valid_id(update_data.expense_id):
            return None

        uid = uuid.UUID(user_id)
        eid = uuid.UUID(update_data.expense_id)

        row = await self.repo.get_owned_entry(uid, eid, update_data.entry_id)
        if not row:
            return None

        entry_pk = row.id
        final_description = row.description

        if update_data.updated_description is not None:
            final_description = update_data.updated_description
            await self.repo.update_entry_description(entry_pk, final_description)

        if update_data.entry_tags is not None:
            await self.repo.unlink_all_tags(entry_pk)
            await self._link_tags(entry_pk, update_data.entry_tags)

        await self.db.commit()

        selected_tags = (await self.repo.tag_ids_by_entry([entry_pk])).get(entry_pk, [])

        return {
            "expense_id": str(eid),
            "entry_id": update_data.entry_id,
            "selected_tags": selected_tags,
            "description": final_description,
        }

    async def delete_expense_entry(self, user_id: str, expense_id: str, entry_id: str) -> bool:
        """Delete a specific expense entry."""
        if not is_valid_id(expense_id):
            return False

        uid = uuid.UUID(user_id)
        eid = uuid.UUID(expense_id)

        expense_row = await self.repo.get(uid, eid)
        if not expense_row:
            return False

        entry_row = await self.repo.get_entry(eid, entry_id)
        if not entry_row:
            return False

        after_expense_ids = await self.repo.list_ids_after(uid, expense_row["bank_id"], expense_row["created_at"])

        entry_count = await self.repo.count_entries(eid)
        amount = float(entry_row["amount"])

        if entry_count == 1:
            await self.repo.delete(eid)
        else:
            remaining_balance = float(expense_row["remaining_amount_till_now"]) + amount
            await self.repo.delete_entry(entry_row["id"])
            await self.repo.add_to_total(eid, -amount, remaining_balance, datetime.now(timezone.utc))

        await self.bank_repo.record_spend(expense_row["bank_id"], -amount)
        await self.repo.shift_remaining_amount(after_expense_ids, amount)

        await self.db.commit()
        return True

    async def delete_expense(self, user_id: str, expense_id: str) -> bool:
        """Delete an entire expense."""
        if not is_valid_id(expense_id):
            return False

        uid = uuid.UUID(user_id)
        eid = uuid.UUID(expense_id)

        expense_row = await self.repo.get(uid, eid)
        if not expense_row:
            return False

        after_expense_ids = await self.repo.list_ids_after(uid, expense_row["bank_id"], expense_row["created_at"])

        deleted = await self.repo.delete(eid) > 0
        if deleted:
            expense_total = float(expense_row["expense_total"])
            await self.bank_repo.record_spend(expense_row["bank_id"], -expense_total)
            await self.repo.shift_remaining_amount(after_expense_ids, expense_total)

        await self.db.commit()
        return deleted

    async def get_aggregated_data(self, user_id: str, bank_id: str | None = None) -> dict:
        """
        Get aggregated expense data by tags (for graphs).

        FIXES PLAN.md bug #1: the Mongo version matched `user_id` (a string)
        against a field stored as ObjectId, and filtered on a non-existent
        `bank_id` field (the real field was `bank`) - both made the pipeline
        match nothing, so this endpoint always returned {}. Here `user_id`
        and `bank_id` are both real, correctly-typed UUID columns.
        """
        uid = uuid.UUID(user_id)
        bank_uuid = uuid.UUID(bank_id) if bank_id and is_valid_id(bank_id) else None
        rows = await self.repo.debit_totals_by_tag(uid, bank_uuid)
        if not rows:
            return {}

        tag_names = await self.tag_repo.names_by_id(uid, [r.tag_id for r in rows])

        result = {}
        for r in rows:
            tag_id_str = str(r.tag_id)
            result[tag_id_str] = {
                "tags_wise_summation": float(r.tags_wise_summation),
                "tag_name": tag_names.get(r.tag_id, "Unknown"),
            }
        return result

    async def get_analytics_overview(
        self,
        user_id: str,
        bank_ids: list[str] | None = None,
        tag_ids: list[str] | None = None,
        exclude_tag_ids: list[str] | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        keyword: str | None = None,
    ) -> dict:
        """Aggregate spend by bank, by tag, and by calendar day (for the
        Analytics charts). Only positive (debit) amounts count as spend -
        top-ups are excluded, matching get_aggregated_data's convention.

        `start_date`/`end_date` are "YYYY-MM-DD" strings, inclusive, compared
        against the calendar date of `created_at` (not its time-of-day).
        `tag_ids` (include) and `exclude_tag_ids` are applied as per-entry
        EXISTS/NOT EXISTS checks against expense_entry_tag_links, so an entry
        with multiple tags is never double-counted into a sum. `keyword` is
        a case-insensitive substring match against each entry's description.
        """
        uid = uuid.UUID(user_id)
        by_bank_rows, daily_rows, by_tag_rows = await self.repo.analytics(
            uid,
            bank_ids=valid_uuids(bank_ids or []),
            tag_ids=valid_uuids(tag_ids or []),
            exclude_tag_ids=valid_uuids(exclude_tag_ids or []),
            start_date=datetime.strptime(start_date, "%Y-%m-%d").date() if start_date else None,
            end_date=datetime.strptime(end_date, "%Y-%m-%d").date() if end_date else None,
            keyword=keyword.strip() if keyword else None,
        )
        tag_names = await self.tag_repo.names_by_id(uid, [r.tag_id for r in by_tag_rows]) if by_tag_rows else {}

        return {
            "by_bank": [{"bank_name": r.bank_name, "total": float(r.total)} for r in by_bank_rows],
            "by_tag": [{"tag_name": tag_names.get(r.tag_id, "Unknown"), "total": float(r.total)} for r in by_tag_rows],
            "daily": [{"date": r.day.isoformat(), "total": float(r.total)} for r in daily_rows],
        }
