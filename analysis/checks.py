"""Deterministic checks. Each one looks at every transaction in the review
window and compares it with the history before the window.

A check returns Flag objects; it never decides that something IS fraud, only
that a human (or a model) should look at it.
"""

import hashlib
import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

from .data import Tx

HIGH, MEDIUM, LOW = "high", "medium", "low"
# "Tiny" charge per currency: the size fraudsters use to test a stolen card.
TINY = {"USD": 2.0, "ILS": 7.0}
DORMANT_DAYS = 60
DUPLICATE_DAYS = 2


@dataclass
class Flag:
    check: str
    severity: str
    reason: str
    txs: list[Tx] = field(default_factory=list)

    @property
    def id(self) -> str:
        basis = self.check + "|" + "|".join(sorted("/".join(t.key) for t in self.txs))
        return hashlib.sha1(basis.encode("utf-8")).hexdigest()[:8]


@dataclass
class Context:
    since: date
    window: list[Tx]
    history: list[Tx]

    def __post_init__(self):
        self.hist_by_account = defaultdict(list)
        self.hist_by_merchant = defaultdict(list)
        self.first_seen: dict[tuple, date] = {}
        for t in self.history:
            self.hist_by_account[t.account].append(t)
            if t.is_spend:
                self.hist_by_merchant[(t.account, t.merchant)].append(t)
        for t in self.history + self.window:
            k = (t.account, t.merchant)
            if k not in self.first_seen or t.date < self.first_seen[k]:
                self.first_seen[k] = t.date

    def spend_quantile(self, account: str, q: float, minimum: int = 20):
        amounts = sorted(abs(t.amount) for t in self.hist_by_account[account] if t.is_spend)
        if len(amounts) < minimum:
            return None
        return amounts[min(len(amounts) - 1, int(q * len(amounts)))]

    def is_new_merchant(self, t: Tx) -> bool:
        return not self.hist_by_merchant.get((t.account, t.merchant))


def money(t: Tx) -> str:
    return f"{abs(t.amount):,.2f} {t.currency}"


def check_bank_flagged(ctx: Context):
    for t in ctx.window:
        if t.bank_flag:
            yield Flag("bank_flagged", HIGH, t.bank_flag, [t])


def check_new_card(ctx: Context):
    known = defaultdict(set)
    for t in ctx.history:
        if t.card:
            known[t.account].add(t.card)
    reported = set()
    for t in ctx.window:
        if t.card and known[t.account] and t.card not in known[t.account] and (t.account, t.card) not in reported:
            reported.add((t.account, t.card))
            txs = [x for x in ctx.window if x.account == t.account and x.card == t.card]
            yield Flag("new_card", HIGH, f"card ending {t.card} was never used on {t.account} before", txs)


def check_dormant(ctx: Context):
    """Activity on an account or card that had been silent for a long time."""
    last = {}
    for t in ctx.history:
        for unit in filter(None, [("account", t.account), ("card", t.account, t.card) if t.card else None]):
            last[unit] = max(last.get(unit, t.date), t.date)
    seen = set()
    for t in ctx.window:
        if not t.is_spend:
            continue
        for unit in filter(None, [("card", t.account, t.card) if t.card else None, ("account", t.account)]):
            if unit in seen or unit not in last:
                continue
            gap = (t.date - last[unit]).days
            if gap >= DORMANT_DAYS:
                seen.add(unit)
                what = f"card ending {unit[2]}" if unit[0] == "card" else f"account {unit[1]}"
                yield Flag("dormant", HIGH, f"{what} was unused for {gap} days before this charge", [t])
                break


def check_new_merchant(ctx: Context):
    for t in ctx.window:
        if not t.is_spend or not ctx.is_new_merchant(t) or ctx.first_seen[(t.account, t.merchant)] != t.date:
            continue
        if abs(t.amount) <= TINY.get(t.currency, 0):
            continue  # reported by check_card_test instead
        p90, p50 = ctx.spend_quantile(t.account, 0.9), ctx.spend_quantile(t.account, 0.5)
        size = abs(t.amount)
        if p90 is not None and size >= p90:
            yield Flag("new_merchant", HIGH, f"first charge ever at this merchant, and large for this account ({money(t)}; 90% of past charges are below {p90:,.2f})", [t])
        elif p50 is not None and size >= p50:
            yield Flag("new_merchant", MEDIUM, f"first charge ever at this merchant ({money(t)})", [t])
        else:
            yield Flag("new_merchant", LOW, f"first charge ever at this merchant, small ({money(t)})", [t])


def check_card_test(ctx: Context):
    """A tiny charge at a never-seen merchant, the classic stolen-card probe."""
    for t in ctx.window:
        tiny = TINY.get(t.currency)
        if not (t.is_spend and tiny and abs(t.amount) <= tiny and ctx.is_new_merchant(t)):
            continue
        if ctx.first_seen[(t.account, t.merchant)] != t.date:
            continue
        p90 = ctx.spend_quantile(t.account, 0.9)
        follow = [x for x in ctx.window if x.account == t.account and x.is_spend and x is not t
                  and 0 <= (x.date - t.date).days <= 3 and ctx.is_new_merchant(x)
                  and p90 is not None and abs(x.amount) >= p90]
        if follow:
            yield Flag("card_test", HIGH, f"tiny charge ({money(t)}) at a new merchant, followed within 3 days by a large charge at another new merchant", [t] + follow)
        else:
            yield Flag("card_test", LOW, f"tiny charge ({money(t)}) at a merchant never seen before", [t])


def check_duplicate(ctx: Context):
    groups = defaultdict(list)
    for t in ctx.window + [h for h in ctx.history if (ctx.since - h.date).days <= DUPLICATE_DAYS]:
        if t.is_spend:
            groups[(t.account, t.merchant, round(t.amount, 2))].append(t)
    for (_, merchant, _), txs in groups.items():
        txs.sort(key=lambda x: x.date)
        cluster = [txs[0]]
        for t in txs[1:] + [None]:
            if t is not None and (t.date - cluster[-1].date).days <= DUPLICATE_DAYS:
                cluster.append(t)
                continue
            if len(cluster) > 1 and any(x.date >= ctx.since for x in cluster):
                tiny = TINY.get(cluster[0].currency, 0) * 3
                sev = LOW if abs(cluster[0].amount) <= tiny else MEDIUM
                yield Flag("duplicate", sev, f"{len(cluster)} charges of the same amount ({money(cluster[0])}) at {merchant} within {DUPLICATE_DAYS} days of each other", list(cluster))
            cluster = [t] if t is not None else []


def check_merchant_outlier(ctx: Context):
    for t in ctx.window:
        hist = ctx.hist_by_merchant.get((t.account, t.merchant), []) if t.is_spend else []
        if len(hist) < 5:
            continue
        sizes = [abs(h.amount) for h in hist]
        median, biggest = statistics.median(sizes), max(sizes)
        size = abs(t.amount)
        if size > biggest * 1.5 and size > median * 3:
            sev = HIGH if size > biggest * 3 else MEDIUM
            yield Flag("merchant_outlier", sev, f"{money(t)} at {t.merchant}: usual charge there is about {median:,.2f}, largest before was {biggest:,.2f} ({len(hist)} earlier charges)", [t])


def check_account_outlier(ctx: Context):
    for t in ctx.window:
        if not t.is_spend:
            continue
        p99 = ctx.spend_quantile(t.account, 0.99, minimum=50)
        if p99 is not None and abs(t.amount) >= p99:
            yield Flag("account_outlier", MEDIUM, f"{money(t)} is among the largest 1% of payments ever made from {t.account} (threshold {p99:,.2f})", [t])


def check_subscription_change(ctx: Context):
    """A merchant charged about monthly at a steady price, and the price moved."""
    for (account, merchant), hist in ctx.hist_by_merchant.items():
        if len(hist) < 3:
            continue
        hist = sorted(hist, key=lambda x: x.date)
        gaps = [(b.date - a.date).days for a, b in zip(hist, hist[1:])]
        sizes = [abs(h.amount) for h in hist[-4:]]
        if not (25 <= statistics.median(gaps) <= 35) or statistics.pstdev(sizes) > 0.1 * statistics.mean(sizes):
            continue
        usual = statistics.median(sizes)
        for t in ctx.window:
            if t.account == account and t.merchant == merchant and t.is_spend and abs(abs(t.amount) - usual) > 0.15 * usual:
                yield Flag("subscription_change", MEDIUM, f"{merchant} usually charges about {usual:,.2f} {t.currency} a month; this charge is {money(t)}", [t])


def check_new_currency(ctx: Context):
    known_fx, known_country = defaultdict(set), defaultdict(set)
    for t in ctx.history:
        if t.fx_currency:
            known_fx[t.account].add(t.fx_currency)
        if t.country:
            known_country[t.account].add(t.country)
    done = set()
    for t in ctx.window:
        if not t.is_spend:
            continue
        for label, value, known in (("currency", t.fx_currency, known_fx), ("country", t.country, known_country)):
            if value and value not in known[t.account] and (t.account, label, value) not in done:
                done.add((t.account, label, value))
                txs = [x for x in ctx.window if x.account == t.account and (x.fx_currency if label == "currency" else x.country) == value and x.is_spend]
                yield Flag("new_currency", MEDIUM, f"first spending in {label} '{value}' on {t.account} ({len(txs)} charge(s))", txs)


def check_fees(ctx: Context):
    for t in ctx.window:
        if t.is_fee and t.amount < 0 and "FOREIGN EXCHANGE RATE ADJUSTMENT" not in t.description.upper():
            yield Flag("fee", LOW, f"bank fee of {money(t)}", [t])


CHECKS = [
    check_bank_flagged, check_new_card, check_dormant, check_card_test, check_new_merchant,
    check_duplicate, check_merchant_outlier, check_account_outlier, check_subscription_change,
    check_new_currency, check_fees,
]


def run(txs: list[Tx], since: date, until: date | None = None) -> list[Flag]:
    until = until or date.max
    ctx = Context(since=since,
                  window=[t for t in txs if since <= t.date <= until],
                  history=[t for t in txs if t.date < since])
    flags = [f for check in CHECKS for f in check(ctx)]
    order = {HIGH: 0, MEDIUM: 1, LOW: 2}
    flags.sort(key=lambda f: (order[f.severity], f.check, min(t.date for t in f.txs)))
    return flags
