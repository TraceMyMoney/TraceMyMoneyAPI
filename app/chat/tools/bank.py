"""Chatbot tools for bank accounts."""

from langchain_core.tools import tool
from langgraph.types import interrupt
from sqlalchemy.ext.asyncio import AsyncSession

from app.bank.schema import BankCreate, BankUpdate
from app.bank.service import BankService
from app.chat.tools.common import resolve_bank_id


def build_bank_tools(user_id: str, db: AsyncSession) -> list:
    bank_service = BankService(db)

    @tool
    async def list_banks() -> str:
        """List all of the user's bank accounts with their current balance."""
        banks = await bank_service.get_banks(user_id)
        if not banks:
            return "No bank accounts found."
        return "\n".join(
            f"- {b.name}: current balance ₹{b.current_balance:.2f}, total disbursed ₹{b.total_disbursed_till_now:.2f}"
            for b in banks
        )

    @tool
    async def create_bank(name: str, initial_balance: float) -> str:
        """Propose creating a new bank account with a starting balance.
        This only PROPOSES the action and asks the user to confirm
        first."""
        decision = interrupt(
            {
                "tool": "create_bank",
                "summary": f"Create bank account '{name}' with balance ₹{initial_balance:.2f}",
                "args": {"name": name, "initial_balance": initial_balance},
            }
        )
        if decision != "approve":
            return "Cancelled - the user did not approve this action."
        try:
            bank = await bank_service.create_bank(
                user_id,
                BankCreate(name=name, initial_balance=initial_balance, current_balance=initial_balance),
            )
        except Exception as e:
            return f"Failed: {e}"
        return f"Bank '{bank.name}' created (id={bank.id})."

    @tool
    async def rename_bank(bank_name: str, new_name: str) -> str:
        """Propose renaming one of the user's bank accounts. This only
        PROPOSES the action and asks the user to confirm first."""
        bank_id = await resolve_bank_id(bank_service, user_id, bank_name)
        if bank_id is None:
            return f"No bank account named '{bank_name}' found. Try list_banks."
        decision = interrupt(
            {
                "tool": "rename_bank",
                "summary": f"Rename bank '{bank_name}' to '{new_name}'",
                "args": {"bank_name": bank_name, "new_name": new_name},
            }
        )
        if decision != "approve":
            return "Cancelled - the user did not approve this action."
        bank = await bank_service.update_bank(user_id, bank_id, BankUpdate(name=new_name))
        return f"Bank renamed to '{bank.name}'." if bank else "Bank not found."

    @tool
    async def set_bank_balance(bank_name: str, new_balance: float) -> str:
        """Propose directly correcting a bank account's current balance to
        an exact value (setting it outright, not adding/subtracting). Use
        this only to fix a wrong balance - for a normal expense, topup, or
        transfer, use create_expense or transfer_money instead, which
        keep the expense history consistent with the balance. This only
        PROPOSES the action and asks the user to confirm first."""
        bank_id = await resolve_bank_id(bank_service, user_id, bank_name)
        if bank_id is None:
            return f"No bank account named '{bank_name}' found. Try list_banks."
        decision = interrupt(
            {
                "tool": "set_bank_balance",
                "summary": f"Set {bank_name}'s balance to ₹{new_balance:.2f}",
                "args": {"bank_name": bank_name, "new_balance": new_balance},
            }
        )
        if decision != "approve":
            return "Cancelled - the user did not approve this action."
        bank = await bank_service.update_bank(user_id, bank_id, BankUpdate(current_balance=new_balance))
        return f"{bank.name}'s balance is now ₹{bank.current_balance:.2f}." if bank else "Bank not found."

    @tool
    async def delete_bank(bank_name: str) -> str:
        """Propose permanently deleting a bank account AND all of its
        expense history - this cannot be undone. This only PROPOSES the
        action and asks the user to confirm first."""
        bank_id = await resolve_bank_id(bank_service, user_id, bank_name)
        if bank_id is None:
            return f"No bank account named '{bank_name}' found. Try list_banks."
        decision = interrupt(
            {
                "tool": "delete_bank",
                "summary": f"Permanently delete bank '{bank_name}' and all of its expense history",
                "args": {"bank_name": bank_name},
            }
        )
        if decision != "approve":
            return "Cancelled - the user did not approve this action."
        ok = await bank_service.delete_bank(user_id, bank_id)
        return f"Bank '{bank_name}' deleted." if ok else "Bank not found."

    return [
        list_banks,
        create_bank,
        rename_bank,
        set_bank_balance,
        delete_bank,
    ]
