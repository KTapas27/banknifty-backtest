#!/usr/bin/env python3
"""Pull one expiry cycle from Dhan and cache it to disk (run once per cycle).

Needs the Data API subscription. After caching, backtest offline forever with
CachedFeed (no API, travel-proof).

  python fetch_data.py --symbol BANKNIFTY --from 2024-08-30 --to 2024-09-27 \
      --expiry 2024-09-26 --expiry-code 1

Then in a backtest:
  from engine.cache import CachedFeed
  feed = CachedFeed("out/cache/BANKNIFTY_2024-09-26.jsonl.gz")
"""

from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path

from engine.cache import save_snapshots
from engine.dhan import DhanFeed


def main() -> None:
    ap = argparse.ArgumentParser(description="Fetch one cycle from Dhan -> cache")
    ap.add_argument("--symbol", default="BANKNIFTY")
    ap.add_argument("--from", dest="from_date", required=True, help="cycle start YYYY-MM-DD")
    ap.add_argument("--to", dest="to_date", required=True, help="cycle end+1 YYYY-MM-DD (non-inclusive)")
    ap.add_argument("--expiry", required=True, help="cycle expiry YYYY-MM-DD")
    ap.add_argument("--expiry-flag", default="MONTH", choices=["MONTH", "WEEK"])
    ap.add_argument("--expiry-code", type=int, default=1)
    ap.add_argument("--window", type=int, default=10, help="ATM +/- strikes to pull")
    ap.add_argument("--out", default=None, help="output path (.jsonl.gz)")
    args = ap.parse_args()

    feed = DhanFeed(symbol=args.symbol, expiry=date.fromisoformat(args.expiry),
                    expiry_code=args.expiry_code, from_date=args.from_date, to_date=args.to_date,
                    expiry_flag=args.expiry_flag, window=args.window)
    out = args.out or f"out/cache/{args.symbol}_{args.expiry}.jsonl.gz"
    n = save_snapshots(feed, out)
    print(f"Cached {n} snapshots -> {out}")
    if n == 0:
        print("WARNING: 0 snapshots. Check securityId / expiry_code / dates (see engine/dhan.py notes).")


if __name__ == "__main__":
    main()
