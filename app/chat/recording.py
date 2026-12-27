from app.chat.threads.service import ChatThreadService


class RecordedChatService:
    def __init__(self, chat_service, threads: ChatThreadService):
        self.chat_service = chat_service
        self.threads = threads

    async def ask(self, user_id: str, thread_id: str, question: str) -> dict:
        await self.threads.record_question(user_id, thread_id, question)
        reply = await self.chat_service.ask(user_id, thread_id, question)
        await self.threads.record_reply(user_id, thread_id, reply)
        return reply

    async def confirm(self, user_id: str, thread_id: str, approve: bool) -> dict:
        reply = await self.chat_service.confirm(user_id, thread_id, approve)
        await self.threads.record_reply(user_id, thread_id, reply)
        return reply

    async def stream_ask(self, user_id: str, thread_id: str, question: str):
        await self.threads.record_question(user_id, thread_id, question)
        async for event in self.chat_service.stream_ask(user_id, thread_id, question):
            await self._record_result(user_id, thread_id, event)
            yield event

    async def stream_confirm(self, user_id: str, thread_id: str, approve: bool):
        async for event in self.chat_service.stream_confirm(user_id, thread_id, approve):
            await self._record_result(user_id, thread_id, event)
            yield event

    async def _record_result(self, user_id: str, thread_id: str, event: dict) -> None:
        if event["type"] == "result":
            await self.threads.record_reply(user_id, thread_id, event)
