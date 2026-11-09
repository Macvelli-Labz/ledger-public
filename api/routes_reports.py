"""Report routes — thin validators that call the module layer."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from api.deps import get_conn
from modules import reports

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("/net-worth", response_model=dict)
def net_worth_route(
    as_of: str | None = None,
    conn=Depends(get_conn),
) -> dict:
    from datetime import date, timezone

    if as_of is None:
        as_of = date.today().isoformat()
    return reports.net_worth(conn, as_of)


@router.get("/net-worth-trend", response_model=list[dict])
def net_worth_trend_route(
    from_: str = Query(..., alias="from"),
    to: str = Query(...),
    conn=Depends(get_conn),
) -> list[dict]:
    return reports.net_worth_trend(conn, from_, to)


@router.get("/spending", response_model=list[dict])
def spending_route(
    from_: str = Query(..., alias="from"),
    to: str = Query(...),
    conn=Depends(get_conn),
) -> list[dict]:
    return reports.spending_by_category(conn, from_, to)


@router.get("/cashflow", response_model=list[dict])
def cashflow_route(
    from_: str = Query(..., alias="from"),
    to: str = Query(...),
    conn=Depends(get_conn),
) -> list[dict]:
    return reports.cashflow(conn, from_, to)


@router.get("/trial-balance", response_model=list[dict])
def trial_balance_route(
    as_of: str | None = None,
    conn=Depends(get_conn),
) -> list[dict]:
    from datetime import date

    if as_of is None:
        as_of = date.today().isoformat()
    return reports.trial_balance(conn, as_of)


@router.get("/income-vs-expense", response_model=dict)
def income_vs_expense_route(
    from_: str = Query(alias="from"),
    to: str = Query(),
    conn=Depends(get_conn),
) -> dict:
    return reports.income_vs_expense(conn, from_, to)
