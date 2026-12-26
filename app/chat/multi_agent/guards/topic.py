"""Checks that a message is about this ap, using Guardrails AI"""

from guardrails import AsyncGuard, OnFailAction
from guardrails.validators import FailResult, PassResult, Validator, register_validator

TOPIC_PROMPT = """
You check the messages sent to an expense tracker chat. Reply with one word, yes or no.
Yes : banks,balances, expenses, tags, reports, display settings, greetings, or a short answer to assistant's last questions.
no: anything else, such as code, general knowledge, writing or advice, even if that mentions money.
""".strip()


@register_validator(name="stalkmymoney/on_topic", data_type="string")
class OnTopicValidator(Validator):
    def __init__(self, llm, **kwargs):
        super().__init__(**kwargs)
        self.llm = llm

    async def async_validate(self, value, metadata):
        question = f"Assistant's last message: {metadata['previous_reply']}\nUser's message: {value}"
        response = await self.llm.ainvoke([("system", TOPIC_PROMPT), ("human", question)])
        if response.content.strip().lower().startswith("no"):
            return FailResult(error_message="The message is not about this app.")
        return PassResult()


async def is_on_topic(llm, message: str, previous_reply: str) -> bool:
    guard = AsyncGuard().use(OnTopicValidator(llm, on_fail=OnFailAction.NOOP))
    outcome = await guard.validate(message, metadata={"previous_reply": previous_reply})
    return outcome.validation_passed
