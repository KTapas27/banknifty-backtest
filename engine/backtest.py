"""The backtest loop: feed -> strategy -> portfolio -> results."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from .feed import CandleFeed, MarketSnapshot
from .portfolio import Portfolio
from .strategy import Context, Strategy


@dataclass
class Result:
    equity_curve: list[tuple[datetime, float]] = field(default_factory=list)
    initial_capital: float = 0.0

    @property
    def final_equity(self) -> float:
        return self.equity_curve[-1][1] if self.equity_curve else self.initial_capital

    @property
    def total_return_pct(self) -> float:
        if not self.initial_capital:
            return 0.0
        return 100.0 * (self.final_equity - self.initial_capital) / self.initial_capital

    @property
    def max_drawdown_pct(self) -> float:
        peak, mdd = -float("inf"), 0.0
        for _, eq in self.equity_curve:
            peak = max(peak, eq)
            if peak > 0:
                mdd = max(mdd, (peak - eq) / peak)
        return 100.0 * mdd


class Backtester:
    def __init__(self, feed: CandleFeed, strategy: Strategy, ctx: Context):
        self.feed = feed
        self.strategy = strategy
        self.ctx = ctx

    def run(self) -> Result:
        pf: Portfolio = self.ctx.portfolio
        res = Result(initial_capital=pf.initial_capital)
        self.strategy.on_start(self.ctx)
        last: MarketSnapshot | None = None
        for snap in self.feed:
            self.strategy.on_bar(self.ctx, snap)
            res.equity_curve.append((snap.ts, pf.equity(snap)))
            last = snap
        if last is not None:
            self.strategy.on_end(self.ctx, last)
            pf.exit_all(last)                       # never leave positions open at end
            res.equity_curve.append((last.ts, pf.equity(last)))
        return res
