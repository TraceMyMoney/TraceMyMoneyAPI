"""The chatbot end to end through POST /user/chat/stream (chat-restructure Stage 1).

The API, LangGraph agent, tools and test database are real. Only the two paid
network services are fake, and both are replaced in app/core, so these tests do
not depend on how the files inside app/chat/ are arranged.
"""

import json
import uuid
from types import SimpleNamespace

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import Field
from sqlalchemy import func, select, text

from app.app_settings.service import AppSettingsService
from app.chat.multi_agent import service as multi_agent_service
from app.chat.multi_agent.agents.supervisor import NO_ACTION_REPLY, OUT_OF_SCOPE_REPLY
from app.chat.tools import build_tools
from app.core import jev_insights
from app.core import llm as llm_module
from app.core.models import expense_entries, user_preferences


class FakeLLM(BaseChatModel):
    """Replies with `script`, in order, and records what it was given."""

    script: list = Field(default_factory=list)
    calls: list = Field(default_factory=list)  # the messages of each call
    tools_seen: list = Field(default_factory=list)  # the tool names of each call

    @property
    def _llm_type(self) -> str:
        return "fake"

    def bind_tools(self, tools, **kwargs):
        self.tools_seen.append([getattr(t, "name", None) or t.__name__ for t in tools])
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.calls.append(list(messages))
        reply = self.script.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return ChatResult(generations=[ChatGeneration(message=reply)])


class FakeJev:
    """Answers the classifier questions. By default it is unsure about everything."""

    def __init__(self):
        self.category = "other"
        self.action = "other"

    async def ainvoke(self, payload):
        picks = {"category": self.category, "action": self.action}
        return SimpleNamespace(
            choices={
                q: SimpleNamespace(choice=picks[q], confidence=1.0) for q in payload["questions"] if q in picks
            },
            nouls={"risky": SimpleNamespace(noul=0.9)},
        )


@pytest.fixture
def llm(monkeypatch):
    fake = FakeLLM()
    monkeypatch.setattr(llm_module, "build_llm", lambda config, api_key: fake)
    # setattr also restores the real cached client afterwards.
    monkeypatch.setattr(llm_module, "_cached_llm", None)
    monkeypatch.setattr(llm_module, "_cached_key", None)
    return fake


@pytest.fixture(autouse=True)
def jev(monkeypatch):
    fake = FakeJev()
    monkeypatch.setattr(jev_insights, "get_classifier", lambda: fake)
    return fake


@pytest.fixture
def thread_id():
    # The checkpointer outlives each test, so every test uses its own thread.
    return str(uuid.uuid4())


@pytest.fixture
async def chat_headers(auth_headers, test_db):
    await _enable_chatbot(test_db, "characterization")
    return auth_headers


async def _enable_chatbot(db, username):
    await db.execute(text("UPDATE users SET chatbot_enabled = true WHERE username = :u"), {"u": username})
    await db.commit()


async def _chat(client, headers, thread_id, **body):
    """Send one request and return the final result line of the stream."""
    resp = await client.post("/user/chat/stream", json={"thread_id": thread_id, **body}, headers=headers)
    assert resp.status_code == 200, resp.text
    result = json.loads(resp.text.splitlines()[-1])
    assert result.pop("type") == "result"
    return result


async def _entry_count(db):
    return (await db.execute(select(func.count()).select_from(expense_entries))).scalar_one()


def _say(content):
    return AIMessage(content=content)


def _call(name, call_id="call_1", **args):
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": call_id}])


def _lunch(call_id="call_1"):
    return _call("create_expense", call_id, bank_name="Chase", amount=150, description="lunch")


def _seen(messages):
    return [m.content for m in messages if m.type != "system"]


# ---- answers and memory ----


async def test_answer_and_memory_of_earlier_turns(client, chat_headers, llm, thread_id):
    llm.script = [_say("Hello!"), _say("You said hi.")]
    first = await _chat(client, chat_headers, thread_id, question="hi")
    assert first == {"answer": "Hello!", "pending_confirmation": False, "risk": None}
    await _chat(client, chat_headers, thread_id, question="what did I say?")
    assert _seen(llm.calls[1]) == ["hi", "Hello!", "what did I say?"]


async def test_two_users_with_the_same_thread_id_do_not_share_history(client, chat_headers, llm, thread_id, test_db):
    other = {"username": "otheruser", "email": "other@example.com", "password": "testpass123"}
    assert (await client.post("/register", json=other)).status_code == 200
    await test_db.execute(text("UPDATE users SET email_verified_at = now() WHERE username = 'otheruser'"))
    await _enable_chatbot(test_db, "otheruser")
    login = await client.post("/login", json={"username": "otheruser", "password": "testpass123"})
    other_headers = {"Authorization": f"Bearer {login.json()['token']}"}

    llm.script = [_say("Noted."), _say("Hi there.")]
    await _chat(client, chat_headers, thread_id, question="my secret")
    await _chat(client, other_headers, thread_id, question="hello")
    assert _seen(llm.calls[1]) == ["hello"]


async def test_chatbot_is_blocked_until_an_admin_enables_it(client, auth_headers, llm, thread_id):
    resp = await client.post("/user/chat/stream", json={"thread_id": thread_id, "question": "hi"}, headers=auth_headers)
    assert resp.status_code == 403
    assert llm.calls == []


# ---- confirmation ----


async def test_approving_a_proposal_writes_it(client, chat_headers, created_bank, llm, thread_id, test_db):
    llm.script = [_lunch(), _say("Done - added.")]
    proposal = await _chat(client, chat_headers, thread_id, question="150 for lunch from Chase")
    assert proposal["pending_confirmation"] is True
    assert proposal["answer"] == "Add an expense of ₹150.00 (lunch) to Chase"
    assert proposal["risk"] == {"flagged": True, "probability": 0.9}
    assert await _entry_count(test_db) == 0

    done = await _chat(client, chat_headers, thread_id, confirm=True)
    assert done["answer"] == "Done - added." and done["pending_confirmation"] is False
    assert await _entry_count(test_db) == 1
    assert "Added successfully" in _seen(llm.calls[1])[-1]


async def test_rejecting_a_proposal_writes_nothing(client, chat_headers, created_bank, llm, thread_id, test_db):
    llm.script = [_lunch(), _say("Okay, cancelled.")]
    await _chat(client, chat_headers, thread_id, question="150 for lunch from Chase")
    done = await _chat(client, chat_headers, thread_id, confirm=False)
    assert done["answer"] == "Okay, cancelled."
    assert await _entry_count(test_db) == 0
    assert _seen(llm.calls[1])[-1] == "Cancelled - the user did not approve this action."


async def test_two_proposals_in_one_turn_are_refused(client, chat_headers, created_bank, llm, thread_id, test_db):
    both = AIMessage(content="", tool_calls=[*_lunch("call_1").tool_calls, *_lunch("call_2").tool_calls])
    llm.script = [both]
    result = await _chat(client, chat_headers, thread_id, question="add lunch twice")
    assert result["pending_confirmation"] is False
    assert "one action at a time" in result["answer"]
    assert await _entry_count(test_db) == 0


# ---- tool categories ----


async def test_category_trims_the_tools_for_ask_but_never_for_confirm(
    client, chat_headers, created_bank, llm, jev, thread_id, test_db
):
    jev.category = "expense"
    llm.script = [_lunch(), _say("Done.")]
    await _chat(client, chat_headers, thread_id, question="150 for lunch from Chase")
    asked_with = llm.tools_seen[-1]
    assert "create_expense" in asked_with and "list_banks" in asked_with
    assert "delete_bank" not in asked_with and "transfer_money" not in asked_with

    await _chat(client, chat_headers, thread_id, confirm=True)
    assert llm.tools_seen[-1] == [t.name for t in build_tools("any", None)]
    assert await _entry_count(test_db) == 1


# ---- fast path, export and errors ----


async def test_fast_path_answers_without_the_llm(client, chat_headers, llm, jev, thread_id, test_db):
    jev.action = "dark_mode_on"
    result = await _chat(client, chat_headers, thread_id, question="dark mode on please")
    assert result["answer"] == "Dark mode turned on."
    assert (await test_db.execute(select(user_preferences.c.is_dark_mode))).scalar_one() is True
    assert llm.calls == []


async def test_export_comes_back_as_a_download_the_llm_never_sees(
    client, chat_headers, created_bank, llm, thread_id
):
    llm.script = [_lunch(), _say("Done."), _call("export_expenses", format="csv"), _say("Here you go.")]
    await _chat(client, chat_headers, thread_id, question="150 for lunch from Chase")
    await _chat(client, chat_headers, thread_id, confirm=True)
    result = await _chat(client, chat_headers, thread_id, question="download my expenses as csv")
    assert result["answer"] == "Here you go."
    assert result["download"]["filename"].endswith(".csv")
    assert result["download"]["content_b64"] not in str(llm.calls[-1])


async def test_llm_errors_become_a_friendly_message(client, chat_headers, llm, thread_id):
    llm.script = [RuntimeError("raw provider details")]
    result = await _chat(client, chat_headers, thread_id, question="hi")
    assert result["answer"] == "Sorry, something went wrong. Please try again in a moment."


# ---- multi-agent chat ----


@pytest.fixture
async def multi_agent(test_db):
    await AppSettingsService(test_db).set_feature_flags({"multi_agent_chat_enabled": True})


def _on_topic():
    return _say("yes")  # the topic check runs before every new message


def _plan(*agent_names):
    return _call("Plan", jobs=[{"next_agent": name, "task": f"list the {name}s"} for name in agent_names])


async def test_two_jobs_run_once_each(client, chat_headers, multi_agent, llm, thread_id):
    llm.script = [_on_topic(), _plan("bank", "tag"), _say("Your banks."), _say("Your tags.")]

    reply = await _chat(client, chat_headers, thread_id, question="show my banks and my tags")

    assert reply["agents"] == ["bank", "tag"]
    assert reply["answer"] == "Your banks.\n\nYour tags."
    assert len(llm.calls) == 4  # the topic check, the plan and one call for each agent


async def test_greeting_uses_no_agent(client, chat_headers, multi_agent, llm, thread_id):
    llm.script = [_on_topic(), _say("Hello!")]

    reply = await _chat(client, chat_headers, thread_id, question="hi")

    assert reply["agents"] == []
    assert reply["answer"] == NO_ACTION_REPLY  # the supervisor's own words are dropped


async def test_agents_of_an_earlier_message_are_not_reported_again(client, chat_headers, multi_agent, llm, thread_id):
    llm.script = [
        *(_on_topic(), _plan("bank"), _say("Your banks.")),
        *(_on_topic(), _plan("tag"), _say("Your tags.")),
    ]

    await _chat(client, chat_headers, thread_id, question="show my banks")
    reply = await _chat(client, chat_headers, thread_id, question="show my tags")

    assert reply["agents"] == ["tag"]
    assert reply["answer"] == "Your tags."


async def test_remaining_job_runs_after_an_approval(client, chat_headers, created_bank, multi_agent, llm, thread_id):
    llm.script = [_on_topic(), _plan("expense", "tag"), _lunch(), _say("Added lunch."), _say("Your tags.")]

    asked = await _chat(client, chat_headers, thread_id, question="add 150 lunch in Chase and show my tags")
    assert asked["pending_confirmation"] is True

    reply = await _chat(client, chat_headers, thread_id, confirm=True)

    assert reply["agents"] == ["expense", "tag"]
    assert reply["answer"] == "Added lunch.\n\nYour tags."


async def test_preference_agent_changes_a_setting(client, chat_headers, multi_agent, llm, thread_id, test_db):
    llm.script = [_on_topic(), _plan("preference"), _call("set_dark_mode", enabled=True), _say("Dark mode is on.")]

    reply = await _chat(client, chat_headers, thread_id, question="turn on dark mode")

    assert reply["agents"] == ["preference"]
    assert reply["answer"] == "Dark mode is on."
    stored = (await test_db.execute(select(user_preferences.c.is_dark_mode))).scalar_one()
    assert stored is True


async def test_tokens_of_every_ai_call_are_recorded(client, chat_headers, multi_agent, llm, thread_id, monkeypatch):
    recorded = []
    monkeypatch.setattr(multi_agent_service, "record_request", lambda *args: recorded.append(args))

    def counted(message):
        message.usage_metadata = {"input_tokens": 10, "output_tokens": 1, "total_tokens": 11}
        message.response_metadata = {"model_name": "fake"}
        return message

    llm.script = [counted(m) for m in (_on_topic(), _plan("bank", "tag"), _say("Banks."), _say("Tags."))]

    await _chat(client, chat_headers, thread_id, question="show my banks and my tags")

    ((_, _, input_tokens, output_tokens, _),) = recorded
    assert (input_tokens, output_tokens) == (40, 4)


async def test_off_topic_message_is_refused_before_planning(client, chat_headers, multi_agent, llm, thread_id):
    llm.script = [_say("no")]

    reply = await _chat(client, chat_headers, thread_id, question="write python code")

    assert reply["answer"] == OUT_OF_SCOPE_REPLY
    assert reply["agents"] == []
    assert len(llm.calls) == 1  # only the topic check
