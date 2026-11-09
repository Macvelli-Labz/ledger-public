"""Account routes — thin validators that call the module layer."""
from __future__ import annotations

from fastapi import APIRouter, Depends

from api.deps import get_conn
from api.schemas import AccountCreate, AccountOut
from core.db import tx
from modules import accounts

router = APIRouter(prefix="/accounts", tags=["accounts"])


@router.get("", response_model=list[AccountOut])
def list_accounts_route(
    type: str | None = None,
    subtype: str | None = None,
    include_archived: bool = False,
    conn=Depends(get_conn),
) -> list[AccountOut]:
    rows = accounts.list_accounts(conn, type=type, subtype=subtype, include_archived=include_archived)
    return [AccountOut.model_validate(dict(r)) for r in rows]


@router.post("", status_code=201, response_model=dict)
def create_account_route(
    body: AccountCreate,
    conn=Depends(get_conn),
) -> dict:
    with tx(conn):
        new_id = accounts.create(
            conn,
            body.code,
            body.name,
            body.type,
            body.subtype,
            body.is_liquid,
            body.essential,
            body.sort_order,
        )
    return {"id": new_id}
