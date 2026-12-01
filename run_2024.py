#!/usr/bin/env python3
"""Run BOTH forks of the 2024 BankNifty monthly strangle over the cached cycles,
render Quantman-style dashboards (each with the 4-way manual-vs-python comparison)
and transactions CSVs.

Percentages follow the user's convention: gain% on POSITION COST (margin estimate
= 14.5% of one-side notional at entry), which also scales the 4% trigger and the
10% catastrophe SL across years/lot sizes.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Iterator

from engine import Backtester, Context, CostModel, MarketSnapshot, Portfolio
from engine.cache import CachedFeed
from engine.feed import CandleFeed
from engine.report_html import CycleResult, render
from fetch_2024 import EXPIRIES_2024
from strategies import MonthlyStrangle

CAPITAL = 100_000.0          # accounting equity only; risk & % use position cost
LOT = 15                     # 2024 real lot (user's Quantman CSV qty 30 = 2x this)
ENTRY_HM = (9, 20)           # matches the user's Quantman export (09:20:14 entries)

MANUAL_NOADJ = {"Jan": -4, "Feb": 21, "Mar": 20.4, "Apr": -4, "May": -4, "Jun": 19.8,
                "Jul": 8.9, "Aug": 12.2, "Sep": -4, "Oct": -4, "Nov": 17.1, "Dec": 4.9}
MANUAL_ADJ = {"Jan": 6.9, "Feb": 23.2, "Mar": 21.4, "Apr": 7.6, "May": 6, "Jun": 19.8,
              "Jul": 9.8, "Aug": 9.3, "Sep": 4.3, "Oct": 7, "Nov": 17.1, "Dec": 4.7}


class ListFeed(CandleFeed):
    def __init__(self, snaps: list[MarketSnapshot]):
        self.snaps = snaps

    def __iter__(self) -> Iterator[MarketSnapshot]:
        return iter(self.snaps)


def cycle_feed(month: int, expiry: date) -> ListFeed | None:
    p = Path(f"out/cache/BANKNIFTY_{expiry}.jsonl.gz")
    if not p.exists():
        return None
    snaps = [s for s in CachedFeed(p) if date(2024, month, 1) <= s.ts.date() <= expiry]
    return ListFeed(snaps) if snaps else None


def run_fork(adjust: bool) -> list[CycleResult]:
    out: list[CycleResult] = []
    for m, expiry in EXPIRIES_2024.items():
        feed = cycle_feed(m, expiry)
        if feed is None:
            continue
        pf = Portfolio(CostModel(), initial_capital=CAPITAL)
        strat = MonthlyStrangle(adjust=adjust, entry_hm=ENTRY_HM)
        Backtester(feed, strat, Context(portfolio=pf, lot_size=LOT)).run()
        out.append(CycleResult(label=expiry.strftime("%b %Y"), legs=list(pf.closed_legs),
                               fees=pf.total_fees, base=getattr(strat, "month_base", 0.0)))
    return out


FORKS = {
    "A": ("fork A (naked, 4% stop)", dict(adjust=False)),
    "B": ("fork B (with adjustment)", dict(adjust=True)),
    "C": ("fork C (B + roll untested side)", dict(adjust=True, roll_untested=True)),
    "D": ("fork D (B + standing protective put)", dict(adjust=True, standing_put=True)),
    "E": ("fork E (ultimate: B + calm-IV-gated roll)", dict(adjust=True, roll_untested=True, roll_max_iv=0.16)),
}


def main() -> None:
    results = {k: run_fork_kwargs(kw) for k, (_, kw) in FORKS.items()}
    pcts = {k: {c.label.split()[0]: round(c.pct, 1) for c in v} for k, v in results.items()}
    comparison = [("Manual (no adj)", MANUAL_NOADJ), ("Python fork A", pcts["A"]),
                  ("Manual (with adj)", MANUAL_ADJ), ("Python fork B", pcts["B"]),
                  ("Python fork C", pcts["C"]), ("Python fork D", pcts["D"])]

    hdr = f"{'':6} {'man-adj':>8}" + "".join(f" {'py-'+k:>7}" for k in FORKS)
    print(hdr)
    for mon in ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"):
        row = f"{mon:6} {MANUAL_ADJ.get(mon, 0):>+8.1f}"
        for k in FORKS:
            row += f" {pcts[k].get(mon, 0):>+7.1f}"
        print(row)
    row = f"{'TOTAL':6} {sum(MANUAL_ADJ.values()):>+8.1f}"
    for k in FORKS:
        row += f" {sum(pcts[k].values()):>+7.1f}"
    print(row)

    for k, (name, _) in FORKS.items():
        render(results[k], f"out/report_2024_fork{k}.html",
               title=f"BankNifty monthly short strangle 2024 — {name}",
               capital=CAPITAL, lot_size=LOT, entry_time="09:20",
               csv_path=f"out/transactions_2024_fork{k}.csv", comparison=comparison)
    print("\ndashboards: " + ", ".join(f"out/report_2024_fork{k}.html" for k in FORKS))


def run_fork_kwargs(kw: dict) -> list[CycleResult]:
    out: list[CycleResult] = []
    for m, expiry in EXPIRIES_2024.items():
        feed = cycle_feed(m, expiry)
        if feed is None:
            continue
        pf = Portfolio(CostModel(), initial_capital=CAPITAL)
        strat = MonthlyStrangle(entry_hm=ENTRY_HM, **kw)
        Backtester(feed, strat, Context(portfolio=pf, lot_size=LOT)).run()
        out.append(CycleResult(label=expiry.strftime("%b %Y"), legs=list(pf.closed_legs),
                               fees=pf.total_fees, base=getattr(strat, "month_base", 0.0)))
    return out


if __name__ == "__main__":
    main()
