# billing-ledger

Internal v2 subscription invoicing, customer wallet, double-entry journal, and revenue reporting library.

## Layout
- `billing/`: v2 invoice lifecycle, discount/tax allocation, wallet balances, and refunds
- `ledger/`: double-entry journal posting and trial-balance helpers
- `reporting/`: recognized net revenue and MRR summaries
- `jobs/`: `reconcile.py` accounting integrity checks (`archive_v1.py` reads frozen `legacy/` records)
