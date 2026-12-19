-- Drop the derived columns. They drift the moment any entry is posted with an
-- entry_date on or before as_of_date, so they can never be a source of truth.
ALTER TABLE balance_snapshot DROP COLUMN ledger_balance_minor;
ALTER TABLE balance_snapshot DROP COLUMN difference_minor;