"""Pins everything the LLM reads: the prompt and the 24 tools (chat-restructure Stage 1).

Moving code must not change any of it. If one of these fails during a move, the
move is wrong. After a DELIBERATE change to a tool or the prompt, refresh the
snapshot and review its diff:

    UPDATE_CHAT_SNAPSHOT=1 uv run pytest tests/agent_tools/test_chat_contract.py
"""

import json
import os
from pathlib import Path

from app.chat.agent.prompt import SYSTEM_PROMPT
from app.chat.tools import build_tools
from app.chat.tools.registry import ALWAYS_INCLUDED_TOOLS, TOOL_CATEGORIES

SNAPSHOT = Path(__file__).parent / "snapshots" / "chat_contract.json"
USER_ID = "00000000-0000-0000-0000-000000000001"


def _tools():
    # Building the tools runs no query, so no database session is needed.
    return build_tools(USER_ID, None)


def _contract() -> dict:
    return {
        "system_prompt": SYSTEM_PROMPT.splitlines(),
        "tools": [
            {"name": t.name, "description": t.description, "args": t.tool_call_schema.model_json_schema()}
            for t in _tools()
        ],
    }


def test_prompt_and_tools_match_the_snapshot():
    current = _contract()
    if os.environ.get("UPDATE_CHAT_SNAPSHOT"):
        SNAPSHOT.parent.mkdir(exist_ok=True)
        SNAPSHOT.write_text(json.dumps(current, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    saved = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    # Order first: it gives a far shorter failure message than the full comparison.
    assert [t["name"] for t in current["tools"]] == [t["name"] for t in saved["tools"]]
    assert current == saved


def test_every_tool_is_always_included_or_in_exactly_one_category():
    grouped = [*ALWAYS_INCLUDED_TOOLS, *(name for names in TOOL_CATEGORIES.values() for name in names)]
    assert sorted(grouped) == sorted(t.name for t in _tools())


def test_no_tool_lets_the_llm_choose_the_user():
    for tool in _tools():
        assert "user_id" not in tool.args, tool.name
