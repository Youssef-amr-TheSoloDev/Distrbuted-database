from pydantic import BaseModel, Field
from uuid import UUID
from decimal import Decimal
from typing import Optional


class AccountCreate(BaseModel):
    owner_name: str = Field(..., min_length=1, description="Name of the account owner")
    initial_balance: Decimal = Field(default=Decimal("0.00"), ge=0, description="Initial balance")


class AccountResponse(BaseModel):
    account_id: UUID
    owner_name: str
    balance: Decimal

    class Config:
        from_attributes = True


class TransferCreate(BaseModel):
    from_id: UUID = Field(..., description="Source account ID")
    to_id: UUID = Field(..., description="Destination account ID")
    amount: Decimal = Field(..., gt=0, description="Transfer amount")
    idempotency_key: UUID = Field(..., description="Unique key for idempotent transfer")


class TransferResponse(BaseModel):
    transaction_id: UUID
    idempotency_key: UUID
    from_account_id: UUID
    to_account_id: UUID
    amount: Decimal
    status: str
    created_at: str

    class Config:
        from_attributes = True


class ErrorResponse(BaseModel):
    error: str
    detail: Optional[str] = None