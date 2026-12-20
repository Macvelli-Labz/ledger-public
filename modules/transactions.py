"""Transactions — the only module that decides debit and credit.

``build_lines`` turns a business ``kind`` plus its account references into
balanced :class:`core.ledger.Line` objects.  ``create`` / ``replace`` wrap it in
a single :func:`core.db.tx` and post through :func:`core.ledger.post`.  This
module never writes the journal tables directly and never opens a nested
``tx()`` — corrections are reversals, not edits.
"""
from __future__ import annotations

import uuid

from core.db import q, q1, tx
from core.errors import NotFoundError, ValidationError
from core.ledger import Entry, Line, post, reverse
from modules.accounts import get as _get_account
from modules.accounts import resolve as _resolve

#: The five business kinds this slice handles.  There is no sixth.
KINDS = ("expense", "income", "transfer", "loan_payment", "opening")

#: Cash accounts — the only ``from`` / ``to`` types that move money in and out.
_CASH = ("asset", "liability")


def _account_type(conn, account_id: int) -> str:
    """Read a supplied account's ``type`` (raises ``NotFound`` if absent)."""
    return _get_account(conn, account_id)["type"]


def build_lines(
    conn,
    kind: str,
    amount_minor: int,
    *,
    from_account_id: int | None = None,
    to_account_id: int | None = None,
    category_account_id: int | None = None,
    interest_minor: int = 0,
) -> tuple[Line, ...]:
    """Decide the debit and credit lines for one business ``kind``.

    ``build_lines`` is the ONLY place in the app that decides debit and credit.
    It validates the kind, the amount, the interest, and the account types, then
    returns balanced :class:`core.ledger.Line` objects in the order the spec
    requires — debit first, and for ``loan_payment`` the liability debit, then
    the interest debit (only when ``interest_minor > 0``; a zero line would be
    rejected as ``bad_line``), then the credit.  It never posts and never writes
    the journal; it only returns lines.

    Raises :class:`core.errors.ValidationError` with ``code`` one of
    ``bad_kind``, ``bad_amount``, ``bad_interest``, ``missing_account``,
    ``wrong_account_type``, ``same_account``.
    """
    if kind not in KINDS:
        raise ValidationError("bad_kind")
    if not isinstance(amount_minor, int) or isinstance(amount_minor, bool) \
            or amount_minor <= 0:
        raise ValidationError("bad_amount")
    if not isinstance(interest_minor, int) or isinstance(interest_minor, bool):
        raise ValidationError("bad_interest")

    if kind == "expense":
        if from_account_id is None or category_account_id is None:
            raise ValidationError("missing_account")
        if _account_type(conn, category_account_id) != "expense":
            raise ValidationError("wrong_account_type")
        if _account_type(conn, from_account_id) not in _CASH:
            raise ValidationError("wrong_account_type")
        return (
            Line(category_account_id, debit_minor=amount_minor),
            Line(from_account_id, credit_minor=amount_minor),
        )

    if kind == "income":
        if to_account_id is None or category_account_id is None:
            raise ValidationError("missing_account")
        if _account_type(conn, category_account_id) != "income":
            raise ValidationError("wrong_account_type")
        if _account_type(conn, to_account_id) not in _CASH:
            raise ValidationError("wrong_account_type")
        return (
            Line(to_account_id, debit_minor=amount_minor),
            Line(category_account_id, credit_minor=amount_minor),
        )

    if kind == "transfer":
        if from_account_id is None or to_account_id is None:
            raise ValidationError("missing_account")
        if category_account_id is not None:
            raise ValidationError("wrong_account_type")
        if _account_type(conn, from_account_id) not in _CASH:
            raise ValidationError("wrong_account_type")
        if _account_type(conn, to_account_id) not in _CASH:
            raise ValidationError("wrong_account_type")
        if from_account_id == to_account_id:
            raise ValidationError("same_account")
        return (
            Line(to_account_id, debit_minor=amount_minor),
            Line(from_account_id, credit_minor=amount_minor),
        )

    if kind == "loan_payment":
        if from_account_id is None or to_account_id is None:
            raise ValidationError("missing_account")
        if not 0 <= interest_minor < amount_minor:
            raise ValidationError("bad_interest")
        category_id: int | None = category_account_id
        if interest_minor > 0 and category_id is None:
            raise ValidationError("missing_account")
        if _account_type(conn, to_account_id) != "liability":
            raise ValidationError("wrong_account_type")
        if category_id is not None and _account_type(conn, category_id) != "expense":
            raise ValidationError("wrong_account_type")
        if _account_type(conn, from_account_id) not in _CASH:
            raise ValidationError("wrong_account_type")
        principal = amount_minor - interest_minor
        lines = [Line(to_account_id, debit_minor=principal)]
        # No interest → no interest line. A zero line is rejected by the
        # ledger as 'bad_line', and a no-interest payment is a plain
        # two-line entry (Dr liability, Cr cash).
        if interest_minor > 0:
            assert category_id is not None  # validated above
            lines.append(Line(category_id, debit_minor=interest_minor))
        lines.append(Line(from_account_id, credit_minor=amount_minor))
        return tuple(lines)

    # kind == "opening"
    if to_account_id is None:
        raise ValidationError("missing_account")
    if category_account_id is not None:
        raise ValidationError("wrong_account_type")
    to_type = _account_type(conn, to_account_id)
    if to_type not in _CASH:
        raise ValidationError("wrong_account_type")
    opening_id = _resolve(conn, "opening")
    if to_type == "asset":
        return (
            Line(to_account_id, debit_minor=amount_minor),
            Line(opening_id, credit_minor=amount_minor),
        )
    # to is a liability
    return (
        Line(opening_id, debit_minor=amount_minor),
        Line(to_account_id, credit_minor=amount_minor),
    )


def _create_in_tx(
    conn,
    kind: str,
    entry_date: str,
    description: str,
    amount_minor: int,
    source_type: str,
    source_key: str,
    **same,
) -> int:
    """Build the lines and post one entry.  Called inside a single ``tx()``.

    ``**same`` carries the account references (``from_account_id``,
    ``to_account_id``, ``category_account_id``) and ``interest_minor`` straight
    through to :func:`build_lines`.  Returns the new entry id.
    """
    lines = build_lines(conn, kind, amount_minor, **same)
    entry = Entry(
        entry_date=entry_date,
        description=description,
        lines=lines,
        source_type=source_type,
        source_key=source_key,
    )
    return post(conn, entry).entry_id


def create_with_result(
    conn,
    kind: str,
    entry_date: str,
    description: str,
    amount_minor: int,
    source_type: str,
    source_key: str,
    **same,
) -> "PostResult":
    """Build the lines, post one entry, and return the full ``PostResult``.

    This is the only place in ``modules/`` that calls :func:`ledger.post`
    directly — ``create`` and ``replace`` wrap it in a ``tx()`` and only
    expose the entry id.  This helper is used by *recurring* so it can report
    ``already_posted`` from the ledger's idempotency check.
    """
    lines = build_lines(conn, kind, amount_minor, **same)
    entry = Entry(
        entry_date=entry_date,
        description=description,
        lines=lines,
        source_type=source_type,
        source_key=source_key,
    )
    return post(conn, entry)


def create(
    conn,
    kind: str,
    entry_date: str,
    description: str,
    amount_minor: int,
    **same,
) -> int:
    """Post a new entry in one ``tx()``.

    ``source_type`` is ``'manual'`` and ``source_key`` is
    ``'manual_' + uuid4().hex`` (a fresh value every call, so the same kind can
    be posted repeatedly).  Returns the new entry id.
    """
    with tx(conn):
        source_key = same.pop("source_key", None) or f"manual_{uuid.uuid4().hex}"
        return _create_in_tx(
            conn,
            kind,
            entry_date,
            description,
            amount_minor,
            source_type="manual",
            source_key=source_key,
            **same,
        )


def replace(
    conn,
    entry_id: int,
    kind: str,
    entry_date: str,
    description: str,
    amount_minor: int,
    reason: str = "replaced",
    **same,
) -> int:
    """Replace an entry: one ``tx()`` containing ``reverse`` then the repost.

    ``source_key`` is ``'replace_' + entry_id``.  The replacement key is
    checked **first**, so a retry of an already-completed replacement returns
    the existing replacement's id instead of raising — the operation is
    idempotent.  ``reason`` is recorded on the reversal (``reverse()`` stores
    it in each reversal line's memo).  Never nests a ``tx()``.  Returns the
    replacement entry id — the existing one on a retry.
    """
    with tx(conn):
        existing = q1(
            conn,
            "SELECT id FROM journal_entry WHERE source_key = :k",
            k=f"replace_{entry_id}",
        )
        if existing is not None:
            return int(existing["id"])  # already replaced — success
        reverse(conn, entry_id, reason)
        return _create_in_tx(
            conn,
            kind,
            entry_date,
            description,
            amount_minor,
            source_type="manual",
            source_key=f"replace_{entry_id}",
            **same,
        )


def list_entries(
    conn,
    date_from: str | None = None,
    date_to: str | None = None,
    account_id: int | None = None,
    query: str | None = None,
    hide_reversals: bool = False,
    limit: int = 100,
    offset: int = 0,
) -> list[dict]:
    """List journal entries, newest first.

    ``date_from`` / ``date_to`` are inclusive ``'YYYY-MM-DD'`` bounds on
    ``entry_date``.  ``account_id`` matches any entry that has a line on that
    account.  ``query`` filters descriptions by case-insensitive substring.
    ``hide_reversals`` excludes reversal entries (``reverses_entry_id IS NOT NULL``).
    Returns a list of dicts with keys ``id``, ``entry_date``,
    ``description``, ``source_type``, ``source_id``, ``source_key``,
    ``amount_minor``.
    """
    conditions: list[str] = []
    params: dict[str, object] = {}
    if date_from is not None:
        conditions.append("je.entry_date >= :date_from")
        params["date_from"] = date_from
    if date_to is not None:
        conditions.append("je.entry_date <= :date_to")
        params["date_to"] = date_to
    if account_id is not None:
        conditions.append(
            "EXISTS ("
            "SELECT 1 FROM journal_line jl "
            "WHERE jl.entry_id = je.id AND jl.account_id = :account_id)"
        )
        params["account_id"] = account_id
    if query:
        conditions.append("LOWER(je.description) LIKE :q")
        params["q"] = f"%{query.strip().lower()}%"
    if hide_reversals:
        conditions.append("je.reverses_entry_id IS NULL")
    where = ""
    if conditions:
        where = " WHERE " + " AND ".join(conditions)
    sql = (
        "SELECT je.id, je.entry_date, je.description, je.source_type,"
        " je.source_id, je.source_key,"
        " (SELECT COALESCE(SUM(jl.debit_minor), 0)"
        "  FROM journal_line jl WHERE jl.entry_id = je.id) AS amount_minor"
        f" FROM journal_entry je{where}"
        " ORDER BY je.entry_date DESC, je.id DESC"
        " LIMIT :limit OFFSET :offset"
    )
    params["limit"] = limit
    params["offset"] = offset
    rows = q(conn, sql, **params)
    return [
        {
            "id": int(r["id"]),
            "entry_date": r["entry_date"],
            "description": r["description"],
            "source_type": r["source_type"],
            "source_id": r["source_id"],
            "source_key": r["source_key"],
            "amount_minor": int(r["amount_minor"]),
        }
        for r in rows
    ]


def count_entries(
    conn,
    date_from: str | None = None,
    date_to: str | None = None,
    account_id: int | None = None,
    query: str | None = None,
    hide_reversals: bool = False,
) -> int:
    """Count journal entries matching the same filters as ``list_entries``.

    Returns the total count (no limit/offset).
    """
    conditions: list[str] = []
    params: dict[str, object] = {}
    if date_from is not None:
        conditions.append("je.entry_date >= :date_from")
        params["date_from"] = date_from
    if date_to is not None:
        conditions.append("je.entry_date <= :date_to")
        params["date_to"] = date_to
    if account_id is not None:
        conditions.append(
            "EXISTS ("
            "SELECT 1 FROM journal_line jl "
            "WHERE jl.entry_id = je.id AND jl.account_id = :account_id)"
        )
        params["account_id"] = account_id
    if query:
        conditions.append("LOWER(je.description) LIKE :q")
        params["q"] = f"%{query.strip().lower()}%"
    if hide_reversals:
        conditions.append("je.reverses_entry_id IS NULL")
    where = ""
    if conditions:
        where = " WHERE " + " AND ".join(conditions)
    sql = (
        "SELECT COUNT(*) FROM journal_entry je" f"{where}"
    )
    row = q1(conn, sql, **params)
    return int(row[0]) if row else 0


def get_entry(conn, entry_id: int) -> dict:
    """Return one entry with its lines, as ``{'entry': {...}, 'lines': [...]}``.

    The ``entry`` dict carries ``id``, ``entry_date``, ``description``,
    ``source_type``, ``source_id``, ``source_key``, ``reverses_entry_id`` and
    ``amount_minor`` (total debit). Each line carries ``account_id``, ``name``
    (joined from ``account``, so the UI never has to look it up), ``debit_minor``,
    ``credit_minor`` and ``memo``. Raises ``NotFoundError('entry_not_found')``.
    """
    row = q1(
        conn,
        "SELECT je.id, je.entry_date, je.description, je.source_type,"
        " je.source_id, je.source_key, je.reverses_entry_id,"
        " (SELECT COALESCE(SUM(jl.debit_minor), 0)"
        "  FROM journal_line jl WHERE jl.entry_id = je.id) AS amount_minor"
        " FROM journal_entry je WHERE je.id = :eid",
        eid=entry_id,
    )
    if row is None:
        raise NotFoundError("entry_not_found")
    lines = q(
        conn,
        "SELECT jl.account_id, a.name, jl.debit_minor, jl.credit_minor, jl.memo"
        " FROM journal_line jl JOIN account a ON a.id = jl.account_id"
        " WHERE jl.entry_id = :eid ORDER BY jl.id",
        eid=entry_id,
    )
    return {
        "entry": {
            "id": int(row["id"]),
            "entry_date": row["entry_date"],
            "description": row["description"],
            "source_type": row["source_type"],
            "source_id": row["source_id"],
            "source_key": row["source_key"],
            "reverses_entry_id": row["reverses_entry_id"],
            "amount_minor": int(row["amount_minor"]),
        },
        "lines": [
            {
                "account_id": int(l["account_id"]),
                "name": l["name"],
                "debit_minor": int(l["debit_minor"]),
                "credit_minor": int(l["credit_minor"]),
                "memo": l["memo"],
            }
            for l in lines
        ],
    }
