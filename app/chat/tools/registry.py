"""Which tools the LLM is offered, and in what order. Every new tool must be added here."""

# The order the LLM sees. build_tools() fails if a tool is missing from it.
TOOL_ORDER = [
    "list_banks",
    "list_tags",
    "list_recent_expenses",
    "search_expenses",
    "export_expenses",
    "email_expenses",
    "spending_summary",
    "create_expense",
    "transfer_money",
    "delete_expense",
    "delete_expense_entry",
    "edit_expense_entry",
    "bulk_delete_expenses_by_tag",
    "create_bank",
    "rename_bank",
    "set_bank_balance",
    "delete_bank",
    "create_tag",
    "rename_tag",
    "delete_tag",
    "set_dark_mode",
    "set_privacy_mode",
    "set_page_size",
    "reorder_banks",
]

# Maps a Jev-classified chat category to the extra (non-always-included)
# tool names it unlocks for that turn - see build_graph. Purely a token-
# saving optimization (fewer tool schemas sent to the LLM per turn); when
# Jev is unavailable or unsure, every category falls back to the full
# tool list, identical to this feature not existing at all.
ALWAYS_INCLUDED_TOOLS = {
    "list_banks",
    "list_tags",
    "list_recent_expenses",
    "search_expenses",
    "export_expenses",
    "email_expenses",
    "spending_summary",
    "set_dark_mode",
    "set_privacy_mode",
    "set_page_size",
    "reorder_banks",
}
TOOL_CATEGORIES = {
    "expense": {
        "create_expense",
        "delete_expense",
        "delete_expense_entry",
        "edit_expense_entry",
        "bulk_delete_expenses_by_tag",
    },
    "transfer": {"transfer_money"},
    "bank": {"create_bank", "rename_bank", "set_bank_balance", "delete_bank"},
    "tag": {"create_tag", "rename_tag", "delete_tag"},
}
