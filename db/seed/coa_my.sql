INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('1000', 'Bank — Primary Current', 'asset', 'bank', NULL, 1, 1, 10);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('1010', 'Bank — Savings', 'asset', 'bank', NULL, 1, 1, 20);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('1020', 'Bank — Joint', 'asset', 'bank', NULL, 1, 1, 30);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('1030', 'Cash Wallet', 'asset', 'cash', NULL, 1, 1, 40);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('1040', 'E-Wallet', 'asset', 'ewallet', NULL, 1, 1, 50);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('1100', 'EPF / KWSP', 'asset', 'investment', NULL, 0, 1, 60);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('1110', 'ASB / Unit Trust', 'asset', 'investment', NULL, 0, 1, 70);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('1120', 'Stocks — Brokerage', 'asset', 'investment', NULL, 0, 1, 80);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('1200', 'Property — Residence', 'asset', 'property', NULL, 0, 1, 90);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('1210', 'Property — Investment', 'asset', 'property', NULL, 0, 1, 100);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('1300', 'Vehicle', 'asset', 'vehicle', NULL, 0, 1, 110);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('2000', 'Credit Card — Primary', 'liability', 'card', NULL, 0, 1, 10);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('2010', 'Credit Card — Secondary', 'liability', 'card', NULL, 0, 1, 20);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('2100', 'Housing Loan', 'liability', 'loan', NULL, 0, 1, 30);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('2110', 'Car Loan', 'liability', 'loan', NULL, 0, 1, 40);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('2120', 'Personal Loan', 'liability', 'loan', NULL, 0, 1, 50);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('3000', 'Opening Balances', 'equity', 'general', 'opening', 0, 1, 10);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('3010', 'Unreconciled Difference', 'equity', 'general', 'unreconciled', 0, 1, 20);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('3020', 'Prior Year Net Worth', 'equity', 'general', NULL, 0, 1, 30);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('4000', 'Salary', 'income', 'general', NULL, 0, 1, 10);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('4010', 'Bonus & Commission', 'income', 'general', NULL, 0, 1, 20);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('4020', 'Rental Income', 'income', 'general', NULL, 0, 1, 30);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('4030', 'Dividends & Interest', 'income', 'general', NULL, 0, 1, 40);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('4040', 'Business Distribution', 'income', 'general', NULL, 0, 1, 50);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('4050', 'Refunds & Other Income', 'income', 'general', NULL, 0, 1, 60);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('5010', 'Rent', 'expense', 'general', NULL, 0, 1, 10);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('5020', 'Housing Loan Interest', 'expense', 'general', NULL, 0, 1, 20);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('5030', 'Utilities — Electricity & Water', 'expense', 'general', NULL, 0, 1, 30);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('5040', 'Internet & Broadband', 'expense', 'general', NULL, 0, 1, 40);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('5050', 'Mobile Phone', 'expense', 'general', NULL, 0, 1, 50);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('5100', 'Groceries', 'expense', 'general', NULL, 0, 1, 60);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('5110', 'Dining Out', 'expense', 'general', NULL, 0, 0, 70);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('5120', 'Coffee & Snacks', 'expense', 'general', NULL, 0, 0, 80);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('5200', 'Petrol & Fuel', 'expense', 'general', NULL, 0, 1, 90);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('5210', 'Tolls & Parking', 'expense', 'general', NULL, 0, 1, 100);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('5220', 'Ride-hailing & Public Transport', 'expense', 'general', NULL, 0, 0, 110);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('5230', 'Car Service, Road Tax & Insurance', 'expense', 'general', NULL, 0, 1, 120);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('5300', 'School Fees', 'expense', 'general', NULL, 0, 1, 130);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('5310', 'Childcare & Tuition', 'expense', 'general', NULL, 0, 1, 140);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('5320', 'Family Support', 'expense', 'general', NULL, 0, 1, 150);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('5400', 'Medical & Clinic', 'expense', 'general', NULL, 0, 1, 160);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('5410', 'Takaful & Insurance', 'expense', 'general', NULL, 0, 1, 170);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('5500', 'Clothing', 'expense', 'general', NULL, 0, 0, 180);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('5510', 'Grooming & Personal Care', 'expense', 'general', NULL, 0, 0, 190);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('5520', 'Subscriptions & Streaming', 'expense', 'general', NULL, 0, 0, 200);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('5530', 'Hobbies & Leisure', 'expense', 'general', NULL, 0, 0, 210);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('5540', 'Gifts & Celebrations', 'expense', 'general', NULL, 0, 0, 220);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('5600', 'Zakat', 'expense', 'general', NULL, 0, 1, 230);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('5610', 'Donations & Sadaqah', 'expense', 'general', NULL, 0, 0, 240);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('5700', 'Loan Interest', 'expense', 'general', NULL, 0, 1, 250);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('5710', 'Bank Charges & Fees', 'expense', 'general', NULL, 0, 1, 260);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('5720', 'Income Tax', 'expense', 'general', NULL, 0, 1, 270);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('5800', 'Travel', 'expense', 'general', NULL, 0, 0, 280);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('5900', 'Business & Work Expenses', 'expense', 'general', NULL, 0, 0, 290);
INSERT INTO account (code, name, type, subtype, resolve_key, is_liquid, essential, sort_order)
VALUES ('5990', 'Uncategorised', 'expense', 'general', 'uncategorised', 0, 0, 999);
