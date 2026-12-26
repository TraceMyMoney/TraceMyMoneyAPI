"""Conversation memory: which past messages the agent can see.

  - Conversation memory lives in a single process-wide `InMemorySaver`,
    keyed by thread_id. Since that's a shared cache across every user's
    conversations, a bare client-supplied thread_id is NOT trusted as the
    key on its own (two different users' frontends could in principle
    generate/guess the same id) - it's always namespaced with the
    authenticated user_id server-side first (scoped_thread_id), so a
    collision can only ever land inside that same user's own history.
  - In-memory only: conversation state (including any pending
    confirmation) is lost on server restart. Acceptable for now; swap
    `InMemorySaver` for a persistent checkpointer if that becomes a
    problem.
"""

from langgraph.checkpoint.memory import InMemorySaver

# Shared across every request/user - see module docstring on why bare
# thread_id isn't used as the key directly.
checkpointer = InMemorySaver()


def scoped_thread_id(user_id: str, thread_id: str) -> str:
    return f"{user_id}:{thread_id}"
