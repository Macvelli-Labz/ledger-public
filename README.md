# Ledger

A personal double-entry money app for one user. **You talk to your AI agent;
the agent keeps the books.** The journal is the source of truth and everything
you see is derived from it.

## How you operate it

You never type journal entries. You tell your agent what happened, in plain
language, and the agent books it:

> **You:** Spent RM45.30 at Village Grocer on Maybank. Also RM12 coffee at
> Starbucks.
>
> **Agent:**
> ```
> posted 12  2026-12-19  groceries — Village Grocer
>   Dr Groceries RM 45.30 / Cr Bank — Primary Current RM 45.30
> posted 13  2026-12-19  coffee — Starbucks
>   Dr Coffee & Snacks RM 12.00 / Cr Bank — Primary Current RM 12.00
> ```
> Both from 1000. Say the word if a category is wrong — I'll reverse and repost.

The agent posts through the CLI below (the same rules as the API), answers
questions with `pf.bat today` and the dashboard, and reconciles weekly. It
cannot drift from the journal: balances are computed, every entry balances
debits against credits, and corrections are reversing entries — never edits.

Division of labour:

| Who | Does |
|---|---|
| **You** | Say what happened: spending, income, transfers, loan payments, "the bank says…", "how am I doing?" |
| **Your agent** | Picks accounts and categories, creates new accounts when you get them, posts with an idempotency key, reverses mistakes, runs reports and reconciliation |
| **The app** | Enforces the rules: integer sen, balanced entries, append-only journal, derived balances |

Any agent with shell access works — Hermes, Claude, ChatGPT, Cursor, anything.
Point it at this repo; `OPERATING.md` is its operating manual.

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

1. **Opening balances — once, via your agent.** Tell it: *"I have RM12,480 in
   Maybank, RM3,200 owed on my credit card."* It posts one opening entry per
   account through the API (§Opening balances in `OPERATING.md`). For cards and
   loans enter what is **owed**, not what is available. (*New entry → Opening*
   in the web app does the same.)
2. **Daily entries.** Tell your agent what you spent; the other side books itself.
3. **Weekly reconcile.** *"Maybank says RM2,450."* The agent runs
   `pf.bat balance 1000 2450.00`, reports the gap, and books the difference only
   if you say so.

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

_The command surface is mirrored in `OPERATING.md` §2 (message → command) — add
or change a command and update both._

## Chart of accounts

The agent picks categories from the seeded chart (MYR). Full list:
`db/seed/coa_my.sql`, or `GET /api/accounts` while the server runs.

| Range | What | Examples |
|---|---|---|
| `1xxx` | Assets | 1000 Bank — Primary Current, 1010 Savings, 1040 E-Wallet, 1100 EPF |
| `2xxx` | Liabilities | 2000 Credit Card, 2100 Housing Loan, 2110 Car Loan |
| `3000`/`3010` | Equity | Opening Balances, Unreconciled Difference |
| `4xxx` | Income | 4000 Salary, 4010 Bonus, 4030 Dividends & Interest |
| `5xxx` | Expenses | 5100 Groceries, 5110 Dining Out, 5200 Petrol, 5300 School Fees |

## Adding accounts — just tell your agent

The seeded chart covers most things, but when a new card arrives or you open a
new account, you don't edit anything. You tell your agent:

> **You:** I got a new credit card from Maybank.
>
> **Agent:** Created `2030 Credit Card — Maybank` (liability / card). How much
> is owed on it now? I'll post the opening balance.

The agent creates it through the API (`POST /api/accounts`), picks the next
free code in the right range (`2xxx` for cards), and the account is usable for
postings and reports immediately — no restart. Codes must be unique: a taken
code comes back `duplicate_code` and the agent picks the next free one or asks
you. New accounts live in **your** database only — the seeded chart in
`db/seed/coa_my.sql` is the default for fresh installs and is never touched.

Same for anything else: a new savings account, an e-wallet, a loan, a category
you keep missing. The mechanics for the agent are in §3 of `OPERATING.md`.

## What the agent must never do

The full manual is `OPERATING.md`. In short:

- Never invent an amount, an account or a category — ask.
- Never edit or delete a posted entry — reverse it, then repost.
- Never book a reconcile adjustment (`--adjust`) without your explicit OK.
- Always pass `--ref`, so a repeated message posts nothing twice.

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
OPERATING.md  the operating manual for the AI agent that keeps your books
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