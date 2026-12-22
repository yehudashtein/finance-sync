"""Scan recent transactions for charges worth a second look.

    python -m analysis.scan                     # last 35 days
    python -m analysis.scan --since 2026-06-01  # custom window
    python -m analysis.scan --all               # include flags already marked ok
    python -m analysis.scan mark ok a1b2c3d4 [more ids] [--note "..."]
    python -m analysis.scan mark fraud a1b2c3d4

Writes a Markdown report and a JSON file under data/reports/ (git-ignored).
"""

import argparse
import json
import sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from . import checks, reviews
from .data import DB_PATH, ROOT, load

REPORT_DIR = ROOT / "data" / "reports"
TITLES = {
    "bank_flagged": "Marked by the bank itself",
    "new_card": "Card number never seen before",
    "dormant": "Activity after a long silence",
    "card_test": "Tiny charge at a new merchant",
    "new_merchant": "First charge at a merchant",
    "duplicate": "Possible duplicate charges",
    "merchant_outlier": "Unusually large for that merchant",
    "account_outlier": "Among the largest payments on the account",
    "subscription_change": "Recurring charge changed price",
    "new_currency": "New currency or country",
    "fee": "Bank fees",
}


def tx_line(t) -> str:
    extra = " (pending)" if t.pending else ""
    card = f" card {t.card}" if t.card else ""
    return f"{t.date}  {t.amount:>10,.2f} {t.currency}  {t.account}{card}  {t.description.strip()[:90]}{extra}"


def to_json(flag, verdict) -> dict:
    return {
        "id": flag.id, "check": flag.check, "severity": flag.severity, "reason": flag.reason,
        "review": verdict,
        "transactions": [{
            "source": t.source, "account": t.account, "tx_id": t.id, "date": t.date.isoformat(),
            "amount": t.amount, "currency": t.currency, "merchant": t.merchant,
            "description": t.description, "memo": t.memo, "category": t.category,
            "card": t.card, "pending": t.pending,
        } for t in flag.txs],
    }


def render(flags, reviewed, since, until, counts) -> str:
    out = [f"# Transaction scan: {since} to {until}", ""]
    out.append(f"{counts['window']} transactions in the window, compared against {counts['history']} earlier ones.")
    by_sev = Counter(f.severity for f in flags)
    out.append(f"Flags: {by_sev['high']} high, {by_sev['medium']} medium, {by_sev['low']} low."
               + (f" {counts['hidden']} already reviewed as ok are hidden (use --all)." if counts["hidden"] else ""))
    out.append("")
    for severity in ("high", "medium", "low"):
        chosen = [f for f in flags if f.severity == severity]
        if not chosen:
            continue
        out += [f"## {severity.capitalize()}", ""]
        for check in dict.fromkeys(f.check for f in chosen):
            group = [f for f in chosen if f.check == check]
            out += [f"### {TITLES.get(check, check)} ({len(group)})", ""]
            for f in group:
                verdict = reviewed.get(f.id)
                tag = f" [reviewed: {verdict[0]}]" if verdict else ""
                out.append(f"- `{f.id}` {f.reason}{tag}")
                out += [f"    - {tx_line(t)}" for t in f.txs]
            out.append("")
    return "\n".join(out)


def cmd_scan(args) -> int:
    txs = load(Path(args.db))
    if not txs:
        print("no transactions found", file=sys.stderr)
        return 1
    until = date.fromisoformat(args.until) if args.until else max(t.date for t in txs)
    since = date.fromisoformat(args.since) if args.since else until - timedelta(days=args.days)
    flags = checks.run(txs, since, until)
    reviewed = reviews.load()
    hidden = [f for f in flags if reviewed.get(f.id, ("",))[0] == "ok"]
    shown = flags if args.all else [f for f in flags if f not in hidden]
    counts = {"window": sum(since <= t.date <= until for t in txs),
              "history": sum(t.date < since for t in txs), "hidden": 0 if args.all else len(hidden)}
    report = render(shown, reviewed, since, until, counts)
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    stem = REPORT_DIR / f"scan-{since}_{until}"
    stem.with_suffix(".md").write_text(report, encoding="utf-8")
    stem.with_suffix(".json").write_text(json.dumps(
        {"since": str(since), "until": str(until), **counts,
         "flags": [to_json(f, reviewed.get(f.id, (None,))[0]) for f in shown]},
        ensure_ascii=False, indent=1), encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(report if not args.quiet else report.split("\n## ")[0])
    print(f"\nreport: {stem.with_suffix('.md')}")
    return 0


def cmd_mark(args) -> int:
    reviews.mark(args.ids, args.verdict, args.note or "")
    print(f"marked {len(args.ids)} flag(s) as {args.verdict}")
    return 0


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["mark"]:
        p = argparse.ArgumentParser(prog="analysis.scan mark")
        p.add_argument("verdict", choices=reviews.VERDICTS)
        p.add_argument("ids", nargs="+")
        p.add_argument("--note")
        return cmd_mark(p.parse_args(argv[1:]))
    p = argparse.ArgumentParser(prog="analysis.scan", description=__doc__.split("\n")[0])
    p.add_argument("--since", help="start of the review window (YYYY-MM-DD)")
    p.add_argument("--until", help="end of the review window (default: latest transaction)")
    p.add_argument("--days", type=int, default=35, help="window length when --since is not given")
    p.add_argument("--all", action="store_true", help="also show flags already marked ok")
    p.add_argument("--quiet", action="store_true", help="print only the summary")
    p.add_argument("--db", default=str(DB_PATH))
    return cmd_scan(p.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
