CREATE TABLE IF NOT EXISTS account (
  id          INTEGER PRIMARY KEY,
  code        TEXT    NOT NULL UNIQUE,
  name        TEXT    NOT NULL,
  type        TEXT    NOT NULL
              CHECK (type IN ('asset','liability','equity','income','expense')),
  subtype     TEXT    NOT NULL DEFAULT 'general'
              CHECK (subtype IN ('bank','cash','ewallet','investment','property',
                                 'vehicle','card','loan','general')),
  resolve_key TEXT    UNIQUE,
  is_liquid   INTEGER NOT NULL DEFAULT 0 CHECK (is_liquid IN (0,1)),
  essential   INTEGER NOT NULL DEFAULT 1 CHECK (essential IN (0,1)),
  archived    INTEGER NOT NULL DEFAULT 0 CHECK (archived  IN (0,1)),
  sort_order  INTEGER NOT NULL DEFAULT 100
);

CREATE TABLE IF NOT EXISTS journal_entry (
  id                INTEGER PRIMARY KEY,
  entry_date        TEXT    NOT NULL,
  description       TEXT    NOT NULL,
  source_type       TEXT    NOT NULL DEFAULT 'manual',
  source_id         INTEGER,
  source_key        TEXT    NOT NULL UNIQUE,
  reverses_entry_id INTEGER REFERENCES journal_entry(id),
  created_at        TEXT    NOT NULL,
  created_by        TEXT    NOT NULL DEFAULT 'owner'
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_reversal
  ON journal_entry(reverses_entry_id)
  WHERE reverses_entry_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS ix_entry_date ON journal_entry(entry_date);

CREATE TABLE IF NOT EXISTS journal_line (
  id           INTEGER PRIMARY KEY,
  entry_id     INTEGER NOT NULL REFERENCES journal_entry(id),
  account_id   INTEGER NOT NULL REFERENCES account(id),
  debit_minor  INTEGER NOT NULL DEFAULT 0 CHECK (debit_minor  >= 0),
  credit_minor INTEGER NOT NULL DEFAULT 0 CHECK (credit_minor >= 0),
  memo         TEXT,
  CHECK ((debit_minor > 0) <> (credit_minor > 0))
);

CREATE INDEX IF NOT EXISTS ix_line_entry   ON journal_line(entry_id);
CREATE INDEX IF NOT EXISTS ix_line_account ON journal_line(account_id);

CREATE TRIGGER IF NOT EXISTS trg_entry_no_update
BEFORE UPDATE ON journal_entry
BEGIN SELECT RAISE(ABORT, 'journal_entry is append-only'); END;

CREATE TRIGGER IF NOT EXISTS trg_entry_no_delete
BEFORE DELETE ON journal_entry
BEGIN SELECT RAISE(ABORT, 'journal_entry is append-only'); END;

CREATE TRIGGER IF NOT EXISTS trg_line_no_update
BEFORE UPDATE ON journal_line
BEGIN SELECT RAISE(ABORT, 'journal_line is append-only'); END;

CREATE TRIGGER IF NOT EXISTS trg_line_no_delete
BEFORE DELETE ON journal_line
BEGIN SELECT RAISE(ABORT, 'journal_line is append-only'); END;

CREATE TABLE IF NOT EXISTS balance_snapshot (
  id                   INTEGER PRIMARY KEY,
  account_id           INTEGER NOT NULL REFERENCES account(id),
  as_of_date           TEXT    NOT NULL,
  actual_balance_minor INTEGER NOT NULL,
  ledger_balance_minor INTEGER NOT NULL,
  difference_minor     INTEGER NOT NULL,
  adjustment_entry_id  INTEGER REFERENCES journal_entry(id),
  note                 TEXT,
  created_at           TEXT    NOT NULL,
  UNIQUE (account_id, as_of_date)
);

CREATE INDEX IF NOT EXISTS ix_snapshot_account
  ON balance_snapshot(account_id, as_of_date DESC);

CREATE TABLE IF NOT EXISTS budget (
  id            INTEGER PRIMARY KEY,
  period        TEXT    NOT NULL,
  account_id    INTEGER NOT NULL REFERENCES account(id),
  planned_minor INTEGER NOT NULL DEFAULT 0 CHECK (planned_minor >= 0),
  UNIQUE (period, account_id)
);

CREATE TABLE IF NOT EXISTS goal (
  id                    INTEGER PRIMARY KEY,
  name                  TEXT    NOT NULL,
  account_id            INTEGER NOT NULL REFERENCES account(id),
  target_minor          INTEGER NOT NULL CHECK (target_minor > 0),
  target_date           TEXT,
  monthly_planned_minor INTEGER NOT NULL DEFAULT 0 CHECK (monthly_planned_minor >= 0),
  status                TEXT    NOT NULL DEFAULT 'active'
                        CHECK (status IN ('active','done','paused')),
  created_at            TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS recurring (
  id                  INTEGER PRIMARY KEY,
  description         TEXT    NOT NULL,
  kind                TEXT    NOT NULL
                      CHECK (kind IN ('expense','income','transfer','loan_payment')),
  amount_minor        INTEGER NOT NULL CHECK (amount_minor > 0),
  interest_minor      INTEGER NOT NULL DEFAULT 0 CHECK (interest_minor >= 0),
  day_of_month        INTEGER NOT NULL CHECK (day_of_month BETWEEN 1 AND 31),
  from_account_id     INTEGER REFERENCES account(id),
  to_account_id       INTEGER REFERENCES account(id),
  category_account_id INTEGER REFERENCES account(id),
  active              INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
  start_period        TEXT,
  end_period          TEXT
);

CREATE TABLE IF NOT EXISTS setting (
  key   TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS schema_migration (
  version    INTEGER PRIMARY KEY,
  applied_at TEXT NOT NULL
);
