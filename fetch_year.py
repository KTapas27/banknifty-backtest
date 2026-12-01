#!/usr/bin/env python3
"""Fetch + cache all 12 BankNifty monthly cycles for a year, AUTO-DETECTING each
month's expiry from the data (day whose closing ATM premium collapses, after
which the rolling series jumps to the next contract). No calendar guessing --
works across NSE's expiry-day changes (Thu -> Wed -> 2025 moves).

  python fetch_year.py 2023
"""

from __future__ import annotations

import json
import sys
from datetime import date, timedelta
from pathlib import Path

from engine.cache import save_snapshots
from engine.dhan import DHAN_SECURITY_ID, DhanClient, DhanFeed


def detect_expiry(client: DhanClient, year: int, month: int) -> date | None:
    """Probe the ATM CALL series and find the expiry day: closing premium < 60
    and the next day's opening premium jumps (contract rolled), or series ends."""
    frm = date(year, month, 1)
    nxt = (date(year + (month == 12), month % 12 + 1, 1) + timedelta(days=8))
    d = client.rolling_option(DHAN_SECURITY_ID["BANKNIFTY"], "MONTH", 1, "ATM", "CALL",
                              frm.isoformat(), nxt.isoformat())
    ts, close = d.get("timestamp") or [], d.get("close") or []
    if not ts:
        return None
    days: dict[date, list[float]] = {}
    from datetime import datetime, timezone
    for e, c in zip(ts, close):
        dt = datetime.fromtimestamp(e, tz=timezone.utc).astimezone().date()
        days.setdefault(dt, []).append(c)
    ds = sorted(days)
    ends = sorted(days[dd][-1] for dd in ds)
    med = ends[len(ends) // 2] if ends else 0.0
    for i, dd in enumerate(ds):
        if dd.month != month and dd.year == year + (month == 12):
            break
        end = days[dd][-1]
        nxt_open = days[ds[i + 1]][0] if i + 1 < len(ds) else None
        # expiry signature: premium collapsed vs the month AND the series ROLLS
        # (next morning's near contract reopens several times richer)
        if end < max(60.0, 0.25 * med) and (nxt_open is None or nxt_open > 3 * end):
            return dd
    return None


def main() -> None:
    year = int(sys.argv[1])
    client = DhanClient()
    expiries: dict[str, str] = {}
    for m in range(1, 13):
        exp = detect_expiry(client, year, m)
        if exp is None:
            print(f"[warn] cycle {m:02}: expiry NOT detected, skipping", flush=True)
            continue
        expiries[str(m)] = exp.isoformat()
        out = Path(f"out/cache/BANKNIFTY_{exp}.jsonl.gz")
        if out.exists() and out.stat().st_size > 5000:
            print(f"[skip] {m:02}: {out} exists (expiry {exp}, {exp:%a})", flush=True)
            continue
        print(f"[fetch] {m:02}: expiry {exp} ({exp:%a}) ...", flush=True)
        feed = DhanFeed(symbol="BANKNIFTY", expiry=exp, expiry_code=1,
                        from_date=date(year, m, 1).isoformat(),
                        to_date=(exp + timedelta(days=1)).isoformat(), expiry_flag="MONTH")
        n = save_snapshots(feed, out)
        print(f"        cached {n} snapshots -> {out}", flush=True)
    Path(f"out/expiries_{year}.json").write_text(json.dumps(expiries, indent=1))
    print(f"wrote out/expiries_{year}.json ({len(expiries)} cycles)")


if __name__ == "__main__":
    main()
