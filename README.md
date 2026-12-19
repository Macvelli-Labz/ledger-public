# Ledger

A personal double-entry money app for one user. Correctness is the product:
the journal is the source of truth and everything you see is derived from it.

## The four rules

1. **Money is an integer.** Minor units (sen for MYR). No floats anywhere.
2. **The journal is append-only.** Corrections are reversing entries, never edits.
3. **Balances are never stored.** They are computed from the journal, so they cannot drift.
4. **You never type both sides.** You describe what happened (an expense, a transfer,
   a loan payment); the app books the other side for you.

## Quick start

```bat
:: Windows
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
run.bat
```

```bash
# POSIX
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
./run.sh
```

Then open http://127.0.0.1:8002. On first start the app creates
`data/personal.db` and seeds it with the default chart of accounts.

## Your first five minutes

A fresh database has every account at zero, so an expense entered first drives the
bank negative. Put the money in first.

1. **Opening balances — in the web app.** *New entry → Opening*, once per account
   that actually holds money. For cards and loans enter what is **owed**, not what
   is available.
2. **Daily entries.** Post the day's spending as expenses; the other side books itself.
3. **Weekly reconcile.** `pf.bat balance 1000 2450.00` records what the bank says and
   stores the gap. Add `--adjust` to book the difference, or post the missing entry.

## CLI

`pf.bat` (Windows) wraps `tools/entry.py`; on any platform run
`python tools/entry.py ...` directly. Nine commands, same rules as the API:

```bat
pf.bat expense 45.00 --from 1000 --cat 5100 -d "groceries" --ref 2026-11-09-groceries
pf.bat income 8000.00 --to 1000 --cat 4000 -d "salary"
pf.bat transfer 200.00 --from 1000 --to 1010
pf.bat loan 850.00 --interest 42.00 --from 1000 --loan 2110 --cat 5700
pf.bat balance 1000 2450.00 --adjust
pf.bat list --limit 20
pf.bat show 42
pf.bat reverse 42 -r "posted twice"
pf.bat today
```

Accounts are codes (`1000`) or resolve keys (`unreconciled`) — a typo fails loudly
instead of inventing an account. Code ranges: `1xxx` assets, `2xxx` liabilities,
`4xxx` income, `5xxx` expense. `--ref` makes a command idempotent: pasting the same
line twice prints `already_posted` and posts nothing.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `PF_DB` | `data/personal.db` | Path to the SQLite database. |
| `PF_OWNER` | *(empty)* | Name shown in the masthead. Empty shows just `Ledger.`. |

## Layout

```
core/     mechanics: db, money, periods, errors, ledger
modules/  rules: accounts, transactions, snapshots, reports, budget, recurring, planner, goals, exports
api/      thin routers + pydantic schemas + deps
app/      create_app() + app/static SPA (vanilla JS, no build step)
db/       migrations/ (forward-only SQL) + seed/
tests/    unittest modules, one per source module
tools/    entry.py (CLI), run_tests.py, migrate.py, integrity.py, backup.py
```

## Tests and integrity

```bash
python tools/run_tests.py   # full suite; must end with 0 failed
python tools/integrity.py   # journal checks: every entry debits == credits, no orphans
```

## Security

There is no authentication and no TLS: the server binds to `127.0.0.1` only and is
meant for one person on one machine. Do not expose it to a network. Backing up
`data/` is your responsibility (`tools/backup.py`); the database is a plain file.

## Licence

MIT — see `LICENSE`.
