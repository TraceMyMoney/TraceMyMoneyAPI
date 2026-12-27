from contextlib import asynccontextmanager

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from sqlalchemy.engine import make_url

from app.core.config import settings

_checkpointer = InMemorySaver()


def get_checkpointer():
    return _checkpointer


def scoped_thread_id(user_id: str, thread_id: str) -> str:
    return f"{user_id}:{thread_id}"


def multi_agent_thread_id(user_id: str, thread_id: str) -> str:
    return f"multi:{scoped_thread_id(user_id, thread_id)}"


async def forget_thread(user_id: str, thread_id: str) -> None:
    await _checkpointer.adelete_thread(scoped_thread_id(user_id, thread_id))
    await _checkpointer.adelete_thread(multi_agent_thread_id(user_id, thread_id))


def _psycopg_url(database_url: str) -> str:
    url = make_url(database_url).set(drivername="postgresql")
    query = dict(url.query)
    if "ssl" in query:
        query["sslmode"] = query.pop("ssl")
    return url.set(query=query).render_as_string(hide_password=False)


@asynccontextmanager
async def postgres_checkpointer():
    global _checkpointer
    async with AsyncConnectionPool(
        _psycopg_url(settings.DATABASE_URL),
        min_size=1,
        max_size=3,
        open=False,
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
    ) as pool:
        saver = AsyncPostgresSaver(pool)
        await saver.setup()
        _checkpointer = saver
        try:
            yield
        finally:
            _checkpointer = InMemorySaver()
