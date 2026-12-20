"""Plan, goals, recurring, integrity and dashboard routes."""
from __future__ import annotations

import csv
import io

from fastapi import APIRouter, Depends
from fastapi.responses import Response

from api.deps import get_conn
from api.schemas import (
    CopyPlanBody,
    GoalCreate,
    GoalUpdate,
    PostDueBody,
    RecurringCreate,
    SetPlanBody,
)
from core import periods
from core.errors import ValidationError
from core.periods import month_range, period_of
from modules import budget, exports, goals, planner, recurring, reports
from tools import integrity as integrity_tool

router = APIRouter(prefix="/plan", tags=["plan"])


# ---- Fixed-path routes (before /{period} to avoid matching) ----

@router.get("/safe-to-spend", response_model=dict)
def safe_to_spend_route(
    as_of: str | None = None,
    conn=Depends(get_conn),
) -> dict:
    return planner.safe_to_spend(conn, as_of=as_of)


@router.get("/forecast", response_model=list[dict])
def forecast_route(
    months: int = 3,
    conn=Depends(get_conn),
) -> list[dict]:
    return planner.forecast(conn, months=months)


# ---- Goals ----

@router.get("/goals", response_model=dict)
def list_goals_route(
    today: str | None = None,
    conn=Depends(get_conn),
) -> dict:
    return {"items": goals.list_goals(conn, today=today)}


@router.post("/goals", status_code=201, response_model=dict)
def create_goal_route(
    body: GoalCreate,
    conn=Depends(get_conn),
) -> dict:
    id_ = goals.create(
        conn,
        name=body.name,
        account_id=body.account_id,
        target_minor=body.target_minor,
        monthly_planned_minor=body.monthly_planned_minor,
        target_date=body.target_date,
        status=body.status,
    )
    return {"id": id_}


@router.put("/goals/{goal_id}", response_model=dict)
def update_goal_route(
    goal_id: int,
    body: GoalUpdate,
    conn=Depends(get_conn),
) -> dict:
    update_fields = body.model_dump(exclude_unset=True)
    goals.update(conn, goal_id, **update_fields)
    return {"ok": True}


# ---- Recurring ----

@router.get("/recurring", response_model=dict)
def list_recurring_route(conn=Depends(get_conn)) -> dict:
    return {"items": recurring.list_recurring(conn)}


@router.post("/recurring", status_code=201, response_model=dict)
def create_recurring_route(
    body: RecurringCreate,
    conn=Depends(get_conn),
) -> dict:
    id_ = recurring.create(conn, **body.model_dump())
    return {"id": id_}


@router.post("/recurring/post-due", response_model=dict)
def post_due_route(
    body: PostDueBody,
    conn=Depends(get_conn),
) -> dict:
    today_day = body.today_day
    if today_day is None:
        today_day = int(periods.today_local()[8:10])
    results = recurring.post_due(conn, body.period, today_day)
    already = sum(1 for r in results if r["already_posted"])
    return {"posted": results, "already": already}


# ---- Integrity ----

@router.get("/integrity", response_model=dict)
def integrity_route(conn=Depends(get_conn)) -> dict:
    # One definition of "correct": delegate to the real checker. A bespoke
    # trial balance here could report ok while tools/integrity.py is red.
    checks = integrity_tool.check_all(conn)
    return {"ok": all(c["ok"] for c in checks), "checks": checks}


# ---- CSV export ----

@router.get("/export/{table}")
def export_csv_route(table: str, conn=Depends(get_conn)) -> Response:
    if table not in exports.COLUMNS:
        raise ValidationError(
            "unknown_export_table",
            "choose from: " + ", ".join(exports.table_names()),
        )
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(exports.header_for(table))
    writer.writerows(exports.rows_for(conn, table))
    return Response(
        content=buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{table}.csv"'},
    )


# ---- Dashboard (top level, not under /plan) ----

dashboard_router = APIRouter(tags=["dashboard"])


@dashboard_router.get("/dashboard", response_model=dict)
def dashboard_route(
    as_of: str | None = None,
    conn=Depends(get_conn),
) -> dict:
    if as_of is None:
        as_of = periods.today_local()

    period = period_of(as_of)
    date_from, date_to = month_range(period)
    # "This month" income/expense should stop at the view date, not run to the
    # calendar month-end, so a mid-month view shows what has actually happened.
    if as_of < date_to:
        date_to = as_of

    return {
        "as_of": as_of,
        "net_worth": reports.net_worth(conn, as_of),
        "this_month": reports.income_vs_expense(conn, date_from, date_to),
        "balances": reports.account_balances(conn, as_of),
        "safe_to_spend": planner.safe_to_spend(conn, as_of=as_of),
        "plan": budget.plan_vs_actual(conn, period, today=as_of),
        "forecast": planner.forecast(conn, months=3, as_of=as_of),
    }


# ---- Dynamic /{period} routes ----

@router.get("/{period}", response_model=dict)
def plan_vs_actual_route(
    period: str,
    conn=Depends(get_conn),
) -> dict:
    return budget.plan_vs_actual(conn, period)


@router.put("/{period}", response_model=dict)
def set_plan_route(
    period: str,
    body: SetPlanBody,
    conn=Depends(get_conn),
) -> dict:
    rows = [{"account_id": r.account_id, "planned_minor": r.planned_minor}
            for r in body.rows]
    n = budget.set_plan(conn, period, rows)
    return {"written": n}


@router.post("/{period}/copy", response_model=dict)
def copy_plan_route(
    period: str,
    body: CopyPlanBody,
    conn=Depends(get_conn),
) -> dict:
    n = budget.copy_plan(conn, body.from_period, period)
    return {"copied": n}
