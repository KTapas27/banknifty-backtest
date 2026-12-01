#!/usr/bin/env python3
"""Run a strategy through the engine.

For now everything runs on MockFeed (free, no subscription). When the Dhan Data
API sub is active, swap MockFeed -> DhanFeed here and the rest is unchanged.

  python run_backtest.py                 # demo strategy on mock data
  python run_backtest.py --strategy demo --lots 1 --capital 200000
"""

from __future__ import annotations

import argparse

from engine import Backtester, Context, CostModel, MockFeed, Portfolio
from strategies import REGISTRY


def main() -> None:
    ap = argparse.ArgumentParser(description="Options backtest runner (mock feed)")
    ap.add_argument("--strategy", default="demo", choices=sorted(REGISTRY),
                    help="which strategy to run (default: demo)")
    ap.add_argument("--capital", type=float, default=200_000.0)
    ap.add_argument("--lot-size", type=int, default=75, help="contracts per lot")
    ap.add_argument("--days", type=int, default=5, help="mock session days")
    ap.add_argument("--exchange", default="NSE", choices=["NSE", "BSE"])
    args = ap.parse_args()

    feed = MockFeed(days=args.days)
    costs = CostModel(exchange=args.exchange)
    portfolio = Portfolio(costs, initial_capital=args.capital)
    ctx = Context(portfolio=portfolio, lot_size=args.lot_size)
    strategy = REGISTRY[args.strategy]()

    res = Backtester(feed, strategy, ctx).run()

    print(f"\n=== {strategy.name} (mock, {args.days}d) ===")
    print(f"Initial capital : {res.initial_capital:>12,.2f}")
    print(f"Final equity    : {res.final_equity:>12,.2f}")
    print(f"Total return    : {res.total_return_pct:>11.2f}%")
    print(f"Max drawdown    : {res.max_drawdown_pct:>11.2f}%")
    print(f"Realized P&L    : {portfolio.realized_pnl:>12,.2f}")
    print(f"Fees paid       : {portfolio.total_fees:>12,.2f}")
    print(f"Legs traded     : {len(portfolio.closed_legs):>12}")
    if portfolio.closed_legs:
        print("\nFirst legs:")
        for leg in portfolio.closed_legs[:6]:
            print(f"  {leg.side:4} {leg.instrument.label():<16}  "
                  f"entry {leg.entry_price:>8.2f} -> exit {leg.exit_price:>8.2f}  "
                  f"pnl {leg.realized():>10,.2f}  [{leg.tag}]")


if __name__ == "__main__":
    main()
