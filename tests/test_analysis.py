"""Checks for the analysis layer, on synthetic transactions (no real data).

    python -m pytest tests/test_analysis.py     (or)     python tests/test_analysis.py
"""

import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from analysis import checks
from analysis.data import Tx, _enrich
from analysis.merchants import merchant_key, parse_fx

SINCE = date(2026, 6, 1)
_n = 0


def tx(day_offset, amount, description, source="chase", account="1111", currency="USD", **kw):
    """A transaction `day_offset` days after the window start (negative = history)."""
    global _n
    _n += 1
    return _enrich(Tx(source=source, account_id=account, id=str(_n), date=SINCE + timedelta(days=day_offset),
                      description=description, memo=kw.pop("memo", "PURCHASE"), amount=amount, currency=currency,
                      original_amount=None, original_currency=None, category=None, pending=False,
                      kind=kw.pop("kind", "normal"), raw=kw.pop("raw", {})))


def history(n=60):
    """A plain spending history: n coffees of about 5 USD, one every 3 days."""
    return [tx(-3 * i - 1, -5.0 - (i % 3), "COFFEE PLACE NEW YORK NY 01/01") for i in range(n)]


def found(txs, check):
    return [f for f in checks.run(txs, SINCE) if f.check == check]


def test_merchant_key_strips_noise():
    assert merchant_key("PAYU*AR*UBER 9 CAP.FEDERAL 07/09 AR Peso 4990.00 X 0.000705411 (EXCHG RTE)") == "UBER"
    assert merchant_key("UBER *TRIP HELP.UBER help.uber.com 04/23") == "UBER"
    assert merchant_key("MERPAGO*VERDULERIA BUENOS AIRES 07/25 AR Peso 12000.00 X 0.0006975 (EXCHG RTE)") == "VERDULERIA BUENOS"
    assert merchant_key("COTO SUCURSAL 108 BUENOS AIRES 09/26") == merchant_key("COTO SUCURSAL 44 BUENOS AIRES 10/02")
    assert merchant_key("Zelle payment to JANE DOE 25727350307") == "ZELLE JANE DOE"


def test_parse_fx():
    assert parse_fx("TAJ ASUNCION 04/08 Guarani 630000 X 0.000155032 (EXCHG RTE)") == ("Guarani", 630000.0)
    assert parse_fx("FABCO SHOES 45 BROOKLYN NY 10/13") is None


def test_new_merchant_large_is_high():
    flags = found(history() + [tx(2, -900.0, "NEVER SEEN STORE MIAMI FL 06/03")], "new_merchant")
    assert len(flags) == 1 and flags[0].severity == checks.HIGH


def test_known_merchant_is_not_new():
    assert not found(history() + [tx(2, -6.0, "COFFEE PLACE NEW YORK NY 06/03")], "new_merchant")


def test_duplicate_charges():
    flags = found(history() + [tx(1, -49.99, "GADGET SHOP AUSTIN TX 06/02"), tx(2, -49.99, "GADGET SHOP AUSTIN TX 06/03")], "duplicate")
    assert len(flags) == 1 and len(flags[0].txs) == 2


def test_merchant_outlier():
    flags = found(history() + [tx(3, -80.0, "COFFEE PLACE NEW YORK NY 06/04")], "merchant_outlier")
    assert len(flags) == 1


def test_card_test_then_large_charge_is_high():
    flags = found(history() + [tx(1, -1.0, "XQZ ONLINE 06/02"), tx(2, -700.0, "LUXURY GOODS PARIS 06/03")], "card_test")
    assert len(flags) == 1 and flags[0].severity == checks.HIGH


def test_dormant_account():
    old = [tx(-200 - i, -20.0, "OLD SHOP TEL AVIV", source="max", account="9999", currency="ILS") for i in range(3)]
    flags = found(history() + old + [tx(1, -20.0, "OLD SHOP TEL AVIV", source="max", account="9999", currency="ILS")], "dormant")
    assert len(flags) == 1


def test_new_card_number():
    hist = [tx(-i - 1, -5.0, "COFFEE PLACE NEW YORK NY", raw={"last4CardNumber": "1234"}) for i in range(30)]
    flags = found(hist + [tx(1, -5.0, "COFFEE PLACE NEW YORK NY", raw={"last4CardNumber": "9876"})], "new_card")
    assert len(flags) == 1


def test_fees_and_card_payments_are_not_spend():
    fee = tx(1, -40.0, "CONSUMER ONLINE USD INTL WIRE FEE", memo="FEE")
    payoff = tx(1, -500.0, "Payment to Chase card ending in 1234", kind="card_payment")
    assert not fee.is_spend and not payoff.is_spend
    assert not found(history() + [fee, payoff], "new_merchant")
    assert len(found(history() + [fee], "fee")) == 1


def test_flag_ids_are_stable():
    txs = history() + [tx(2, -900.0, "NEVER SEEN STORE MIAMI FL 06/03")]
    assert [f.id for f in checks.run(txs, SINCE)] == [f.id for f in checks.run(txs, SINCE)]


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok  ", t.__name__)
    print(f"{len(tests)} passed")
