#!/usr/bin/env python3
"""Run all strategy forks for any cached year (out-of-sample harness).

  python run_year.py --year 2023

Frozen configs -- no per-year tuning. Lot size is taken from calendar per entry
month (2023: 25 -> 15 mid-year; 2025: 30 -> 35). Renders dashboards + CSVs and
prints the manual-vs-forks table.
"""

from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path
from typing import Iterator

from engine import Backtester, Context, CostModel, MarketSnapshot, Portfolio, calendar
from engine.execution import ExecutionModel
from engine.cache import CachedFeed
from engine.feed import CandleFeed
from engine.report_html import CycleResult, render
from strategies import MonthlyStrangle

ENTRY_HM = (9, 20)
CAPITAL = 100_000.0            # accounting only; risk & % are on position cost

FORKS = {
    "A": ("fork A (naked, 4% stop)", dict(adjust=False)),
    "B": ("fork B (with adjustment)", dict(adjust=True)),
    "C": ("fork C (B + roll untested side)", dict(adjust=True, roll_untested=True)),
    "D": ("fork D (B + standing protective put)", dict(adjust=True, standing_put=True)),
    "E": ("fork E (B + calm-IV-gated roll)", dict(adjust=True, roll_untested=True, roll_max_iv=0.16)),
}

MANUALS = {
    2023: {"no adj": {"Jan": 12.1, "Feb": 11.3, "Mar": 15.8, "Apr": -4, "May": 5.8, "Jun": 10.4,
                      "Jul": -4, "Aug": 8.9, "Sep": -4, "Oct": 7.1, "Nov": -4, "Dec": -4},
           "with adj": {"Jan": 12.3, "Feb": 20.7, "Mar": 16.7, "Apr": -4.6, "May": 6.6, "Jun": 13.4,
                        "Jul": -8.2, "Aug": 7.3, "Sep": 3.4, "Oct": 9.5, "Nov": 0.5, "Dec": 10.9}},
    2024: {"no adj": {"Jan": -4, "Feb": 21, "Mar": 20.4, "Apr": -4, "May": -4, "Jun": 19.8,
                      "Jul": 8.9, "Aug": 12.2, "Sep": -4, "Oct": -4, "Nov": 17.1, "Dec": 4.9},
           "with adj": {"Jan": 6.9, "Feb": 23.2, "Mar": 21.4, "Apr": 7.6, "May": 6, "Jun": 19.8,
                        "Jul": 9.8, "Aug": 9.3, "Sep": 4.3, "Oct": 7, "Nov": 17.1, "Dec": 4.7}},
    2025: {"no adj": {"Jan": -4, "Feb": 20.7, "Mar": 11.6, "Apr": 12.6, "May": 19.1, "Jun": 3.1,
                      "Jul": 7.9, "Aug": 9.4, "Sep": -4, "Oct": -4, "Nov": 13.6, "Dec": 19.2},
           "with adj": {"Jan": 4.3, "Feb": 20.7, "Mar": 11.6, "Apr": 12.6, "May": 19.1, "Jun": 8,
                        "Jul": 7.9, "Aug": 9.4, "Sep": 7.7, "Oct": -4, "Nov": 13.6, "Dec": 19.2}},
}

MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")

# User's ACTUAL per-month investment/margin (lakhs) from their journals -- the
# base for both % reporting and trigger sizing. 2024 had no column -> estimate.
INVESTMENTS = {
    2023: [2.36, 2.36, 2.35, 2.33, 2.33, 2.31, 2.35, 2.42, 2.40, 2.41, 2.38, 2.38],
    2025: [2.22, 2.49, 2.44, 2.42, 2.63, 2.61, 3.09, 3.04, 2.65, 2.26, 2.27, 2.31],
}


class ListFeed(CandleFeed):
    def __init__(self, snaps: list[MarketSnapshot]):
        self.snaps = snaps

    def __iter__(self) -> Iterator[MarketSnapshot]:
        return iter(self.snaps)


def load_expiries(year: int) -> dict[int, date]:
    p = Path(f"out/expiries_{year}.json")
    if p.exists():
        return {int(k): date.fromisoformat(v) for k, v in json.loads(p.read_text()).items()}
    if year == 2024:
        from fetch_2024 import EXPIRIES_2024
        return EXPIRIES_2024
    raise SystemExit(f"no out/expiries_{year}.json -- run fetch_year.py {year}")


def cycle_feed(year: int, month: int, expiry: date) -> ListFeed | None:
    p = Path(f"out/cache/BANKNIFTY_{expiry}.jsonl.gz")
    if not p.exists():
        return None
    snaps = [s for s in CachedFeed(p) if date(year, month, 1) <= s.ts.date() <= expiry]
    return ListFeed(snaps) if snaps else None


LIQUIDITY = True               # set False (or --no-liquidity) for frictionless fills


def run_fork(year: int, expiries: dict[int, date], kw: dict) -> list[CycleResult]:
    out: list[CycleResult] = []
    for m, expiry in sorted(expiries.items()):
        feed = cycle_feed(year, m, expiry)
        if feed is None:
            continue
        lot = calendar.lot_size("BANKNIFTY", date(year, m, 1))
        inv = INVESTMENTS.get(year)
        base = inv[m - 1] * 1e5 if inv else None
        pf = Portfolio(CostModel(), initial_capital=CAPITAL,
                       execution=ExecutionModel() if LIQUIDITY else None)
        strat = MonthlyStrangle(entry_hm=ENTRY_HM, base_override=base, **kw)
        Backtester(feed, strat, Context(portfolio=pf, lot_size=lot)).run()
        out.append(CycleResult(label=expiry.strftime("%b %Y"), legs=list(pf.closed_legs),
                               fees=pf.total_fees, base=getattr(strat, "month_base", 0.0)))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, required=True)
    ap.add_argument("--no-liquidity", action="store_true")
    args = ap.parse_args()
    if args.no_liquidity:
        global LIQUIDITY
        LIQUIDITY = False
    year = args.year
    expiries = load_expiries(year)
    man = MANUALS.get(year, {})

    results = {k: run_fork(year, expiries, kw) for k, (_, kw) in FORKS.items()}
    pcts = {k: {c.label.split()[0]: round(c.pct, 1) for c in v} for k, v in results.items()}

    comparison = [(f"Manual (no adj)", man.get("no adj", {})), ("Python fork A", pcts["A"]),
                  (f"Manual (with adj)", man.get("with adj", {})), ("Python fork B", pcts["B"]),
                  ("Python fork C", pcts["C"]), ("Python fork D", pcts["D"]),
                  ("Python fork E", pcts["E"])]

    print(f"{'':6} {'man-no':>7} {'man-adj':>8}" + "".join(f" {'py-' + k:>7}" for k in FORKS))
    for mon in MONTHS:
        row = f"{mon:6} {man.get('no adj', {}).get(mon, 0):>+7.1f} {man.get('with adj', {}).get(mon, 0):>+8.1f}"
        for k in FORKS:
            row += f" {pcts[k].get(mon, 0):>+7.1f}"
        print(row)
    row = f"{'TOTAL':6} {sum(man.get('no adj', {}).values()):>+7.1f} {sum(man.get('with adj', {}).values()):>+8.1f}"
    for k in FORKS:
        row += f" {sum(pcts[k].values()):>+7.1f}"
    print(row)

    for k, (name, _) in FORKS.items():
        render(results[k], f"out/report_{year}_fork{k}.html",
               title=f"BankNifty monthly short strangle {year} — {name}",
               capital=CAPITAL, lot_size=0, entry_time="09:20",
               csv_path=f"out/transactions_{year}_fork{k}.csv", comparison=comparison)
    print(f"\ndashboards: out/report_{year}_fork[A-E].html")


if __name__ == "__main__":
    main()
