from fastapi import APIRouter, HTTPException, Query, status

from app.core.deps import AdminUser, CurrentUser, UserServiceDep
from app.core.security import issue_tokens
from app.user.schema import (
    AdminSetChatbotAccess,
    AdminSetDisabled,
    AdminSetIsAdmin,
    AdminUserItem,
    AdminUserListResponse,
    PasswordChange,
    ProfileUpdate,
)

router = APIRouter()
admin_router = APIRouter()


def _profile(user) -> dict:
    return {"username": user.username, "email": user.email, "created_at": user.created_at.isoformat()}


@router.get("/")
async def get_profile(current_user: CurrentUser):
    return _profile(current_user)


@router.patch("/")
async def update_profile(payload: ProfileUpdate, current_user: CurrentUser, user_service: UserServiceDep):
    """Change username and/or email. Returns fresh tokens too, because the
    username is carried inside the login token."""
    try:
        user = await user_service.update_profile(current_user.id, payload.username, payload.email)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    access, refresh = issue_tokens(user)
    return {**_profile(user), "token": access, "refresh_token": refresh}


@router.post("/password")
async def change_password(payload: PasswordChange, current_user: CurrentUser, user_service: UserServiceDep):
    try:
        await user_service.change_password(current_user.id, payload.current_password, payload.new_password)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    return {"message": "SUCCESS"}


@admin_router.get("/users", response_model=AdminUserListResponse)
async def list_users(
    admin_user: AdminUser,
    user_service: UserServiceDep,
    page_number: int = Query(1, ge=1),
    per_page: int = Query(5, ge=1, le=100),
    search: str | None = Query(None),
):
    """Admin-only: paginated user list for the admin dashboard."""
    page_users, total = await user_service.list_all_users(page_number=page_number, per_page=per_page, search=search)
    return AdminUserListResponse(
        users=[AdminUserItem(**u) for u in page_users],
        total=total,
        page_number=page_number,
        per_page=per_page,
    )


@admin_router.patch("/users/{user_id}/chatbot", response_model=AdminUserItem)
async def set_user_chatbot_access(
    user_id: str,
    payload: AdminSetChatbotAccess,
    admin_user: AdminUser,
    user_service: UserServiceDep,
):
    """Admin-only: grant/revoke one user's access to the AI chatbot."""
    user = await user_service.set_chatbot_enabled(user_id, payload.chatbot_enabled)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return AdminUserItem(**user)


@admin_router.patch("/users/{user_id}/admin", response_model=AdminUserItem)
async def set_user_is_admin(
    user_id: str,
    payload: AdminSetIsAdmin,
    admin_user: AdminUser,
    user_service: UserServiceDep,
):
    """Admin-only: grant/revoke another user's admin access."""
    user = await user_service.set_is_admin(user_id, payload.is_admin)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return AdminUserItem(**user)


@admin_router.patch("/users/{user_id}/disabled", response_model=AdminUserItem)
async def set_user_disabled(
    user_id: str,
    payload: AdminSetDisabled,
    admin_user: AdminUser,
    user_service: UserServiceDep,
):
    """Admin-only: lock/unlock a user's account entirely (stronger than
    revoking chatbot access - blocks login outright)."""
    user = await user_service.set_is_disabled(user_id, payload.is_disabled)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return AdminUserItem(**user)
