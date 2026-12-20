"""Transaction routes — thin validators that call the module layer."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from api.deps import get_conn
from api.schemas import ReplaceBody, ReverseBody, TransactionCreate, TransactionListOut
from core.db import tx
from core.ledger import reverse
from modules import transactions
from modules.accounts import get as _get_account

router = APIRouter(prefix="/transactions", tags=["transactions"])


@router.post("/preview", response_model=dict)
def preview_transaction_route(
    body: TransactionCreate,
    conn=Depends(get_conn),
) -> dict:
    """Return a balanced set of lines without writing anything."""
    lines = transactions.build_lines(
        conn,
        body.kind,
        body.amount_minor,
        from_account_id=body.from_account_id,
        to_account_id=body.to_account_id,
        category_account_id=body.category_account_id,
        interest_minor=body.interest_minor,
    )
    result_lines = []
    for line in lines:
        acct = _get_account(conn, line.account_id)
        result_lines.append({
            "account_id": line.account_id,
            "name": acct["name"],
            "debit_minor": line.debit_minor if line.debit_minor else 0,
            "credit_minor": line.credit_minor if line.credit_minor else 0,
        })
    return {"lines": result_lines}


@router.post("", status_code=201, response_model=dict)
def create_transaction_route(
    body: TransactionCreate,
    conn=Depends(get_conn),
) -> dict:
    # transactions.create generates its own source_key (manual_<uuid4>) — the
    # idempotency key is a module concern, not the route's.
    new_id = transactions.create(
        conn,
        body.kind,
        body.entry_date,
        body.description,
        body.amount_minor,
        from_account_id=body.from_account_id,
        to_account_id=body.to_account_id,
        category_account_id=body.category_account_id,
        interest_minor=body.interest_minor,
    )
    return {"id": new_id}


@router.get("", response_model=TransactionListOut)
def list_transactions_route(
    from_: str | None = Query(None, alias="from"),
    to: str | None = None,
    account_id: int | None = None,
    q: str | None = None,
    hide_reversals: bool = False,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    conn=Depends(get_conn),
) -> TransactionListOut:
    items = transactions.list_entries(
        conn,
        date_from=from_,
        date_to=to,
        account_id=account_id,
        query=q,
        hide_reversals=hide_reversals,
        limit=limit,
        offset=offset,
    )
    total = transactions.count_entries(
        conn,
        date_from=from_,
        date_to=to,
        account_id=account_id,
        query=q,
        hide_reversals=hide_reversals,
    )
    return TransactionListOut(
        items=items, total=total, limit=limit, offset=offset
    )


@router.get("/{entry_id}", response_model=dict)
def get_transaction_route(
    entry_id: int,
    conn=Depends(get_conn),
) -> dict:
    return transactions.get_entry(conn, entry_id)


@router.post("/{entry_id}/reverse", response_model=dict)
def reverse_transaction_route(
    entry_id: int,
    body: ReverseBody | None = None,
    conn=Depends(get_conn),
) -> dict:
    with tx(conn):
        new_id = reverse(conn, entry_id, body.reason if body else "reversed")
    return {"id": new_id}


@router.post("/{entry_id}/replace", response_model=dict)
def replace_transaction_route(
    entry_id: int,
    body: ReplaceBody,
    conn=Depends(get_conn),
) -> dict:
    new_id = transactions.replace(
        conn,
        entry_id,
        body.kind,
        body.entry_date,
        body.description,
        body.amount_minor,
        reason=body.reason,
        from_account_id=body.from_account_id,
        to_account_id=body.to_account_id,
        category_account_id=body.category_account_id,
        interest_minor=body.interest_minor,
    )
    return {"id": new_id}
