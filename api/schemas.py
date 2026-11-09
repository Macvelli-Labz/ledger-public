"""Pydantic v2 schemas for the API."""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class HealthOut(BaseModel):
    status: str
    db: str


class AccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str
    type: str
    subtype: str
    resolve_key: str | None
    is_liquid: bool
    essential: bool
    archived: bool
    sort_order: int


class AccountCreate(BaseModel):
    code: str
    name: str
    type: str
    subtype: str = "general"
    is_liquid: bool = False
    essential: bool = True
    sort_order: int = 100


class TransactionCreate(BaseModel):
    kind: str
    entry_date: str
    description: str
    amount_minor: int
    from_account_id: int | None = None
    to_account_id: int | None = None
    category_account_id: int | None = None
    interest_minor: int = 0


class ReverseBody(BaseModel):
    reason: str = "reversed"


class ReplaceBody(TransactionCreate):
    reason: str = "replaced"


class TransactionListOut(BaseModel):
    items: list[dict]
    total: int
    limit: int
    offset: int


class SnapshotCreate(BaseModel):
    account_id: int
    as_of_date: str
    actual_minor: int
    adjust: bool = False
    note: str | None = None


class PlanRow(BaseModel):
    account_id: int
    planned_minor: int


class SetPlanBody(BaseModel):
    rows: list[PlanRow]


class CopyPlanBody(BaseModel):
    from_period: str


class PostDueBody(BaseModel):
    period: str
    today_day: int | None = None


class RecurringCreate(BaseModel):
    description: str
    kind: str
    amount_minor: int
    day_of_month: int
    interest_minor: int = 0
    from_account_id: int | None = None
    to_account_id: int | None = None
    category_account_id: int | None = None
    active: int = 1
    start_period: str | None = None
    end_period: str | None = None


class GoalCreate(BaseModel):
    name: str
    account_id: int
    target_minor: int
    monthly_planned_minor: int = 0
    target_date: str | None = None
    status: str = "active"


class GoalUpdate(BaseModel):
    name: str | None = None
    account_id: int | None = None
    target_minor: int | None = None
    monthly_planned_minor: int | None = None
    target_date: str | None = None
    status: str | None = None
