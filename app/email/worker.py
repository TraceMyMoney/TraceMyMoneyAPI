"""Background worker for the email outbox.

Runs inside the API process (started from app/main.py's lifespan). It claims due
jobs with FOR UPDATE SKIP LOCKED, so two workers (or two containers) never
send the same email, sends them through Mailgun, and:

* success                  -> status "sent", payload scrubbed (it may hold a raw token)
* temporary failure        -> back to "pending" with a growing delay (1m, 5m, 30m, 2h)
* permanent failure, or the 5th failed attempt -> status "failed", error kept
* a crash mid-send         -> the claim is a 5-minute lease; once it lapses the job is
                              picked up again, so a restart never loses an email
"""

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.email import outbox
from app.email.jobs import UnknownJobKind, build_message
from app.email.repository import EmailJobRepository
from app.email.sender import EmailSendError, send_email
from app.user.repository import UserRepository

logger = logging.getLogger(__name__)

MAX_ATTEMPTS = 5
RETRY_DELAYS = [timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=30), timedelta(hours=2)]
LEASE = timedelta(minutes=5)
BATCH_SIZE = 10
POLL_SECONDS = 5.0


def _retry_delay(attempts: int) -> timedelta:
    return RETRY_DELAYS[min(attempts - 1, len(RETRY_DELAYS) - 1)]


async def _claim(db: AsyncSession) -> list[dict]:
    now = datetime.now(timezone.utc)
    rows = [dict(r) for r in await EmailJobRepository(db).claim_due(now, now + LEASE, BATCH_SIZE)]
    for r in rows:
        if isinstance(r["payload"], str):  # raw SQL may hand JSONB back as text
            r["payload"] = json.loads(r["payload"])
    await db.commit()
    return rows


async def _finish(db: AsyncSession, job_id, **values) -> None:
    await EmailJobRepository(db).update(job_id, values)
    await db.commit()


async def _process(db: AsyncSession, job: dict) -> None:
    job_id, attempts = job["id"], job["attempts"]
    try:
        to_email = await UserRepository(db).get_email(job["user_id"])
        if to_email is None:
            await _finish(db, job_id, status="failed", last_error="user no longer exists", payload={})
            return
        message = await build_message(db, job, to_email)
        await send_email(message)
    except EmailSendError as e:
        await _record_failure(db, job_id, attempts, str(e), permanent=e.permanent)
        return
    except UnknownJobKind as e:  # retrying cannot fix a missing builder
        await _record_failure(db, job_id, attempts, str(e), permanent=True)
        return
    except Exception as e:  # a bug in a builder must not kill the worker or retry forever
        logger.exception("Email job %s (%s) crashed while building/sending", job_id, job["kind"])
        await _record_failure(db, job_id, attempts, f"{type(e).__name__}: {e}", permanent=False)
        return
    await _finish(db, job_id, status="sent", sent_at=datetime.now(timezone.utc), last_error=None, payload={})
    logger.info("Email job %s (%s) sent", job_id, job["kind"])


async def _record_failure(db: AsyncSession, job_id, attempts: int, error: str, permanent: bool) -> None:
    if permanent or attempts >= MAX_ATTEMPTS:
        logger.error("Email job %s failed for good after %d attempt(s): %s", job_id, attempts, error)
        await _finish(db, job_id, status="failed", last_error=error[:500], payload={})
    else:
        delay = _retry_delay(attempts)
        logger.warning("Email job %s failed (attempt %d), retrying in %s: %s", job_id, attempts, delay, error)
        await _finish(
            db,
            job_id,
            status="pending",
            last_error=error[:500],
            run_after=datetime.now(timezone.utc) + delay,
        )


async def run_once(session_factory: async_sessionmaker[AsyncSession]) -> int:
    """Claim and process one batch of due jobs. Returns how many were handled."""
    async with session_factory() as db:
        jobs = await _claim(db)
    for job in jobs:
        # Own session per job so one failure can't poison the next.
        async with session_factory() as db:
            await _process(db, job)
    return len(jobs)


async def worker_loop(session_factory: async_sessionmaker[AsyncSession]) -> None:
    """Poll forever; woken instantly when a job is enqueued in this process."""
    wake = asyncio.Event()
    outbox.set_wake_event(wake)
    logger.info("Email worker started")
    try:
        while True:
            try:
                handled = await run_once(session_factory)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Email worker iteration failed")
                handled = 0
            if handled == BATCH_SIZE:
                continue  # more may be waiting
            try:
                await asyncio.wait_for(wake.wait(), timeout=POLL_SECONDS)
            except asyncio.TimeoutError:
                pass
            wake.clear()
    finally:
        outbox.set_wake_event(None)
        logger.info("Email worker stopped")
