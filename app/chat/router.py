from fastapi import APIRouter, HTTPException, status

from app.chat.schema import ChatRequest, ChatResponse
from app.core.deps import ChatServiceDep, CurrentUser

router = APIRouter()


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
