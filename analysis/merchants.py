"""Turn bank description strings into a stable merchant key.

The same merchant shows up with different trailing noise on every charge
(dates, exchange-rate details, terminal ids, cities). Checks such as
"first time at this merchant" only work on a normalised key.
"""

import re

# Chase appends "MM/DD <currency name> <amount> X <rate> (EXCHG RTE)" to card
# purchases made in a foreign currency.
FX_RE = re.compile(r"\s(\d\d/\d\d)\s+(.+?)\s+([\d.,]+)\s+X\s+([\d.]+)\s+\(EXCHG RTE\)\s*$")
TRAILING_DATE_RE = re.compile(r"\s\d\d/\d\d\s*$")

# Payment processors that sit in front of the real merchant: drop the prefix.
PROCESSOR_RE = re.compile(
    r"^(?:PROPINA\*)?(?:MERPAGO|PVS|GMF|CP|SQ|TST|DLOCAL|DLO|PAYU\*AR|PAYU|PAYPAL|GOOGLE|APPLE\.COM/BILL)\s*\*\s*",
    re.IGNORECASE,
)

# Platforms whose descriptions vary per order: collapse to one merchant.
ALIASES = [
    (re.compile(p, re.IGNORECASE), name) for p, name in [
        (r"\bUBER\b", "UBER"), (r"\bDIDI\b", "DIDI"), (r"\bBOLT\b", "BOLT"),
        (r"PEDIDOS ?YA", "PEDIDOSYA"), (r"AIRBNB", "AIRBNB"), (r"AMAZON|AMZN", "AMAZON"),
        (r"ALIEXPRESS", "ALIEXPRESS"), (r"OPENAI", "OPENAI"), (r"ANTHROPIC", "ANTHROPIC"),
        (r"FIRSTCARD", "FIRSTCARD"), (r"SUBE VIAJES", "SUBE VIAJES"), (r"EMOVA", "EMOVA SUBTE"),
        (r"AIRALO", "AIRALO"), (r"WOLT", "WOLT"), (r"WESTERN UNION|^WUVISA", "WESTERN UNION"),
        (r"INTERACTIVE BROK", "INTERACTIVE BROKERS"), (r"CLOUDFLARE", "CLOUDFLARE"),
    ]
]
ZELLE_RE = re.compile(r"^ZELLE PAYMENT (?:TO|FROM) (.+?)(?: JPM\w+| \d{6,}|$)", re.IGNORECASE)
WIRE_BEN_RE = re.compile(r"\bBEN:\s*(.+?)\s+(?:REF:|SSN:|TRN:|$)", re.IGNORECASE)
COUNTRY_TAIL_RE = re.compile(r"\s([A-Z]{3})\s*$")  # Max foreign rows end in an ISO-3 country


def parse_fx(description: str):
    """Chase foreign purchase -> (currency name, foreign amount) or None."""
    m = FX_RE.search(description or "")
    if not m:
        return None
    try:
        return m.group(2).strip(), float(m.group(3).replace(",", ""))
    except ValueError:
        return m.group(2).strip(), None


def merchant_key(description: str) -> str:
    text = " ".join((description or "").split())
    if not text:
        return "(blank)"
    z = ZELLE_RE.match(text)
    if z:
        return "ZELLE " + z.group(1).upper()
    w = WIRE_BEN_RE.search(text)
    if w:
        return "WIRE " + w.group(1).upper()
    text = FX_RE.sub("", " " + text).strip() if FX_RE.search(" " + text) else text
    text = TRAILING_DATE_RE.sub("", text)
    text = re.sub(r"^POS DEBIT\s+", "", text, flags=re.IGNORECASE)
    text = PROCESSOR_RE.sub("", text)
    for rx, name in ALIASES:
        if rx.search(text):
            return name
    text = re.sub(r"\b(?:ID|PPD ID|WEB ID|CCD ID):?\s*\S+", "", text, flags=re.IGNORECASE)
    tokens = [t for t in re.split(r"[\s*-]+", text.upper()) if t and not re.fullmatch(r"[\d#./-]+", t)]
    tokens = [t.strip("-.,") for t in tokens if t.strip("-.,")]
    return " ".join(tokens[:2]) or text.upper()[:30]


def country_tail(description: str):
    m = COUNTRY_TAIL_RE.search(description or "")
    return m.group(1) if m else None
