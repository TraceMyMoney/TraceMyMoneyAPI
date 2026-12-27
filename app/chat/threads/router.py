from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.chat.threads.schema import ChatThreadDetail, ChatThreadList
from app.core.deps import ChatThreadServiceDep, CurrentUser, require_chatbot_access

router = APIRouter(dependencies=[Depends(require_chatbot_access)])


@router.get("", response_model=ChatThreadList)
async def list_threads(
    current_user: CurrentUser,
    service: ChatThreadServiceDep,
    limit: int = Query(30, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    return {"threads": await service.list_threads(str(current_user.id), limit, offset)}


@router.get("/{thread_id}", response_model=ChatThreadDetail)
async def get_thread(thread_id: str, current_user: CurrentUser, service: ChatThreadServiceDep):
    thread = await service.get_thread(str(current_user.id), thread_id)
    if thread is None:
        raise HTTPException(status_code=404, detail="Chat not found")
    return thread


@router.delete("/{thread_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_thread(thread_id: str, current_user: CurrentUser, service: ChatThreadServiceDep):
    if not await service.delete_thread(str(current_user.id), thread_id):
        raise HTTPException(status_code=404, detail="Chat not found")
