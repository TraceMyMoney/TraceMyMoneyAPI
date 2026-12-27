import json

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import StreamingResponse

from app.chat.schema import ChatRequest, ChatResponse
from app.core.deps import ChatServiceDep, CurrentUser

router = APIRouter()


async def to_json_lines(events):
    async for event in events:
        yield json.dumps(event) + "\n"


@router.post("/chat", response_model=ChatResponse)
async def chat(
    request: ChatRequest,
    current_user: CurrentUser,
    service: ChatServiceDep,
):
    # Per-user entitlement, granted by an admin (see /admin/users) - not
    # just hidden in the UI, the API itself is blocked for anyone without
    # access, even if they call it directly.
    if not current_user.chatbot_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="The AI chatbot isn't enabled for your account yet.",
        )
    try:
        user_id = str(current_user.id)

        if request.confirm is not None:
            result = await service.confirm(user_id, request.thread_id, request.confirm)
        else:
            if not request.question:
                raise HTTPException(status_code=400, detail="question is required")
            result = await service.ask(user_id, request.thread_id, request.question)

        return ChatResponse(**result)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/chat/stream")
async def chat_stream(request: ChatRequest, current_user: CurrentUser, service: ChatServiceDep):
    if not current_user.chatbot_enabled:
        raise HTTPException(status_code=403, detail="The AI Chatbot isn't enabled for your account !")

    user_id = str(current_user.id)
    if request.confirm is not None:
        events = service.stream_confirm(user_id, request.thread_id, request.confirm)
    elif request.question:
        events = service.stream_ask(user_id, request.thread_id, request.question)
    else:
        raise HTTPException(status_code=400, detail="question is required")

    return StreamingResponse(
        to_json_lines(events),
        media_type="application/x-ndjson",
        headers={"X-Accel-Buffering": "no"},  # stop nginx from holding the lines back
    )
