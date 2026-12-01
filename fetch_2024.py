#!/usr/bin/env python3
"""Fetch + cache all 12 BankNifty monthly cycles of 2024 (skips existing files).

Windows follow the user's Quantman export: entry = first trading day of the
calendar month (fromDate=1st; the API starts at the first trading day), exit =
monthly expiry. Expiry dates are ground truth from the user's CSV (Jan-Jun) and
last-Wed + holiday shift for Jul-Dec (Dec 25 Christmas -> Dec 24).
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

from engine.cache import save_snapshots
from engine.dhan import DhanFeed

EXPIRIES_2024 = {
    1: date(2024, 1, 25),  2: date(2024, 2, 29),  3: date(2024, 3, 27),
    4: date(2024, 4, 24),  5: date(2024, 5, 29),  6: date(2024, 6, 26),
    7: date(2024, 7, 31),  8: date(2024, 8, 28),  9: date(2024, 9, 25),
    10: date(2024, 10, 30), 11: date(2024, 11, 27), 12: date(2024, 12, 24),
}


def main() -> None:
    for m, expiry in EXPIRIES_2024.items():
        out = Path(f"out/cache/BANKNIFTY_{expiry}.jsonl.gz")
        if out.exists() and out.stat().st_size > 5000:      # skip only real caches, not crash leftovers
            print(f"[skip] {out} exists")
            continue
        frm = date(2024, m, 1).isoformat()
        to = (expiry + timedelta(days=1)).isoformat()
        print(f"[fetch] cycle {m:02}: {frm} -> {expiry} ...", flush=True)
        feed = DhanFeed(symbol="BANKNIFTY", expiry=expiry, expiry_code=1,
                        from_date=frm, to_date=to, expiry_flag="MONTH")
        n = save_snapshots(feed, out)
        print(f"        cached {n} snapshots -> {out}", flush=True)


if __name__ == "__main__":
    main()
