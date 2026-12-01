"""Execution/liquidity model -- candle closes are LTP, not fills.

Backtests (ours AND Quantman's) fill at the 1-min close, ignoring the bid-ask
spread. Real BankNifty MONTHLY options:
  * near-ATM: tight books, ~0.1-0.3% of premium half-spread;
  * intrinsic-heavy (ITM) strikes: much wider, ~0.5-1%+ -- and that is exactly
    where losing short legs sit when they are bought back;
  * strikes outside Dhan's ATM+/-10 window (our BS-fallback prices): no observed
    market at all -- assume the worst tier.
Every fill is adjusted AGAINST the trader; statutory costs are then computed on
the adjusted (worse) fill value. Conservative by design -- tune the knobs.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class ExecutionModel:
    base_slip_pct: float = 0.0025      # near-ATM half-spread (~0.25% of premium)
    itm_slip_pct: float = 0.0075       # intrinsic > 50% of premium -> wider book
    synthetic_slip_pct: float = 0.010  # BS-fallback fills (no visible market)
    other_slip_pct: float = 0.0002     # futures/equity (bps)
    min_slip: float = 0.30             # never finer than ~6 ticks

    def fill_option(self, side: str, price: float, *, spot: float, strike: float,
                    opt_type: str, synthetic: bool) -> float:
        pct = self.base_slip_pct
        if synthetic:
            pct = self.synthetic_slip_pct
        else:
            intrinsic = max(spot - strike, 0.0) if opt_type == "CE" else max(strike - spot, 0.0)
            if price > 0 and intrinsic / price > 0.5:
                pct = self.itm_slip_pct
        adj = max(price * pct, self.min_slip)
        return round(price - adj if side.upper() == "SELL" else price + adj, 2)

    def fill_other(self, side: str, price: float) -> float:
        adj = price * self.other_slip_pct
        return round(price - adj if side.upper() == "SELL" else price + adj, 2)
