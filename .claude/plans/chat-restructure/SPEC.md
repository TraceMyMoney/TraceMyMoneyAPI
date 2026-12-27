# SPEC: Chat restructure

## Problem

The chatbot works, but its code is hard to find your way around and hard to extend:

- `app/chat/service.py` (403 lines) holds the system prompt, tool categories, conversation memory, error messages, token tracking, response shaping, the fast path and the agent.
- `app/chat/tools.py` (910 lines) defines all 24 tools inside one `build_tools()` function.
- Adding a tool means editing the tool code, the returned list, the category sets and the prompt. Nothing checks that they agree.
- `app/email/jobs.py` imports `app.chat.report`, so email depends on the chatbot for something that is not chat.
- `tools.py` uses `UserRepository` and `EmailJobRepository` directly, skipping the service layer.

## Goal

One clear home for each concern, with **no change in what users or the LLM see**.

## Target layout

```
app/chat/
├── router.py            # unchanged
├── schema.py            # unchanged
├── service.py           # AgentChatService: ask() and confirm() only
├── fast_path.py         # simple commands answered without the LLM
├── agent/
│   ├── __init__.py
│   ├── graph.py         # build_graph(): tools + LLM + prompt + memory
│   ├── prompt.py        # SYSTEM_PROMPT, system_prompt()
│   ├── memory.py        # the one shared checkpointer, scoped_thread_id()
│   └── response.py      # extract_response, friendly_error, token usage
└── tools/
    ├── __init__.py      # build_tools(): joins the groups in today's order
    ├── registry.py      # ALWAYS_INCLUDED_TOOLS, TOOL_CATEGORIES
    ├── common.py        # helpers used by more than one group
    ├── expense.py       # lookups, create, transfer, edit, delete
    ├── bank.py
    ├── tag.py
    ├── report.py        # export_expenses, email_expenses
    └── preference.py

app/report/              # not an entity: no table, no routes
├── __init__.py
├── service.py           # today's app/chat/report.py
├── export.py            # today's app/chat/export.py
└── fonts/
```

Import direction: `router -> service -> agent, fast_path -> tools -> entity services`. Nothing in `tools/` imports from `agent/` or `service.py`.

## Must not change

1. The `/user/chat` request and response, including status codes.
2. Tool names, docstrings, arguments and **order**. The LLM reads all of these.
3. The system prompt, character for character.
4. `user_id` is captured by closure and is never a tool argument.
5. Write tools pause for approval, and nothing is written before it.
6. Exactly one checkpointer per process, with keys of the form `user_id:thread_id`.
7. `confirm()` always builds the graph with the full tool list, never a category subset.
8. `from app.chat.tools import build_tools` keeps working.

## Out of scope

- Moving conversation memory to Postgres, or cleaning up old threads.
- Changing the prompt wording, the tools' behaviour or the LLM provider.
- `app/core/jev_insights.py`. It stays in `core` because `entry_tag/service.py` uses it too.
- `app/chat/router.py` returning `str(e)` in its 500 response. This can leak internal details and deserves its own bug fix.

## MCP and chatbot

No MCP change: there is no new endpoint, data or action, and `mcp_server/` does not import from `app/chat/`. The chatbot keeps the same 24 tools.

## Database and deploy

No migration, no new dependency and no new environment variable. As with every deploy, the restart clears in-memory chats and any confirmation still waiting.

## Done when

- The layout matches the one above, and `app/chat/tools.py`, `app/chat/report.py` and `app/chat/export.py` are gone.
- Nothing under `app/chat/` imports a `repository.py`.
- Nothing outside `app/chat/`, apart from `app/main.py` and `app/core/deps.py`, imports from `app.chat`.
- The safety-net tests from Stage 1 pass with their expected values unchanged.
- The full test suite is no worse than the baseline recorded in `PLAN.md`.
