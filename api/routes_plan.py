"""Plan, goals, recurring, integrity and dashboard routes."""
from __future__ import annotations

from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends

from api.deps import get_conn
from api.schemas import (
    CopyPlanBody,
    GoalCreate,
    GoalUpdate,
    PostDueBody,
    RecurringCreate,
    SetPlanBody,
)
from core.periods import month_range, period_of
from modules import budget, goals, planner, recurring, reports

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
def list_goals_route(conn=Depends(get_conn)) -> dict:
    return {"items": goals.list_goals(conn)}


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
        today_day = datetime.now(timezone.utc).day
    results = recurring.post_due(conn, body.period, today_day)
    already = sum(1 for r in results if r["already_posted"])
    return {"posted": results, "already": already}


# ---- Integrity ----

@router.get("/integrity", response_model=dict)
def integrity_route(conn=Depends(get_conn)) -> dict:
    today = date.today().isoformat()
    tb = reports.trial_balance(conn, today)
    total_dr = sum(r["dr_minor"] for r in tb)
    total_cr = sum(r["cr_minor"] for r in tb)
    ok = total_dr == total_cr
    return {
        "ok": ok,
        "checks": [
            {
                "name": "trial_balance",
                "ok": ok,
                "detail": {
                    "date": today,
                    "total_dr_minor": total_dr,
                    "total_cr_minor": total_cr,
                    "balanced": ok,
                },
            }
        ],
    }


# ---- Dashboard (top level, not under /plan) ----

dashboard_router = APIRouter(tags=["dashboard"])


@dashboard_router.get("/dashboard", response_model=dict)
def dashboard_route(
    as_of: str | None = None,
    conn=Depends(get_conn),
) -> dict:
    if as_of is None:
        as_of = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    period = period_of(as_of)
    date_from, date_to = month_range(period)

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
