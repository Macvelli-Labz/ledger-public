"""Account management — CRUD, resolve_key, archive.

No caching. Every query hits the DB. All SQL uses core.db with named params.
"""
from __future__ import annotations

import sqlite3


from core.db import execute, q, q1, cursor_id
from core.errors import ConflictError, NotFoundError, ValidationError

# Capture builtins before the create() parameter shadowing them.
_builtin_type = type

# ---------------------------------------------------------------------------
# Valid values
# ---------------------------------------------------------------------------

_VALID_TYPES: set[str] = {"asset", "liability", "equity", "income", "expense"}

# subtype → set of allowed types (general is excluded because it matches all)
_SUBTYPE_ALLOWED: dict[str, Optional[set[str]]] = {
    "bank": {"asset"},
    "cash": {"asset"},
    "ewallet": {"asset"},
    "investment": {"asset"},
    "property": {"asset"},
    "vehicle": {"asset"},
    "card": {"liability"},
    "loan": {"liability"},
    "general": None,  # general matches any type
}


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def resolve(conn: sqlite3.Connection, key: str) -> int:
    """Return the account id for the given resolve_key.

    Raises ``NotFoundError('unknown_resolve_key')`` when nothing matches.
    """
    row = q1(
        conn,
        "SELECT id FROM account WHERE resolve_key = :key",
        key=key,
    )
    if row is None:
        raise NotFoundError("unknown_resolve_key")
    return int(row["id"])


def get(conn: sqlite3.Connection, account_id: int) -> sqlite3.Row:
    """Return the full account row.

    Raises ``NotFoundError('account_not_found')`` when missing.
    """
    row = q1(
        conn,
        "SELECT * FROM account WHERE id = :aid",
        aid=account_id,
    )
    if row is None:
        raise NotFoundError("account_not_found")
    return row


def list_accounts(
    conn: sqlite3.Connection,
    type: str | None = None,
    subtype: str | None = None,
    include_archived: bool = False,
) -> list[sqlite3.Row]:
    """Return account rows, optionally filtered.

    Excludes archived rows unless ``include_archived=True``.
    Orders by ``sort_order, code``.
    """
    conditions: list[str] = []
    params: dict = {}

    if type is not None:
        conditions.append("type = :type")
        params["type"] = type

    if subtype is not None:
        conditions.append("subtype = :subtype")
        params["subtype"] = subtype

    if not include_archived:
        conditions.append("archived = 0")

    where = ""
    if conditions:
        where = "WHERE " + " AND ".join(conditions)

    return q(
        conn,
        f"SELECT * FROM account {where} ORDER BY sort_order, code",
        **params,
    )


def create(
    conn: sqlite3.Connection,
    code: str,
    name: str,
    type: str,
    subtype: str = "general",
    is_liquid: bool = False,
    essential: bool = True,
    sort_order: int = 100,
) -> int:
    """Create a new account.  Runs inside the caller's ``tx()``.

    Returns the new account id.
    """
    # --- Validate code ---
    if not isinstance(code, str) or not code.strip():
        raise ValidationError("bad_account")
    code = code.strip()

    # --- Validate name ---
    if not isinstance(name, str) or not name.strip():
        raise ValidationError("bad_account")
    name = name.strip()

    # --- Validate type ---
    if type not in _VALID_TYPES:
        raise ValidationError("bad_type")

    # --- Validate subtype ---
    if subtype not in _SUBTYPE_ALLOWED:
        raise ValidationError("bad_subtype")

    # Type/subtype pairing check
    allowed = _SUBTYPE_ALLOWED.get(subtype)
    if allowed is not None and type not in allowed:
        raise ValidationError("bad_subtype")

    # --- Validate boolean/int fields (use captured builtin, param shadows it) ---
    if _builtin_type(is_liquid) is not bool:
        raise ValidationError("bad_account")
    if _builtin_type(essential) is not bool:
        raise ValidationError("bad_account")
    if _builtin_type(sort_order) is not int or isinstance(sort_order, bool):
        raise ValidationError("bad_account")

    # --- Check for duplicate code (application-level check) ---
    existing = q1(
        conn,
        "SELECT id FROM account WHERE code = :code",
        code=code,
    )
    if existing is not None:
        raise ConflictError("duplicate_code")

    # --- Insert ---
    cur = execute(
        conn,
        (
            "INSERT INTO account"
            "  (code, name, type, subtype, is_liquid, essential, sort_order)"
            " VALUES (:code, :name, :t, :s, :liquid, :essential, :sort)"
        ),
        code=code,
        name=name,
        t=type,
        s=subtype,
        liquid=int(is_liquid),
        essential=int(essential),
        sort=sort_order,
    )
    return cursor_id(cur)


def archive(conn: sqlite3.Connection, account_id: int) -> None:
    """Mark an account as archived (soft-delete).

    Idempotent: already-archived accounts are a no-op.

    Refuses to archive a liquid account that has any journal line.
    """
    acc = q1(
        conn,
        "SELECT archived, is_liquid FROM account WHERE id = :aid",
        aid=account_id,
    )
    if acc is None:
        raise NotFoundError("account_not_found")

    # Already archived → idempotent success
    if acc["archived"]:
        return

    # Check for liquid account in use
    if acc["is_liquid"]:
        line_row = q1(
            conn,
            "SELECT COUNT(*) AS cnt FROM journal_line WHERE account_id = :aid",
            aid=account_id,
        )
        if line_row is not None and line_row["cnt"] > 0:
            raise ConflictError("account_in_use")

    execute(
        conn,
        "UPDATE account SET archived = 1 WHERE id = :aid",
        aid=account_id,
    )
