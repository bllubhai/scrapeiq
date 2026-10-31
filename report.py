"""
report.py — print a ScrapeIQ report from the terminal.

Usage:
    python3 report.py                  # list available reports
    python3 report.py price_changes    # run one (any file name in sql/queries/)
"""

import sys

import db


def print_table(rows: list[dict]) -> None:
    if not rows:
        print("  (no rows yet: scrape the same page at least twice to see changes)")
        return
    cols = list(rows[0].keys())
    widths = {c: min(40, max(len(c), *(len(str(r[c])) for r in rows))) for c in cols}
    print("  " + "  ".join(c.ljust(widths[c]) for c in cols))
    print("  " + "  ".join("-" * widths[c] for c in cols))
    for r in rows:
        print("  " + "  ".join(str(r[c] if r[c] is not None else "")[:40].ljust(widths[c]) for c in cols))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Reports:", ", ".join(db.QUERY_NAMES))
        sys.exit(0)
    name = sys.argv[1]
    try:
        rows = db.run_query(name)
    except ValueError as e:
        sys.exit(str(e))
    print(f"\n  {name}  ({len(rows)} rows)\n")
    print_table(rows)
    print()
