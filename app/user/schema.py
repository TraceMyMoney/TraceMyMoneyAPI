import uuid
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field, field_validator


class UserModel(BaseModel):
    """User DB model."""

    id: str | None = Field(default=None, alias="_id")
    username: str = Field(..., min_length=7, max_length=20)
    email: str
    password: str
    is_subscribed_to_emails: bool = True
    is_admin: bool = False
    chatbot_enabled: bool = False
    is_disabled: bool = False
    email_verified_at: datetime | None = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)

    @field_validator("id", mode="before")
    @classmethod
    def convert_objectid_to_str(cls, v):
        """Convert UUID to string if needed."""
        if isinstance(v, uuid.UUID):
            return str(v)
        return v

    model_config = {
        "populate_by_name": True,
        "json_schema_extra": {
            "example": {
                "username": "johndoe",
                "email": "john@example.com",
                "is_subscribed_to_emails": True,
            }
        },
    }


class UserBase(BaseModel):
    """Base user schema."""

    email: EmailStr
    username: str

    @field_validator("username")
    @classmethod
    def validate_username(cls, value: str):
        if len(value) < 7 or len(value) > 20:
            raise ValueError("Username must be at least 8-20 characters long.")
        return value


class UserCreate(UserBase):
    """Schema for creating a user (registration)."""

    password: str
    is_subscribed_to_emails: bool | None = True

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: str):
        if len(value) < 8:
            raise ValueError("Password must be at least 8 characters long.")
        return value


class UserUpdate(BaseModel):
    """Schema for updating a user."""

    email: EmailStr | None = None
    username: str | None = Field(None, min_length=7, max_length=20)
    password: str | None = Field(None, min_length=8)
    is_subscribed_to_emails: bool | None = None


class UserResponse(UserBase):
    """User schema for API responses."""

    id: str = Field(..., alias="_id")
    is_subscribed_to_emails: bool
    created_at: datetime

    model_config = {
        "populate_by_name": True,
        "from_attributes": True,
    }


class UserInDB(UserBase):
    """User schema as stored in database."""

    id: str = Field(..., alias="_id")
    hashed_password: str
    is_subscribed_to_emails: bool
    created_at: datetime
    updated_at: datetime

    model_config = {
        "populate_by_name": True,
    }


class ProfileUpdate(BaseModel):
    username: str | None = Field(None, min_length=7, max_length=20)
    email: EmailStr | None = None


class PasswordChange(BaseModel):
    current_password: str
    new_password: str = Field(..., min_length=8)


class AdminUserItem(BaseModel):
    id: str
    username: str
    email: str
    is_admin: bool
    chatbot_enabled: bool
    is_disabled: bool
    created_at: datetime


class AdminUserListResponse(BaseModel):
    users: list[AdminUserItem]
    total: int
    page_number: int
    per_page: int


class AdminSetChatbotAccess(BaseModel):
    chatbot_enabled: bool


class AdminSetIsAdmin(BaseModel):
    is_admin: bool


class AdminSetDisabled(BaseModel):
    is_disabled: bool
