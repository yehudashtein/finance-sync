# Analysis

A read-only layer over `data/finance.db` for spotting charges that deserve a
second look. It is independent of the fetching code: nothing in `analysis/`
imports from `core/` or `sources/`, and the transactions database is opened
read-only. It works on whatever is in the database, however it got there.

## Scan

```
python -m analysis.scan                      # the last 35 days
python -m analysis.scan --since 2026-06-01   # a custom window
python -m analysis.scan --all                # include flags already marked ok
```

Every transaction in the window is compared with the history before it. The
report is printed and saved under `data/reports/` (Markdown and JSON, both
git-ignored).

| Check | What it catches |
|---|---|
| `bank_flagged` | The bank itself marked the charge as prevented fraud |
| `new_card` | A card number never used on the account before |
| `dormant` | A charge on an account or card unused for 60+ days |
| `card_test` | A tiny charge at a never-seen merchant (high when a large charge at another new merchant follows within 3 days) |
| `new_merchant` | First charge ever at a merchant, graded by size against the account's history |
| `duplicate` | Same merchant and amount within 2 days |
| `merchant_outlier` | Far above what that merchant normally charges |
| `account_outlier` | Among the largest 1% of payments on the account |
| `subscription_change` | A steady monthly charge whose price moved by more than 15% |
| `new_currency` | First spending in a currency or country |
| `fee` | Bank fees other than routine foreign-exchange adjustments |

A flag means "look at this", never "this is fraud". Card payoffs and bank fee
lines are excluded from the merchant checks.

## Reviewing

Each flag has a short id. Once you have looked at one:

```
python -m analysis.scan mark ok 4ed29f0d 8fd4a6c3 --note "lunch"
python -m analysis.scan mark fraud a1b2c3d4
python -m analysis.scan mark watch 10830ec6
```

Flags marked `ok` are hidden from later scans. Review state is stored in
`data/analysis.db`, separate from the transactions.

## Questions

```
python -m analysis.q "SELECT substr(date,1,7) m, ROUND(SUM(amount)) FROM v_spending WHERE source='chase' GROUP BY 1"
```

Runs any SQL read-only, so a query cannot change the data.

## Tests

`python tests/test_analysis.py` runs the checks against synthetic transactions.

## Known limits

- Merchant names are normalised by rules (`analysis/merchants.py`). A merchant
  the rules split in two shows up as "new" once more than it should.
- Thresholds are per currency (USD, ILS); amounts are not converted between
  currencies, so each account is judged against its own history.
- An account needs about 20 past charges before size-based grading applies.
