"""Signup confirmation and password reset: everything that turns an account
action into a queued email, and a clicked link back into an account change.

Nothing here talks to Mailgun. Emails are only queued (enqueue_email); the
background worker sends them.

The raw link token is a random 256-bit string that only ever travels in the
email. The database keeps just its sha256 hash, so a leaked table cannot be
turned into working links. Tokens expire and work once.
"""

import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.repository import EmailTokenRepository
from app.core.security import get_password_hash
from app.email.outbox import KIND_RESET_PASSWORD, KIND_VERIFY_EMAIL, enqueue_email, wake_worker
from app.email.repository import EmailJobRepository
from app.user.repository import UserRepository

# Don't queue the same kind of email for the same account more often than this.
COOLDOWN = timedelta(seconds=60)

PURPOSE_VERIFY = "verify"
PURPOSE_RESET = "reset"

VERIFY_TTL = timedelta(hours=24)
RESET_TTL = timedelta(hours=1)


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


class AccountEmailService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.token_repo = EmailTokenRepository(db)
        self.user_repo = UserRepository(db)
        self.job_repo = EmailJobRepository(db)

    async def _recently_queued(self, user_id: uuid.UUID, kind: str) -> bool:
        return await self.job_repo.count_since(user_id, kind, datetime.now(timezone.utc) - COOLDOWN) > 0

    async def _create_token(self, user_id: uuid.UUID, purpose: str, ttl: timedelta) -> str:
        """Make a fresh token for the user and retire their older unused ones of the
        same purpose (a new "forgot password" request cancels the previous link).
        Does not commit: the caller commits it together with the queued email."""
        now = datetime.now(timezone.utc)
        await self.token_repo.retire_unused(user_id, purpose, now)
        raw = secrets.token_urlsafe(32)
        await self.token_repo.insert(user_id, purpose, hash_token(raw), now + ttl)
        return raw

    async def _queue_link_email(self, user_id, kind: str, purpose: str, ttl: timedelta) -> None:
        raw = await self._create_token(user_id, purpose, ttl)
        await enqueue_email(self.db, user_id, kind, {"token": raw}, commit=False)
        await self.db.commit()  # token + job together, or neither
        wake_worker()

    # ---- signup confirmation -------------------------------------------------

    async def start_verification(self, user_id: str | uuid.UUID) -> None:
        """Queue the confirm-your-email message (called right after signup)."""
        await self._queue_link_email(uuid.UUID(str(user_id)), KIND_VERIFY_EMAIL, PURPOSE_VERIFY, VERIFY_TTL)

    async def resend_verification(self, email: str) -> None:
        """Silently does nothing for unknown, already-verified, disabled or
        recently-mailed accounts, so the endpoint never reveals which emails exist."""
        user = await self.user_repo.get_by_email_ignoring_case(email)
        if not user or user["email_verified_at"] is not None or user["is_disabled"]:
            return
        if await self._recently_queued(user["id"], KIND_VERIFY_EMAIL):
            return
        await self._queue_link_email(user["id"], KIND_VERIFY_EMAIL, PURPOSE_VERIFY, VERIFY_TTL)

    async def verify(self, raw_token: str) -> bool:
        """Mark the account verified. A link that was already used for a verified
        account still counts as success (double clicks, browser retries)."""
        user_id = await self.token_repo.consume(hash_token(raw_token), PURPOSE_VERIFY, datetime.now(timezone.utc))
        if user_id is None:
            earlier = await self.token_repo.user_of_used_token(hash_token(raw_token), PURPOSE_VERIFY)
            if earlier is None:
                return False
            return await self.user_repo.is_email_verified(earlier)
        await self.user_repo.mark_email_verified(user_id, datetime.now(timezone.utc))
        await self.db.commit()
        return True

    # ---- password reset ------------------------------------------------------

    async def request_password_reset(self, email: str) -> None:
        """Queue a reset link if the account exists. Same silent no-op rules as above."""
        user = await self.user_repo.get_by_email_ignoring_case(email)
        if not user or user["is_disabled"]:
            return
        if await self._recently_queued(user["id"], KIND_RESET_PASSWORD):
            return
        await self._queue_link_email(user["id"], KIND_RESET_PASSWORD, PURPOSE_RESET, RESET_TTL)

    async def reset_password(self, raw_token: str, new_password: str) -> bool:
        user_id = await self.token_repo.consume(hash_token(raw_token), PURPOSE_RESET, datetime.now(timezone.utc))
        if user_id is None:
            return False
        # Following an emailed link also proves the inbox is theirs, so an
        # unverified account is verified by a successful reset.
        await self.user_repo.set_password_and_verify(user_id, get_password_hash(new_password), datetime.now(timezone.utc))
        await self.db.commit()
        return True
