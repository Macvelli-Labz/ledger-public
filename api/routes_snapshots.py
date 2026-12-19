"""Snapshot routes — thin validators that call the module layer."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from api.deps import get_conn
from api.schemas import SnapshotCreate
from core.ledger import natural_balance
from modules import snapshots

router = APIRouter(prefix="/snapshots", tags=["snapshots"])


@router.get("/status", response_model=list[dict])
def snapshot_status_route(
    as_of: str | None = None,
    stale_days: int = 31,
    conn=Depends(get_conn),
) -> list[dict]:
    return snapshots.status(conn, as_of=as_of, stale_days=stale_days)


@router.get("/{account_id}/latest", response_model=dict)
def snapshot_latest_route(
    account_id: int,
    conn=Depends(get_conn),
) -> dict:
    row = snapshots.latest(conn, account_id)
    if row is None:
        return {"snapshot": None}
    snapshot = dict(row)
    # The stored row is facts only; the difference is derived at read time so
    # the documented response shape survives the facts-only schema.
    snapshot["difference_minor"] = (
        int(snapshot["actual_balance_minor"])
        - natural_balance(conn, account_id, snapshot["as_of_date"])
    )
    return {"snapshot": snapshot}


@router.post("", status_code=201, response_model=dict)
def create_snapshot_route(
    body: SnapshotCreate,
    conn=Depends(get_conn),
) -> dict:
    # record() opens its own tx; do NOT wrap it.
    return snapshots.record(
        conn,
        body.account_id,
        body.as_of_date,
        body.actual_minor,
        adjust=body.adjust,
        note=body.note,
    )
