"""Chatbot tools for looking up, adding, moving, editing and deleting expenses."""

from datetime import datetime, timezone

from langchain_core.tools import tool
from langgraph.types import interrupt
from sqlalchemy.ext.asyncio import AsyncSession

from app.bank.service import BankService
from app.chat.tools.common import resolve_bank_id, resolve_tag_id
from app.core.schemas import AdvancedSearchParams
from app.entry_tag.service import EntryTagService
from app.expense.schema import ExpenseCreate, ExpenseEntryCreate, ExpenseEntryUpdate
from app.expense.service import ExpenseService


def _parse_optional_date(date_str: str | None) -> tuple[str | None, str | None]:
    """Validates an optional DD/MM/YYYY date string the LLM supplied.
    Returns (normalized_date_str_or_None, error_message_or_None) - on
    error, the caller should return the error message as the tool
    result instead of proceeding."""
    if not date_str:
        return None, None
    try:
        parsed = datetime.strptime(date_str.strip(), "%d/%m/%Y")
    except ValueError:
        return None, f"Couldn't understand the date '{date_str}' - use DD/MM/YYYY."
    if parsed.date() > datetime.now(timezone.utc).date():
        return None, f"'{date_str}' is in the future - expenses can only be logged for today or earlier."
    return parsed.strftime("%d/%m/%Y"), None


def build_expense_tools(user_id: str, db: AsyncSession) -> list:
    bank_service = BankService(db)
    expense_service = ExpenseService(db)
    tag_service = EntryTagService(db)

    async def _add_single_entry(
        bank_id: str, amount: float, description: str, is_topup: bool, date_str: str | None = None
    ) -> str:
        """Add one entry to the given day's expense for bank_id (today, if
        date_str is None). If that day already has an expense row for this
        bank (e.g. the user asked the chatbot to add something earlier
        that same day, or added one via the UI), the entry is appended to
        that same row via add_expense_entries instead of going through
        create_expense again - which defaults to "now" with second/
        microsecond precision and would otherwise silently create a
        second, separate expense row for the same calendar day every time
        this is called. Returns the expense id."""
        signed_amount = -abs(amount) if is_topup else abs(amount)
        entry = ExpenseEntryCreate(
            amount=signed_amount,
            description=description,
            entry_tags=[],
            type="topup" if is_topup else "expense",
        )
        date_str = date_str or datetime.now(timezone.utc).strftime("%d/%m/%Y")
        existing_id = await expense_service.find_expense_id_for_day(user_id, bank_id, date_str)
        if existing_id:
            result = await expense_service.add_expense_entries(user_id, existing_id, [entry])
            return result["id"]
        expense_data = ExpenseCreate(bank_id=bank_id, created_at=date_str, expenses=[entry])
        expense = await expense_service.create_expense(user_id, expense_data)
        return expense.id

    @tool
    async def list_recent_expenses(bank_name: str | None = None, limit: int = 10) -> str:
        """List the user's most recent expenses, optionally filtered to one
        bank account by name. Returns each expense's id (needed to delete
        it later - call this before delete_expense to find the right id),
        date, bank, total, and individual entries."""
        bank_id = None
        if bank_name:
            bank_id = await resolve_bank_id(bank_service, user_id, bank_name)
            if bank_id is None:
                return f"No bank account named '{bank_name}' found. Try list_banks."

        params = AdvancedSearchParams(bank_id=bank_id, page_number=1, per_page=min(max(limit, 1), 20))
        expenses, total, non_topup, topup = await expense_service.get_expenses(user_id, params)
        if not expenses:
            return "No expenses found."

        lines = [f"Showing {len(expenses)} of {total} total expenses:"]
        for e in expenses:
            date_str = e["created_at"].strftime("%d %b %Y")
            entries_desc = ", ".join(f"{en['description']} (₹{en['amount']:.2f})" for en in e["expenses"])
            lines.append(
                f"- id={e['id']} | {date_str} | {e['bank_name']} | "
                f"total ₹{e['expense_total']:.2f} | entries: {entries_desc}"
            )
        return "\n".join(lines)

    @tool
    async def search_expenses(
        keyword: str | None = None,
        tag_name: str | None = None,
        bank_name: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        min_amount: float | None = None,
        max_amount: float | None = None,
        limit: int = 20,
    ) -> str:
        """Search the user's expenses with any combination of filters: a
        keyword in the description, a tag name, a bank account name, a
        date range (start_date/end_date as DD/MM/YYYY, end_date optional),
        and/or a min/max entry amount. Use this for conversational
        questions like "show me everything over 500 in October" or "what
        did I spend on 'travel' last month" - all filters are optional and
        combine with AND. Read-only, no confirmation needed."""
        bank_id = None
        if bank_name:
            bank_id = await resolve_bank_id(bank_service, user_id, bank_name)
            if bank_id is None:
                return f"No bank account named '{bank_name}' found. Try list_banks."
        tag_id = None
        if tag_name:
            tag_id = await resolve_tag_id(tag_service, user_id, tag_name)
            if tag_id is None:
                return f"No tag named '{tag_name}' found. Try list_tags."

        advanced = bool(keyword or tag_id or start_date)
        search_kwargs = {"advanced_search": advanced, "per_page": min(max(limit, 1), 50)}
        if advanced:
            if keyword:
                search_kwargs["search_by_keyword"] = keyword
            if tag_id:
                search_kwargs["search_by_tags"] = [tag_id]
            if bank_id:
                search_kwargs["search_by_bank_ids"] = [bank_id]
            if start_date:
                search_kwargs["search_by_daterange"] = {
                    "start_date": start_date,
                    "end_date": end_date,
                }
        elif bank_id:
            search_kwargs["bank_id"] = bank_id

        params = AdvancedSearchParams(**search_kwargs)
        found_expenses, total, _, _ = await expense_service.get_expenses(user_id, params)
        if not found_expenses:
            return "No matching expenses found."

        lines = [f"Showing {len(found_expenses)} of {total} matching expenses:"]
        shown = 0
        for e in found_expenses:
            matching_entries = [
                en
                for en in e["expenses"]
                if (min_amount is None or abs(en["amount"]) >= min_amount)
                and (max_amount is None or abs(en["amount"]) <= max_amount)
            ]
            if not matching_entries:
                continue
            date_str = e["created_at"].strftime("%d %b %Y")
            entries_desc = ", ".join(f"{en['description']} (₹{en['amount']:.2f})" for en in matching_entries)
            lines.append(f"- id={e['id']} | {date_str} | {e['bank_name']} | entries: {entries_desc}")
            shown += 1
        if shown == 0:
            return "No matching expenses found."
        return "\n".join(lines)

    @tool
    async def spending_summary(bank_name: str | None = None) -> str:
        """Get total spending grouped by tag - use this for 'how much did I
        spend on X' style questions. Optionally filtered to one bank
        account by name."""
        bank_id = None
        if bank_name:
            bank_id = await resolve_bank_id(bank_service, user_id, bank_name)
            if bank_id is None:
                return f"No bank account named '{bank_name}' found. Try list_banks."

        data = await expense_service.get_aggregated_data(user_id, bank_id)
        if not data:
            return "No tagged spending data found."
        return "\n".join(f"- {v['tag_name']}: ₹{v['tags_wise_summation']:.2f}" for v in data.values())

    @tool
    async def create_expense(
        bank_name: str,
        amount: float,
        description: str,
        is_topup: bool = False,
        date: str | None = None,
    ) -> str:
        """Propose adding a new expense (or a topup/credit if is_topup is
        True) to a bank account. date is optional, as DD/MM/YYYY - omit it
        to use today; it must not be in the future. This only PROPOSES the
        action - it always asks the user to confirm first, and does
        nothing until they approve. Never tell the user an expense was
        added without calling this tool and getting back a success
        message; if the result says cancelled, tell them it was cancelled."""
        bank_id = await resolve_bank_id(bank_service, user_id, bank_name)
        if bank_id is None:
            return f"No bank account named '{bank_name}' found. Try list_banks."
        normalized_date, date_error = _parse_optional_date(date)
        if date_error:
            return date_error

        decision = interrupt(
            {
                "tool": "create_expense",
                "summary": (
                    f"Add {'a topup of' if is_topup else 'an expense of'} "
                    f"₹{abs(amount):.2f} ({description}) to {bank_name}"
                    + (f" on {normalized_date}" if normalized_date else "")
                ),
                "args": {
                    "bank_name": bank_name,
                    "amount": amount,
                    "description": description,
                    "is_topup": is_topup,
                    "date": normalized_date,
                },
            }
        )
        if decision != "approve":
            return "Cancelled - the user did not approve this action."

        try:
            expense_id = await _add_single_entry(bank_id, amount, description, is_topup, normalized_date)
        except ValueError as e:
            return f"Failed: {e}"
        return f"Added successfully (expense id={expense_id})."

    @tool
    async def transfer_money(
        from_bank: str,
        to_bank: str,
        amount: float,
        description: str = "Transfer",
        date: str | None = None,
    ) -> str:
        """Propose transferring money from one of the user's bank accounts to
        another - use this instead of two separate create_expense calls
        whenever the user asks to "transfer"/"move"/"send" money between
        their own accounts, so both the debit and the credit happen as one
        confirmed action instead of two independent ones. date is
        optional, as DD/MM/YYYY - omit it to use today; it must not be in
        the future. This only PROPOSES the action - it asks the user to
        confirm once, then debits from_bank and credits to_bank together.
        Does nothing until approved."""
        from_id = await resolve_bank_id(bank_service, user_id, from_bank)
        if from_id is None:
            return f"No bank account named '{from_bank}' found. Try list_banks."
        to_id = await resolve_bank_id(bank_service, user_id, to_bank)
        if to_id is None:
            return f"No bank account named '{to_bank}' found. Try list_banks."
        if from_id == to_id:
            return "from_bank and to_bank must be different accounts."
        normalized_date, date_error = _parse_optional_date(date)
        if date_error:
            return date_error

        decision = interrupt(
            {
                "tool": "transfer_money",
                "summary": (
                    f"Transfer ₹{abs(amount):.2f} ({description}) "
                    f"from {from_bank} to {to_bank}" + (f" on {normalized_date}" if normalized_date else "")
                ),
                "args": {
                    "from_bank": from_bank,
                    "to_bank": to_bank,
                    "amount": amount,
                    "description": description,
                    "date": normalized_date,
                },
            }
        )
        if decision != "approve":
            return "Cancelled - the user did not approve this action."

        try:
            debit_expense_id = await _add_single_entry(from_id, amount, description, False, normalized_date)
        except ValueError as e:
            return f"Failed before any money moved: {e}"

        try:
            credit_expense_id = await _add_single_entry(to_id, amount, description, True, normalized_date)
        except ValueError as e:
            return (
                f"Debited ₹{abs(amount):.2f} from {from_bank} (expense id="
                f"{debit_expense_id}) but crediting {to_bank} failed: {e}. "
                f"{from_bank} has already been debited - the user may need "
                f"to delete that expense or retry the credit manually."
            )
        return (
            f"Transferred successfully: debited {from_bank} (expense id="
            f"{debit_expense_id}), credited {to_bank} (expense id="
            f"{credit_expense_id})."
        )

    @tool
    async def delete_expense(expense_id: str) -> str:
        """Propose deleting an entire expense by its id - call
        list_recent_expenses first to find the right id, never guess one.
        This only PROPOSES the action and asks the user to confirm first;
        it does nothing until they approve."""
        decision = interrupt(
            {
                "tool": "delete_expense",
                "summary": f"Delete expense {expense_id}",
                "args": {"expense_id": expense_id},
            }
        )
        if decision != "approve":
            return "Cancelled - the user did not approve this action."
        ok = await expense_service.delete_expense(user_id, expense_id)
        return "Deleted successfully." if ok else "Expense not found."

    @tool
    async def delete_expense_entry(expense_id: str, entry_id: str) -> str:
        """Propose deleting a single entry from an expense, leaving the
        rest of that day's other entries alone - use delete_expense
        instead if the whole day's expense should go. Call
        list_recent_expenses or search_expenses first to find the right
        expense_id/entry_id (entry_id is the ee_... value), never guess
        them. This only PROPOSES the action and asks the user to confirm
        first."""
        decision = interrupt(
            {
                "tool": "delete_expense_entry",
                "summary": f"Delete entry {entry_id} from expense {expense_id}",
                "args": {"expense_id": expense_id, "entry_id": entry_id},
            }
        )
        if decision != "approve":
            return "Cancelled - the user did not approve this action."
        ok = await expense_service.delete_expense_entry(user_id, expense_id, entry_id)
        return "Entry deleted." if ok else "Entry not found."

    @tool
    async def edit_expense_entry(
        expense_id: str,
        entry_id: str,
        description: str | None = None,
        tag_names: list[str] | None = None,
    ) -> str:
        """Propose editing an existing expense entry's description and/or
        tags (the amount itself cannot be changed this way - delete the
        entry and add a new one if the amount is wrong). entry_id is the
        ee_... id from list_recent_expenses/search_expenses, never guess
        it. tag_names, if given, REPLACES the entry's tags entirely with
        that exact list - call list_tags first to use existing names, or
        create_tag first if the tag doesn't exist yet. This only PROPOSES
        the action and asks the user to confirm first."""
        tag_ids = None
        if tag_names is not None:
            tag_ids = []
            for name in tag_names:
                tid = await resolve_tag_id(tag_service, user_id, name)
                if tid is None:
                    return f"No tag named '{name}' found. Try list_tags or create_tag first."
                tag_ids.append(tid)

        summary = f"Edit entry {entry_id}"
        if description is not None:
            summary += f": description -> '{description}'"
        if tag_names is not None:
            summary += f", tags -> {tag_names}"

        decision = interrupt(
            {
                "tool": "edit_expense_entry",
                "summary": summary,
                "args": {
                    "expense_id": expense_id,
                    "entry_id": entry_id,
                    "description": description,
                    "tag_names": tag_names,
                },
            }
        )
        if decision != "approve":
            return "Cancelled - the user did not approve this action."

        result = await expense_service.update_expense_entry(
            user_id,
            ExpenseEntryUpdate(
                expense_id=expense_id,
                entry_id=entry_id,
                updated_description=description,
                entry_tags=tag_ids,
            ),
        )
        return "Entry updated." if result else "Entry not found."

    @tool
    async def bulk_delete_expenses_by_tag(
        tag_name: str,
        bank_name: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> str:
        """Propose deleting EVERY expense entry tagged with tag_name in one
        batch, optionally narrowed to one bank account and/or a date range
        (start_date/end_date as DD/MM/YYYY). Call list_tags first if
        unsure of the exact name. Shows exactly how many entries and how
        much money would be removed, and asks for ONE confirmation that
        covers the whole batch - never call delete_expense_entry
        repeatedly for this instead. Limited to the 100 most recent
        matching expense groups per call."""
        tag_id = await resolve_tag_id(tag_service, user_id, tag_name)
        if tag_id is None:
            return f"No tag named '{tag_name}' found. Try list_tags."
        bank_id = None
        if bank_name:
            bank_id = await resolve_bank_id(bank_service, user_id, bank_name)
            if bank_id is None:
                return f"No bank account named '{bank_name}' found. Try list_banks."

        search_kwargs = {
            "advanced_search": True,
            "search_by_tags": [tag_id],
            "per_page": 100,
        }
        if bank_id:
            search_kwargs["search_by_bank_ids"] = [bank_id]
        if start_date:
            search_kwargs["search_by_daterange"] = {"start_date": start_date, "end_date": end_date}
        params = AdvancedSearchParams(**search_kwargs)
        matched_expenses, _, _, _ = await expense_service.get_expenses(user_id, params)

        to_delete = []
        total_amount = 0.0
        for exp in matched_expenses:
            for entry in exp["expenses"]:
                if tag_id in entry["entry_tags"]:
                    to_delete.append((exp["id"], entry["ee_id"]))
                    total_amount += entry["amount"]

        if not to_delete:
            return f"No expenses found tagged '{tag_name}'."

        decision = interrupt(
            {
                "tool": "bulk_delete_expenses_by_tag",
                "summary": (
                    f"Delete {len(to_delete)} expense entr"
                    f"{'y' if len(to_delete) == 1 else 'ies'} tagged '{tag_name}'"
                    f" (total ₹{abs(total_amount):.2f})" + (f" on {bank_name}" if bank_name else "")
                ),
                "args": {
                    "tag_name": tag_name,
                    "bank_name": bank_name,
                    "start_date": start_date,
                    "end_date": end_date,
                },
            }
        )
        if decision != "approve":
            return "Cancelled - the user did not approve this action."

        deleted = 0
        for expense_id, entry_id in to_delete:
            ok = await expense_service.delete_expense_entry(user_id, expense_id, entry_id)
            if ok:
                deleted += 1
        return f"Deleted {deleted} of {len(to_delete)} matching entries."

    return [
        list_recent_expenses,
        search_expenses,
        spending_summary,
        create_expense,
        transfer_money,
        delete_expense,
        delete_expense_entry,
        edit_expense_entry,
        bulk_delete_expenses_by_tag,
    ]
