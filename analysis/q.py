"""Run a read-only SQL query against the finance database.

    python -m analysis.q "SELECT source, COUNT(*) FROM transactions GROUP BY 1"

The connection is opened read-only, so a query can never change the data.
"""

import sys

from .data import DB_PATH, connect_readonly


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    conn = connect_readonly(DB_PATH)
    cur = conn.execute(argv[0])
    cols = [d[0] for d in cur.description or []]
    rows = [["" if v is None else (f"{v:,.2f}" if isinstance(v, float) else str(v)) for v in r] for r in cur.fetchall()]
    widths = [max(len(c), *(len(r[i]) for r in rows)) if rows else len(c) for i, c in enumerate(cols)]
    print("  ".join(c.ljust(w) for c, w in zip(cols, widths)))
    for r in rows:
        print("  ".join(v.ljust(w) for v, w in zip(r, widths)))
    print(f"({len(rows)} rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
