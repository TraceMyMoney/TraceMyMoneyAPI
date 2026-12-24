# PLAN: Chat restructure

Status: IN PROGRESS. Stages 0 to 5 done and committed. Stage 6 done (2026-12-24, uncommitted) except the real LLM check, which needs a valid Groq key.
Spec: `SPEC.md` (same folder).

## Rules for every stage

- One stage at a time. Stop after each one so the user can review and commit.
- Never `git push`. Commit only when the user asks, staging files by path.
- **Move code, don't improve it.** Leave docstrings, wording and logic alone. Log ideas at the bottom.
- A stage is done when `uv run pytest` is no worse than the baseline and `uv run ruff check app tests/agent_tools` is clean.
- The Stage 1 expected values never change. If one fails, the move is wrong, not the test.

## Baseline (2026-12-24, commit `3ed5dec`)

- Tests: 179 passed, 1 failed, 1 skipped. The failure is `test_create_duplicate_expense_same_day_rejected`, already listed as a known failure in the `tags-crud` plan.
- Ruff: clean in `app/` and `tests/agent_tools/`. 45 older errors elsewhere (`mcp_server/`, `alembic/`, `scripts/`, two test files) are not part of this work.
- Tests need the `stalk_my_money_test` database, migrated to head. Set `DATABASE_URL` explicitly when migrating it, because `.env` also contains an RDS URL.

## Stages

### Stage 0: Branch

- [x] Merge `BACKEND-TASK-entity-folder-structure` into `develop` first (the user does this). `develop` does not have the `app/chat/` folder yet, so a branch cut from it today would lack the code this plan moves.
- [x] `git fetch origin && git switch -c BACKEND-TASK-chat-restructure develop`

### Stage 1: Safety net (tests only)

Today nothing tests `ask()` or `confirm()`, and only the tag, export and email tools have tests.

- [x] Add `tests/agent_tools/test_chat_contract.py`:
  - Snapshot of all 24 tools, in order: name, description and argument schema.
  - Snapshot of `SYSTEM_PROMPT` too, instead of a hash, so a failure shows the changed line.
  - Every tool is either always included or in exactly one category, and no category names a tool that doesn't exist.
  - No tool has a `user_id` argument.
- [x] Add `tests/agent_tools/test_chat_flow.py`, using a scripted fake LLM, with Jev stubbed so there are no network calls:
  - A plain question returns an answer, and the next turn on that thread sees the earlier messages.
  - Two users sending the same `thread_id` do not share history.
  - A write tool pauses with `pending_confirmation`. Approving writes the row; rejecting writes nothing.
  - `confirm()` works for a tool proposed while a category was active.
  - A fast-path command answers without calling the LLM.
  - An LLM error returns the friendly message, not the raw one.

Result: 13 tests added and passing. Full suite: 192 passed, 1 failed (the known one), 1 skipped. **This is the new baseline.** The tests were checked against four deliberate breakages (unscoped thread id, reduced tools in `confirm()`, a new checkpointer per request, reordered tools), and each was caught.

The flow tests fake the LLM and Jev in `app/core`, so they need no edits in later stages. The contract test imports the prompt and categories from `service.py`; only those import lines may change.

Commit: `[BACKEND] - Add contract and flow tests for the chatbot`

### Stage 2: Split `service.py`

- [x] `agent/prompt.py`: `SYSTEM_PROMPT`, `system_prompt()`.
- [x] `agent/memory.py`: the checkpointer and `scoped_thread_id()`. Create the checkpointer here only.
- [x] `agent/response.py`: `extract_response`, `friendly_error`, `record_turn_token_usage`.
- [x] `agent/graph.py`: `build_graph(db, user_id, tool_category, export_box)`.
- [x] `fast_path.py`: `try_fast_path(db, user_id, question)`.
- [x] `service.py` keeps `AgentChatService` with `ask()` and `confirm()`. `deps.py` does not change.
- [x] Split the long module docstring so each part sits with the code it explains.
- [x] The tool categories move into `graph.py` for now, and to `tools/registry.py` in Stage 4.
- [x] Update the `SYSTEM_PROMPT` and category imports in `test_tag_tools.py` and `test_chat_contract.py`.

Result: `service.py` went from 403 to 83 lines. Full suite same as the baseline: 192 passed, 1 failed (the known one), 1 skipped. The snapshot file is unchanged.

Commit: `[BACKEND] - Split chat service into prompt, memory, graph and response`

### Stage 3: Move reports to `app/report/`

Done before the tools split, so `tools/report.py` is written once with its final imports.

- [x] Move `chat/report.py` to `report/service.py`, and `chat/export.py` and `chat/fonts/` to `report/`, using `git mv`. Keep `fonts/` beside `export.py`, which finds it by relative path.
- [x] Update the imports in `chat/tools.py` and `email/jobs.py`. The import inside `_expense_report()` can move to the top of the file.
- [x] Check that a PDF containing ₹ still builds. The fonts load when `export.py` is imported, so a wrong path stops the app at startup.

Result: PDF and CSV files built from the same rows by the old and new code are byte-for-byte identical. Outside `app/chat/`, only `main.py` and `deps.py` import from it now. Full suite same as the baseline.

Commit: `[BACKEND] - Move expense report building out of chat`

### Stage 4: Split `tools.py`

- [x] `tools/registry.py`: the always-included set and the categories.
- [x] `tools/common.py`: bank and tag lookup by name. (`_entries` was planned here too, but only the tag tools use it, so it is in `tag.py`.)
- [x] Move one group at a time, running the Stage 1 tests after each: `preference`, `tag`, `bank`, `report`, `expense`. Each file has a `build_<group>_tools(...)` function.
  - `_add_single_entry` and `_parse_optional_date` go in `expense.py`; `_checked_tag_name` goes in `tag.py`. Nothing else uses them.
  - `reorder_banks` goes in `preference.py` and needs the bank lookup.
- [x] `tools/__init__.py`: `build_tools()` with the same signature, returning the tools in **today's order**. Joining the groups naively would change it: `spending_summary` sits after the report tools.
- [x] Update the tests that replace `interrupt`. They patch `app.chat.tools`, but each group file will import its own copy, so tag tests must patch `app.chat.tools.tag`.
- [x] Update the `mask_email` and `MAX_REPORT_EMAILS_PER_HOUR` imports in `test_email_report.py`.

Result:
- The order lives in `TOOL_ORDER` in `registry.py`. `build_tools()` raises an error if a tool is missing from it, so a new tool cannot be dropped silently.
- All groups were moved in one scripted step instead of one at a time. The script copied each function's source, so nothing was retyped.
- A one-off script ran 55 replies covering all 24 tools (declined and approved) through the old and new code on a temporary database: no differences.
- Full suite same as the baseline, and the snapshot file is unchanged.

Commit: `[BACKEND] - Split chatbot tools into one file per area`

### Stage 5: Fix the layer skips

The only stage that changes code rather than moving it.

- [x] Add `UserService.get_email(user_id)` and use it in `email_expenses`.
- [x] Add `count_recent_jobs(db, user_id, kind, since)` to `app/email/outbox.py` and use it there too.
- [x] Confirm that `grep -rn "repository" app/chat` finds no imports.
- [x] The hourly cap test in `test_email_report.py` must pass unchanged.

Result: nothing in `app/chat/` imports a repository. The hourly cap test passes unchanged, the old-versus-new tool comparison still shows no differences, and the full suite is the same as the baseline.

Commit: `[BACKEND] - Stop chat tools from calling repositories directly`

### Stage 6: Docs and final check

- [x] Update `CLAUDE.md`: the "Internal chatbot tool" steps, the "Not entities" list, and the Chatbot and LLM sections.
- [x] Update the folder list in `README.md`, and the path comments in `core/llm.py` and `core/jev_insights.py`.
- [x] Run the full test suite and compare it with the baseline.
- [x] Build the Docker image and make one PDF inside it, to prove the fonts were copied.
- [ ] Try it with the real LLM: a lookup, an approved expense, a rejected delete, a PDF download and "turn on dark mode".

Result:
- Full suite: 192 passed, 1 failed (the known one), 1 skipped. Same as the baseline.
- The Docker image (Python 3.11) loads the app, builds all 24 tools and makes a PDF with the bundled font.
- The real LLM check was tried and is still open: Groq answered 401 `expired_api_key` for the key in `.env`. The chatbot returned its friendly error for every message.

Commit: `[BACKEND] - Update docs for the new chat structure`

## Risks

| Risk | Guard |
|---|---|
| Tool order or wording changes, so the LLM behaves differently | Prompt and tool snapshot (Stage 1) |
| Two checkpointers, so confirmations are lost | Created only in `memory.py`; pause-and-approve test |
| `confirm()` gets a reduced tool list | Test with an active category |
| Fonts are missing after the move | PDF check in Stage 3 and in Docker |

Rollback: each stage is its own commit, so revert that commit. There is no data to undo.

## Decisions

1. `app/report/` is a shared module, not an entity, so it does not get the five entity files. `app/email/` already works this way.
2. Each tool group is a plain function, not a class or an auto-discovery system. It matches the current closure style and keeps the order explicit.
3. Existing names lose their leading underscore when another file needs to import them.

## Later, not in this plan

- `/user/chat` returns `str(e)` in its 500 response.
- Conversation memory grows until the process restarts.

## Problems log

Format: What happened / Cause / Fix / General or one-off?

- **What happened:** the first baseline run had 272 errors. **Cause:** the `stalk_my_money_test` database did not exist locally. **Fix:** created it and ran the migrations. **General?** yes: check that the test database exists before trusting a failing run.
- **What happened:** the real LLM check could not run. **Cause:** the Groq key in `.env` has expired. **Fix:** needs a new key from the user. **General?** one-off.
