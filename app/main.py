import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.app_settings.router import admin_router as app_settings_admin_router
from app.app_settings.router import router as app_settings_router
from app.auth.router import router as auth_router
from app.bank.router import router as bank_router
from app.chat.router import router as chat_router
from app.chat.threads.router import router as chat_thread_router
from app.core.checkpointer import postgres_checkpointer
from app.core.config import settings
from app.core.database import AsyncSessionLocal, engine
from app.email.worker import worker_loop
from app.entry_tag.router import router as entry_tag_router
from app.expense.router import router as expense_router
from app.ingest.router import router as ingest_router
from app.oauth.router import router as oauth_router
from app.user.router import admin_router as user_admin_router
from app.user.router import router as profile_router
from app.user_preference.router import router as user_preference_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifespan events for startup and shutdown."""

    # Background email sender (outbox poller). Requests only queue emails; this
    # task sends them, so nobody waits on Mailgun.
    worker_task = asyncio.create_task(worker_loop(AsyncSessionLocal)) if settings.EMAIL_WORKER_ENABLED else None
    async with postgres_checkpointer():
        yield
    if worker_task:
        worker_task.cancel()
        try:
            await worker_task
        except asyncio.CancelledError:
            pass
    await engine.dispose()


app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    openapi_url="/openapi.json",
    lifespan=lifespan,
)

if settings.BACKEND_CORS_ORIGINS:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[str(origin) for origin in settings.BACKEND_CORS_ORIGINS],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

app.include_router(auth_router, tags=["authentication"])
app.include_router(bank_router, prefix="/banks", tags=["banks"])
app.include_router(expense_router, prefix="/expenses", tags=["expenses"])
app.include_router(entry_tag_router, prefix="/entry-tags", tags=["entry-tags"])
app.include_router(user_preference_router, prefix="/user-preferences", tags=["user-preferences"])
app.include_router(chat_router, prefix="/user", tags=["chat"])
app.include_router(user_admin_router, prefix="/admin", tags=["admin"])
app.include_router(app_settings_admin_router, prefix="/admin", tags=["admin"])
app.include_router(app_settings_router, tags=["settings"])
app.include_router(ingest_router, prefix="/ingest", tags=["ingest"])
app.include_router(profile_router, prefix="/profile", tags=["profile"])
# OAuth lives at the root (/.well-known, /oauth/*): the specs fix those paths.
app.include_router(oauth_router)
app.include_router(chat_thread_router, prefix="/user/chat/threads", tags=["chat"])
