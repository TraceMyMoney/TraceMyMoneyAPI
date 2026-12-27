import uuid
from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field, field_serializer, field_validator


class ExpenseEntryType(str, Enum):
    """Expense entry types."""

    EXPENSE = "expense"
    TOPUP = "topup"  # Negative amount (money added back)


class ExpenseEntryModel(BaseModel):
    """Expense entry DB model."""

    ee_id: str | int = Field(..., description="Unique entry ID")
    amount: float = Field(..., description="Amount (positive for expense, negative for topup)")
    description: str = Field(default="", max_length=200)
    entry_tags: list[str] = Field(default_factory=list, description="List of tag IDs")
    expense_entry_type: ExpenseEntryType = ExpenseEntryType.EXPENSE
    created_at: datetime | None = Field(default_factory=datetime.utcnow)

    model_config = {
        "json_schema_extra": {
            "example": {
                "ee_id": "ee_123456",
                "amount": 50.00,
                "description": "Grocery shopping",
                "entry_tags": ["tag1", "tag2"],
                "expense_entry_type": "expense",
            }
        }
    }


class ExpenseModel(BaseModel):
    """Expense DB model."""

    id: str | None = Field(default=None, alias="_id")
    user_id: str
    bank: str
    bank_name: str = ""
    day: str = ""  # Day of week or date string
    expenses: list[ExpenseEntryModel] = Field(default_factory=list)
    expense_total: float = 0.0
    remaining_amount_till_now: float = 0.0
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)

    @field_validator("id", "user_id", "bank", mode="before")
    @classmethod
    def convert_objectid_to_str(cls, v):
        """Convert UUID to string if needed."""
        if isinstance(v, uuid.UUID):
            return str(v)
        return v

    def calculate_totals(self):
        """Calculate expense totals from entries."""
        total = sum(entry.amount for entry in self.expenses if entry.amount > 0)
        topup_total = sum(entry.amount for entry in self.expenses if entry.amount < 0)
        self.expense_total = total
        return total, topup_total

    model_config = {
        "populate_by_name": True,
        "json_schema_extra": {
            "example": {
                "bank_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
                "bank_name": "Chase Checking",
                "day": "Monday",
                "expenses": [],
                "expense_total": 150.00,
                "remaining_amount_till_now": 4350.00,
            }
        },
    }


class ExpenseEntryCreate(BaseModel):
    """Schema for creating an expense entry."""

    amount: float
    description: str = Field(default="", max_length=200)
    entry_tags: list[str] = Field(default_factory=list)
    type: ExpenseEntryType = ExpenseEntryType.EXPENSE

    model_config = {
        "json_schema_extra": {
            "example": {
                "amount": 50.00,
                "description": "Grocery shopping",
                "entry_tags": ["<tag_uuid>", "<tag_uuid>"],
                "type": "expense",
            }
        }
    }


class ExpenseEntryUpdate(BaseModel):
    """Schema for updating an expense entry."""

    expense_id: str | int
    entry_id: str | int
    updated_description: str | None = Field(None, max_length=200)
    entry_tags: list[str] | None = None

    model_config = {
        "json_schema_extra": {
            "example": {
                "expense_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
                "entry_id": "ee_123456",
                "updated_description": "Updated description",
                "entry_tags": ["tag1", "tag2"],
            }
        }
    }


class ExpenseEntryResponse(BaseModel):
    """Expense entry schema for API responses."""

    ee_id: str | int
    amount: float
    description: str
    entry_tags: list[str] | None = None
    expense_entry_type: str | None = None
    created_at: datetime

    model_config = {
        "from_attributes": True,
    }


class ExpenseEntryAddRequest(BaseModel):
    """Request to add expense entries to an existing expense."""

    entries: list[ExpenseEntryCreate]


DATE_TIME_FORMAT = "%d/%m/%Y %H:%M"


class ExpenseBase(BaseModel):
    """Base expense schema."""

    bank_id: str


class ExpenseCreate(ExpenseBase):
    """Schema for creating an expense."""

    expenses: list[ExpenseEntryCreate] = Field(..., min_length=1)
    created_at: str | None = None  # Optional date string from client

    model_config = {
        "json_schema_extra": {
            "example": {
                "bank_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
                "expenses": [
                    {
                        "amount": 50.00,
                        "description": "Grocery shopping",
                        "selected_tags": ["tag1", "tag2"],
                        "type": "expense",
                    }
                ],
                "created_at": "7/2/2026 00:00",
            }
        }
    }


class ExpenseUpdate(BaseModel):
    """Schema for updating an expense."""

    bank_id: str | None = None
    expenses: list[ExpenseEntryCreate] | None = None


class ExpenseResponse(BaseModel):
    """Expense schema for API responses."""

    id: str = Field(..., alias="_id")
    user_id: str
    bank_name: str
    day: str
    expenses: list[ExpenseEntryResponse]
    expense_total: float
    topup_expense_total: float | None = 0.0
    # Total debit spend of the whole calendar day across all banks (for the daily limit warning).
    day_total: float | None = None
    remaining_amount_till_now: float
    created_at: datetime

    @field_serializer("created_at")
    def serialize_created_at(self, value: datetime) -> str:
        return value.strftime(DATE_TIME_FORMAT)

    @field_validator("id", "user_id", mode="before")
    @classmethod
    def convert_objectid(cls, v):
        if isinstance(v, uuid.UUID):
            return str(v)
        return v

    model_config = {
        "populate_by_name": True,
        "from_attributes": True,
    }


class ExpenseListResponse(BaseModel):
    """Response for expense list with totals."""

    expenses: list[ExpenseResponse]
    total_expenses: int
    non_topup_total: float
    topup_total: float
