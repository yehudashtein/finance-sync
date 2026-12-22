"""Load transactions from the finance database (read-only)."""

import json
import sqlite3
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .merchants import country_tail, merchant_key, parse_fx

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "finance.db"


@dataclass
class Tx:
    source: str
    account_id: str
    id: str
    date: date
    description: str
    memo: str
    amount: float
    currency: str
    original_amount: float | None
    original_currency: str | None
    category: str | None
    pending: bool
    kind: str
    merchant: str = ""
    is_fee: bool = False
    card: str | None = None          # card last-4 when the source reports it
    fx_currency: str | None = None   # foreign currency of the purchase, if any
    country: str | None = None
    bank_flag: str | None = None     # the bank itself marked this row
    raw: dict = field(default_factory=dict, repr=False)

    @property
    def account(self) -> str:
        return f"{self.source}:{self.account_id[-4:]}"

    @property
    def key(self) -> tuple:
        return (self.source, self.account_id, self.id)

    @property
    def is_spend(self) -> bool:
        """A real outgoing payment: not a card payoff, not a bank fee line."""
        return self.amount < 0 and self.kind == "normal" and not self.is_fee


def connect_readonly(db_path: Path = DB_PATH) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{Path(db_path).as_posix()}?mode=ro", uri=True)


def _enrich(tx: Tx) -> Tx:
    raw = tx.raw
    tx.merchant = merchant_key(tx.description)
    memo = (tx.memo or "").upper()
    # Bank-generated lines (fees, interest, tax withheld) are not purchases.
    tx.is_fee = (memo == "FEE" or (tx.category or "") == "Fees & Adjustment"
                 or "INTEREST WITHHELD" in tx.description.upper())
    if tx.source == "chase":
        tx.card = raw.get("last4CardNumber") or None
        fx = parse_fx(tx.description)
        if fx:
            tx.fx_currency = fx[0]
        # Only the prevented-fraud marker is used. Chase's "dispute" indicator is
        # set on ordinary recurring charges (every monthly subscription), so it
        # does not mean the charge was disputed.
        if raw.get("transactionPreventedFraudIndicator"):
            tx.bank_flag = "bank marked: prevented fraud"
    else:
        if tx.original_currency and tx.original_currency != tx.currency:
            tx.fx_currency = tx.original_currency
        inner = raw.get("rawTransaction") or {}
        card = inner.get("shortCardNumber") or None
        # A card that IS the account adds nothing as a separate unit.
        tx.card = card if card and card != tx.account_id[-4:] else None
        if tx.source == "max" and (tx.fx_currency or 'חו"ל' in (tx.memo or "")):
            tx.country = country_tail(tx.description)
    return tx


def load(db_path: Path = DB_PATH) -> list[Tx]:
    conn = connect_readonly(db_path)
    rows = conn.execute(
        "SELECT source, account_id, id, date, description, memo, amount, currency,"
        " original_amount, original_currency, category, pending, kind, raw"
        " FROM transactions WHERE date IS NOT NULL AND amount IS NOT NULL ORDER BY date, id"
    ).fetchall()
    conn.close()
    out = []
    for r in rows:
        try:
            raw = json.loads(r[13]) if r[13] else {}
        except ValueError:
            raw = {}
        out.append(_enrich(Tx(
            source=r[0], account_id=r[1], id=r[2], date=date.fromisoformat(r[3][:10]),
            description=r[4] or "", memo=r[5] or "", amount=r[6], currency=r[7] or "",
            original_amount=r[8], original_currency=r[9], category=r[10],
            pending=bool(r[11]), kind=r[12], raw=raw if isinstance(raw, dict) else {},
        )))
    return out
