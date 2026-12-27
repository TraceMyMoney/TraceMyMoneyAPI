"""Saved chats: what is stored, who can read it, and what deleting removes."""

import uuid

from sqlalchemy import text

from tests.agent_tools.test_chat_flow import (  # noqa: F401  (pytest fixtures)
    _chat,
    _enable_chatbot,
    _say,
    chat_headers,
    jev,
    llm,
)

THREADS = "/user/chat/threads"


async def test_a_chat_is_listed_and_can_be_opened(client, chat_headers, llm):  # noqa: F811
    llm.script = [_say("Hello!"), _say("You said hi.")]
    thread_id = str(uuid.uuid4())
    await _chat(client, chat_headers, thread_id, question="hi there")
    await _chat(client, chat_headers, thread_id, question="what did I say?")

    listed = (await client.get(THREADS, headers=chat_headers)).json()["threads"]
    assert [(t["thread_id"], t["title"]) for t in listed] == [(thread_id, "hi there")]

    opened = (await client.get(f"{THREADS}/{thread_id}", headers=chat_headers)).json()
    assert [(m["role"], m["content"]) for m in opened["messages"]] == [
        ("user", "hi there"),
        ("assistant", "Hello!"),
        ("user", "what did I say?"),
        ("assistant", "You said hi."),
    ]


async def test_another_user_cannot_open_or_delete_it(client, chat_headers, llm, test_db):  # noqa: F811
    llm.script = [_say("Hello!")]
    await _chat(client, chat_headers, "mine", question="hi")

    other = {"username": "otheruser", "email": "other@example.com", "password": "testpass123"}
    assert (await client.post("/register", json=other)).status_code == 200
    await test_db.execute(text("UPDATE users SET email_verified_at = now() WHERE username = 'otheruser'"))
    await _enable_chatbot(test_db, "otheruser")
    login = await client.post("/login", json={"username": "otheruser", "password": "testpass123"})
    headers = {"Authorization": f"Bearer {login.json()['token']}"}

    assert (await client.get(THREADS, headers=headers)).json()["threads"] == []
    assert (await client.get(f"{THREADS}/mine", headers=headers)).status_code == 404
    assert (await client.delete(f"{THREADS}/mine", headers=headers)).status_code == 404


async def test_delete_removes_the_chat_and_its_memory(client, chat_headers, llm):  # noqa: F811
    llm.script = [_say("Hello!"), _say("Fresh start.")]
    await _chat(client, chat_headers, "gone", question="hi")

    assert (await client.delete(f"{THREADS}/gone", headers=chat_headers)).status_code == 204
    assert (await client.get(f"{THREADS}/gone", headers=chat_headers)).status_code == 404

    await _chat(client, chat_headers, "gone", question="again")
    assert [m.content for m in llm.calls[-1] if m.type != "system"] == ["again"]


async def test_old_chats_are_removed(client, chat_headers, llm, test_db):  # noqa: F811
    llm.script = [_say("Hello!")]
    await _chat(client, chat_headers, "old", question="hi")
    await test_db.execute(text("UPDATE chat_threads SET updated_at = now() - interval '31 days'"))
    await test_db.commit()

    assert (await client.get(THREADS, headers=chat_headers)).json()["threads"] == []
