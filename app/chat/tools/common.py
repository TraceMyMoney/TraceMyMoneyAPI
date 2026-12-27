"""Name-to-id lookups the tool groups share (users say names, services want ids)."""

from app.bank.service import BankService
from app.entry_tag.service import EntryTagService


async def resolve_bank_id(bank_service: BankService, user_id: str, bank_name: str) -> str | None:
    banks = await bank_service.get_banks(user_id, name=bank_name)
    return banks[0].id if banks else None


async def resolve_tag_id(tag_service: EntryTagService, user_id: str, tag_name: str) -> str | None:
    tag = await tag_service.get_tag_by_name(user_id, tag_name)
    return tag.id if tag else None
