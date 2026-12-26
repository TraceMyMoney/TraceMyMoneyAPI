"""Turns the outcome of an agent run into the chat response, and records its token usage."""

from app.core.jev_insights import score_write_risk


def friendly_error(e: Exception) -> str:
    """Map a raised exception to a short, human-readable message - the raw
    exception (Groq error JSON, stack traces, etc.) is logged server-side
    for debugging but never shown to the user."""
    status = getattr(e, "status_code", None)
    name = type(e).__name__
    text = str(e).lower()

    # Recorded regardless of which branch below matches - surfaced on the
    # admin dashboard's usage panel (see app/core/llm_status.py) so "why is
    # chat slow/erroring" is visible without reading server logs.
    from app.core.llm import current_provider
    from app.core.llm_status import record_llm_error

    record_llm_error(current_provider(), e)

    if status == 429 or "ratelimit" in name.lower() or "rate_limit" in text:
        return (
            "Sorry, I'm a bit overloaded right now - the AI service has "
            "hit its usage limit for the moment. Please try again in a "
            "little while."
        )
    if status in (401, 403) or "authenticationerror" in name.lower():
        return "Sorry, I can't reach the AI service right now - please let the admin know."
    if status == 503 or "timeout" in name.lower() or "connectionerror" in name.lower():
        return "Sorry, the AI service is taking too long to respond. Please try again in a moment."
    return "Sorry, something went wrong. Please try again in a moment."


def record_turn_token_usage(prior_message_count: int, result: dict, category: str | None) -> None:
    """Sums usage_metadata off only the messages THIS turn added, not the
    whole thread. The checkpointer makes graph.ainvoke() return the full
    cumulative message history every time (verified directly - a second
    turn on the same thread_id comes back with every earlier turn's
    messages still in result["messages"]), so naively summing all of
    them here would re-count every prior turn's tokens on every single
    subsequent turn. Slicing off everything before `prior_message_count`
    (the length captured right before this turn's ainvoke call) is what
    isolates just the new messages."""
    from app.core.llm import current_model, current_provider
    from app.core.llm_metrics import record_request

    new_messages = result.get("messages", [])[prior_message_count:]
    input_tokens = 0
    output_tokens = 0
    for m in new_messages:
        usage = getattr(m, "usage_metadata", None)
        if usage:
            input_tokens += usage.get("input_tokens", 0) or 0
            output_tokens += usage.get("output_tokens", 0) or 0
    if input_tokens or output_tokens:
        record_request(current_provider(), current_model(), input_tokens, output_tokens, category)


async def extract_response(result: dict) -> dict:
    from app.core.llm_status import record_llm_success

    record_llm_success()
    interrupts = result.get("__interrupt__")
    if interrupts:
        if len(interrupts) > 1:
            # The model proposed more than one write action in the same
            # turn. A single Command(resume=...) can only route to one of
            # several interrupts paused in the same step, so resuming here
            # would silently confirm one action and leave the other stuck
            # (the exact "only one leg of the transfer happened" bug) -
            # refuse instead of guessing which one to resume.
            return {
                "answer": (
                    "I tried to propose more than one action at once, "
                    "which isn't safe to confirm - please try asking for "
                    "one action at a time."
                ),
                "pending_confirmation": False,
            }
        proposal = interrupts[0].value
        summary = proposal.get("summary", "Please confirm this action.")
        # Advisory only (see jev_insights.score_write_risk) - never blocks
        # the action, just decorates the confirm bubble with a warning
        # when Jev is configured and thinks this looks unusually large/
        # destructive. None (Jev unavailable/unsure) means no badge.
        risk = await score_write_risk(summary)
        return {
            "answer": summary,
            "pending_confirmation": True,
            "risk": risk,
        }
    messages = result.get("messages", [])
    answer = messages[-1].content if messages else "Sorry, I couldn't process that."
    return {"answer": answer, "pending_confirmation": False, "risk": None}
