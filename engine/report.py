"""Multi-cycle backtesting + reporting.

Run a strategy across many expiry cycles (one feed per cycle), collect per-cycle
P&L, and summarise -- the tool for lining a strategy up against your month-by-month
journal (Phase 3). Pure stdlib.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Callable, Iterable

from .backtest import Backtester
from .costs import CostModel
from .feed import CandleFeed
from .portfolio import Portfolio
from .strategy import Context, Strategy


@dataclass
class CycleRow:
    label: str
    realized: float
    fees: float
    legs: int

    @property
    def net(self) -> float:
        return self.realized - self.fees


@dataclass
class MultiCycleResult:
    rows: list[CycleRow] = field(default_factory=list)
    initial_capital: float = 0.0

    @property
    def net_total(self) -> float:
        return sum(r.net for r in self.rows)

    @property
    def total_return_pct(self) -> float:
        return 100.0 * self.net_total / self.initial_capital if self.initial_capital else 0.0

    @property
    def win_rate_pct(self) -> float:
        if not self.rows:
            return 0.0
        return 100.0 * sum(1 for r in self.rows if r.net > 0) / len(self.rows)

    @property
    def avg_win(self) -> float:
        w = [r.net for r in self.rows if r.net > 0]
        return sum(w) / len(w) if w else 0.0

    @property
    def avg_loss(self) -> float:
        l = [r.net for r in self.rows if r.net <= 0]
        return sum(l) / len(l) if l else 0.0

    @property
    def max_cycle_loss(self) -> float:
        return min((r.net for r in self.rows), default=0.0)

    def to_csv(self, path: str | Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["cycle", "realized", "fees", "net", "legs"])
            for r in self.rows:
                w.writerow([r.label, f"{r.realized:.2f}", f"{r.fees:.2f}", f"{r.net:.2f}", r.legs])

    def summary(self) -> str:
        lines = [
            f"cycles={len(self.rows)}  net={self.net_total:,.0f}  return={self.total_return_pct:.2f}%",
            f"win_rate={self.win_rate_pct:.0f}%  avg_win={self.avg_win:,.0f}  "
            f"avg_loss={self.avg_loss:,.0f}  worst_cycle={self.max_cycle_loss:,.0f}",
        ]
        return "\n".join(lines)


def run_cycles(cycles: Iterable[tuple[str, CandleFeed]],
               strategy_factory: Callable[[], Strategy],
               *, lot_size_for: Callable[[str], int] | int = 75,
               cost_model: CostModel | None = None,
               initial_capital: float = 400_000.0) -> MultiCycleResult:
    """Run `strategy_factory()` fresh on each (label, feed) cycle.

    lot_size_for: either a fixed int, or a callable label->lot_size (wire it to
    calendar.lot_size so each cycle uses the correct historical lot size).
    """
    costs = cost_model or CostModel()
    res = MultiCycleResult(initial_capital=initial_capital)
    for label, feed in cycles:
        pf = Portfolio(costs, initial_capital=initial_capital)
        lot = lot_size_for(label) if callable(lot_size_for) else lot_size_for
        Backtester(feed, strategy_factory(), Context(portfolio=pf, lot_size=lot)).run()
        res.rows.append(CycleRow(label=label, realized=pf.realized_pnl,
                                 fees=pf.total_fees, legs=len(pf.closed_legs)))
    return res
