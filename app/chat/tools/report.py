"""Chatbot tools that turn expenses into a file: download it, or email it."""

import uuid
from datetime import datetime, timedelta, timezone

from langchain_core.tools import tool
from sqlalchemy.ext.asyncio import AsyncSession

from app.email.outbox import KIND_EXPENSE_REPORT, enqueue_email
from app.email.repository import EmailJobRepository
from app.report.service import ReportError, build_report_file, gather_export_rows
from app.user.repository import UserRepository

MAX_REPORT_EMAILS_PER_HOUR = 5


def mask_email(email: str) -> str:
    """j***@gmail.com - shows the user where it went without printing the whole address."""
    name, _, domain = email.partition("@")
    return f"{name[:1]}***@{domain}" if domain else "your account email"


def build_report_tools(user_id: str, db: AsyncSession, export_box: dict | None = None) -> list:
    """`export_box`: an optional dict the caller provides to receive a
    generated export file, if export_expenses is called this turn (see
    that tool below). It's a side-channel, not the tool's return value,
    specifically so the LLM never has to see or repeat the file's
    base64-encoded bytes in its own context - that would both burn a
    huge number of tokens and risk the model paraphrasing/truncating
    binary data. The tool returns a short confirmation string instead;
    AgentChatService reads export_box after the graph run and attaches
    its contents to the HTTP response directly."""

    @tool
    async def export_expenses(
        keyword: str | None = None,
        tag_name: str | None = None,
        bank_name: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        min_amount: float | None = None,
        max_amount: float | None = None,
        top_n: int | None = None,
        format: str = "pdf",
    ) -> str:
        """Export the user's expenses as a real downloadable file - use
        this whenever they ask to export/download/save their expenses,
        as opposed to search_expenses which just answers in chat. Same
        filters as search_expenses (all optional, combine with AND):
        keyword in the description, tag name, bank account name, a date
        range (start_date/end_date as DD/MM/YYYY), and/or min/max entry
        amount. `top_n`: set this whenever the user asks for "top N" /
        "last N" / "most recent N" expenses (e.g. "top 5 junkfood
        expenses") - keeps only the N MOST RECENT entries (today first,
        then yesterday, then earlier - by date, never by amount) AFTER
        every other filter is applied. Without top_n, every matching
        entry is included (this is the bug to avoid: a plain "download
        my junkfood expenses" should NOT be quietly truncated, only an
        explicit "top N" request should be).
        `format` is "pdf" (default) or "csv". Read-only, no confirmation
        needed - exports up to 100 matching expense groups (each of
        which may have several entries, so often more than 100
        individual line items) before any top_n cap is applied."""
        if format not in ("pdf", "csv"):
            return "format must be 'pdf' or 'csv'."

        filters = {
            "keyword": keyword, "tag_name": tag_name, "bank_name": bank_name,
            "start_date": start_date, "end_date": end_date,
            "min_amount": min_amount, "max_amount": max_amount, "top_n": top_n,
        }
        try:
            data = await gather_export_rows(db, user_id, filters)
        except ReportError as e:
            return str(e)

        import base64

        content, filename, mime_type = build_report_file(data, format)

        if export_box is not None:
            export_box["filename"] = filename
            export_box["mime_type"] = mime_type
            export_box["content_b64"] = base64.b64encode(content).decode("ascii")

        return f"Exported {len(data.rows)} of {data.matched_count} matching entries as {filename} - ready to download."

    @tool
    async def email_expenses(
        user_asked_for_email: bool,
        keyword: str | None = None,
        tag_name: str | None = None,
        bank_name: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        min_amount: float | None = None,
        max_amount: float | None = None,
        top_n: int | None = None,
        format: str = "pdf",
    ) -> str:
        """EMAIL the user a PDF (or CSV) of their expenses to their own
        account email. Use this ONLY when the user explicitly asks for
        email ("email me...", "mail it to me", "send it to my inbox") and
        set user_asked_for_email=true. NEVER use it for download/export/
        "show me a PDF" - that is export_expenses, which never sends
        email. If the wording is ambiguous (e.g. just "send me my
        expenses"), do NOT call this: ask "Download it here, or email it
        to you?" first. It can only send to the user's own address (there
        is no recipient argument). Same filters as export_expenses (date
        range as DD/MM/YYYY etc). The email is sent in the background, so
        this returns immediately; tell the user it was queued and where."""
        if not user_asked_for_email:
            return (
                "Nothing was sent: the user did not explicitly ask for email. "
                "Use export_expenses to let them download it, or ask whether they want it emailed."
            )
        if format not in ("pdf", "csv"):
            return "format must be 'pdf' or 'csv'."

        filters = {
            "keyword": keyword, "tag_name": tag_name, "bank_name": bank_name,
            "start_date": start_date, "end_date": end_date,
            "min_amount": min_amount, "max_amount": max_amount, "top_n": top_n,
        }
        # Check now so a typo'd bank or an empty range is answered in chat,
        # instead of becoming a failed background job later.
        try:
            data = await gather_export_rows(db, user_id, filters)
        except ReportError as e:
            return str(e)

        # Abuse guard: a report email is cheap to ask for, so cap how many per hour.
        uid = uuid.UUID(str(user_id))
        since = datetime.now(timezone.utc) - timedelta(hours=1)
        recent = await EmailJobRepository(db).count_since(uid, KIND_EXPENSE_REPORT, since)
        if recent >= MAX_REPORT_EMAILS_PER_HOUR:
            return f"Not sent: you've already asked for {MAX_REPORT_EMAILS_PER_HOUR} report emails in the last hour. Try again later, or download it here instead."

        email = await UserRepository(db).get_email(uid)
        if not email:
            return "Could not find your account email."
        await enqueue_email(db, user_id, KIND_EXPENSE_REPORT, {"filters": filters, "format": format})
        return (
            f"Queued: {len(data.rows)} entries as a {format.upper()} to {mask_email(email)}. "
            "It's sent in the background and should arrive within a minute."
        )

    return [
        export_expenses,
        email_expenses,
    ]
