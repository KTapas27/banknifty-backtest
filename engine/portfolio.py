"""Positions, P&L and mark-to-market -- for any instrument.

Accounting:  equity = initial_capital + realized_pnl + unrealized_pnl - fees
A SELL leg profits as price falls; a BUY leg profits as price rises. Same math
for options, futures and equities -- only the cost segment differs.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from typing import TYPE_CHECKING

from . import instruments as ins
from .costs import CostModel
from .feed import MarketSnapshot
from .instruments import Instrument

if TYPE_CHECKING:
    from .execution import ExecutionModel


@dataclass
class Leg:
    instrument: Instrument
    side: str                       # 'SELL' / 'BUY'
    qty: int                        # absolute units (lots*lot_size, or shares)
    entry_price: float
    entry_ts: datetime
    tag: str = ""
    exit_price: Optional[float] = None
    exit_ts: Optional[datetime] = None

    # option back-compat accessors (used by display / option strategies)
    @property
    def opt_type(self) -> str:
        return self.instrument.opt_type

    @property
    def strike(self) -> int:
        return self.instrument.strike

    @property
    def is_open(self) -> bool:
        return self.exit_price is None

    def _dir(self) -> int:
        return 1 if self.side.upper() == "SELL" else -1

    def unrealized(self, price: float) -> float:
        return self._dir() * (self.entry_price - price) * self.qty

    def realized(self) -> float:
        if self.exit_price is None:
            return 0.0
        return self._dir() * (self.entry_price - self.exit_price) * self.qty


class Portfolio:
    def __init__(self, costs: CostModel, initial_capital: float = 200_000.0,
                 execution: "ExecutionModel | None" = None):
        self.costs = costs
        self.initial_capital = initial_capital
        self.execution = execution
        self.open_legs: list[Leg] = []
        self.closed_legs: list[Leg] = []
        self.realized_pnl = 0.0
        self.total_fees = 0.0

    # --- generic entry --------------------------------------------------------
    def _filled(self, snap: MarketSnapshot, instrument: Instrument, side: str,
                mid: float) -> float:
        if self.execution is None:
            return mid
        if instrument.kind == ins.OPTION:
            synthetic = (instrument.opt_type, instrument.strike) not in snap.chain
            return self.execution.fill_option(side, mid, spot=snap.spot,
                                              strike=instrument.strike,
                                              opt_type=instrument.opt_type,
                                              synthetic=synthetic)
        return self.execution.fill_other(side, mid)

    def enter_instrument(self, snap: MarketSnapshot, instrument: Instrument,
                         side: str, qty: int, tag: str = "") -> Optional[Leg]:
        price = snap.instrument_price(instrument)
        if price is None:
            return None                            # not priceable (e.g. outside ATM+/-10)
        price = self._filled(snap, instrument, side, price)
        leg = Leg(instrument=instrument, side=side.upper(), qty=qty,
                  entry_price=price, entry_ts=snap.ts, tag=tag)
        self.total_fees += self.costs.charges(instrument.segment(), side, price * qty, snap.ts).total
        self.open_legs.append(leg)
        return leg

    # --- convenience per asset type ------------------------------------------
    def enter(self, snap: MarketSnapshot, opt_type: str, strike: int, side: str,
              qty: int, tag: str = "") -> Optional[Leg]:
        """Option entry (back-compatible signature)."""
        instrument = ins.option(snap.symbol, opt_type, strike, snap.expiry)
        return self.enter_instrument(snap, instrument, side, qty, tag)

    def enter_future(self, snap: MarketSnapshot, side: str, qty: int, tag: str = "") -> Optional[Leg]:
        return self.enter_instrument(snap, ins.future(snap.symbol, snap.expiry), side, qty, tag)

    def enter_equity(self, snap: MarketSnapshot, symbol: str, side: str, qty: int,
                     product: str = "MIS", tag: str = "") -> Optional[Leg]:
        return self.enter_instrument(snap, ins.equity(symbol, product), side, qty, tag)

    # --- exits ----------------------------------------------------------------
    def exit(self, snap: MarketSnapshot, leg: Leg) -> None:
        price = snap.instrument_price(leg.instrument)
        if price is None:
            return
        close_side = "BUY" if leg.side == "SELL" else "SELL"
        price = self._filled(snap, leg.instrument, close_side, price)
        leg.exit_price = price
        leg.exit_ts = snap.ts
        self.total_fees += self.costs.charges(leg.instrument.segment(), close_side, price * leg.qty, snap.ts).total
        self.realized_pnl += leg.realized()
        self.open_legs.remove(leg)
        self.closed_legs.append(leg)

    def exit_all(self, snap: MarketSnapshot) -> None:
        for leg in list(self.open_legs):
            self.exit(snap, leg)

    # --- valuation ------------------------------------------------------------
    def unrealized(self, snap: MarketSnapshot) -> float:
        total = 0.0
        for leg in self.open_legs:
            p = snap.instrument_price(leg.instrument)
            if p is not None:
                total += leg.unrealized(p)
        return total

    def equity(self, snap: MarketSnapshot) -> float:
        return self.initial_capital + self.realized_pnl + self.unrealized(snap) - self.total_fees
