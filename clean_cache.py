#!/usr/bin/env python3
"""Screen cached snapshot files for chain rows carrying a FOREIGN strike.

Dhan's rolling-option responses sporadically label a row with another index's
strike -- NIFTY (~0.45x BankNifty spot) or MIDCPNIFTY (~0.22x), on their own
50/25-point grids -- while the premium stays the correct BankNifty premium for
the ATM+/-k strike the snapshot is simultaneously missing. The defect is
upstream and deterministic (the CE and PE series are separate API calls and
both carry the identical bad label at the same minute), so re-fetching will not
clear it: screen the cache instead. See engine.dhan.drop_foreign_strikes.

New pulls are screened automatically -- clean_snapshots() now runs the same
pass, so this script is only for caches fetched before that landed.

  python clean_cache.py                        # DRY RUN over out/cache/*.jsonl.gz
  python clean_cache.py --apply                # rewrite the files in place
  python clean_cache.py --apply out/cache/BANKNIFTY_2024-05-29.jsonl.gz
  python clean_cache.py --bound 0.4 --apply    # tighter sanity bound
"""

from __future__ import annotations

import argparse
import glob
import math
import os
from pathlib import Path

from engine.cache import CachedFeed, save_snapshots
from engine.feed import MAX_ABS_LOG_MONEYNESS

DEFAULT_GLOB = "out/cache/*.jsonl.gz"


def screen_file(path: Path, bound: float, apply: bool) -> tuple[int, int, int, float]:
    """Returns (snapshots, entries, dropped, worst |log(strike/spot)| dropped)."""
    snaps = list(CachedFeed(path))
    entries = dropped = 0
    worst = 0.0
    for s in snaps:
        entries += len(s.chain)
        if not s.spot or s.spot <= 0:
            continue                                # no spot to judge against
        bad = [k for k in s.chain if not s.in_moneyness(k[1], bound)]
        for key in bad:
            if key[1] > 0:
                worst = max(worst, abs(math.log(key[1] / s.spot)))
            del s.chain[key]
        dropped += len(bad)
    if apply and dropped:
        tmp = path.with_suffix(path.suffix + ".tmp")
        save_snapshots(snaps, tmp)
        os.replace(tmp, path)                       # atomic: never leave a half-written cache
    return len(snaps), entries, dropped, worst


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="*", help=f"cache files (default: {DEFAULT_GLOB})")
    ap.add_argument("--bound", type=float, default=MAX_ABS_LOG_MONEYNESS,
                    help=f"max |log(strike/spot)| to keep (default {MAX_ABS_LOG_MONEYNESS})")
    ap.add_argument("--apply", action="store_true",
                    help="rewrite files in place (default: report only)")
    args = ap.parse_args()

    files = [Path(p) for p in (args.paths or sorted(glob.glob(DEFAULT_GLOB)))]
    if not files:
        raise SystemExit(f"no cache files matched {args.paths or DEFAULT_GLOB}")

    tot_snaps = tot_entries = tot_dropped = 0
    dirty = 0
    for f in files:
        snaps, entries, dropped, worst = screen_file(f, args.bound, args.apply)
        tot_snaps += snaps
        tot_entries += entries
        tot_dropped += dropped
        if dropped:
            dirty += 1
            verb = "dropped" if args.apply else "would drop"
            print(f"  {f.name:34s} {verb} {dropped:6d} / {entries:9d} entries "
                  f"(worst |log m| = {worst:.2f})")
    pct = 100.0 * tot_dropped / tot_entries if tot_entries else 0.0
    print(f"\n{len(files)} files, {tot_snaps:,} snapshots, {tot_entries:,} chain entries")
    print(f"{dirty} files affected; {tot_dropped:,} entries ({pct:.3f}%) "
          f"beyond |log(strike/spot)| = {args.bound}")
    if not args.apply:
        print("\nDRY RUN -- nothing written. Re-run with --apply to screen in place.")


if __name__ == "__main__":
    main()
