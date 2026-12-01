"""Market data feeds.

The engine is data-source-agnostic: it consumes a stream of `MarketSnapshot`
objects (one per minute) and never cares where they came from. MockFeed generates
them synthetically (options chain + future + a cash equity) so any strategy type
runs for free; DhanFeed (stub) will pull the same shape from Dhan once the Data
API sub is live.
"""

from __future__ import annotations

import math
import random
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Iterator, Optional
from zoneinfo import ZoneInfo

from .instruments import EQUITY, FUTURE, OPTION, Instrument
from .pricing import bs_price

IST = ZoneInfo("Asia/Kolkata")
_YEAR_MINUTES = 365 * 24 * 60

# Strike-selection sanity bound, as |log(strike / spot)|.
# Dhan's rolling-option feed sporadically labels a BankNifty row with another
# underlying's strike (NIFTY ~0.45x spot, MIDCPNIFTY ~0.22x -> |log| 0.62..1.83),
# and a premium-based selector would happily return one. Real chains stay far
# inside this: an ATM+/-10 window is within ~3% of spot (|log| ~0.03) and even a
# deep-ITM held leg in the widest cached cycle reaches only 0.13. See
# engine.dhan.drop_foreign_strikes.
MAX_ABS_LOG_MONEYNESS = 0.5


@dataclass
class MarketSnapshot:
    """Everything a strategy can see at one minute."""
    ts: datetime
    symbol: str                                   # primary underlying, e.g. 'NIFTY'
    spot: float                                   # primary underlying spot
    expiry: date                                  # primary option/future expiry
    chain: dict[tuple[str, int], float] = field(default_factory=dict)   # (opt_type, strike) -> premium
    future: Optional[float] = None                # near-month future of primary symbol
    equities: dict[str, float] = field(default_factory=dict)            # ticker -> LTP
    atm_iv: Optional[float] = None                # if set, price() models missing strikes (BS fallback)
    rate: float = 0.065                           # risk-free rate for the fallback
    moneyness_bound: float = MAX_ABS_LOG_MONEYNESS   # strike sanity bound for premium-based selection

    # --- option helpers -------------------------------------------------------
    def _t_years(self) -> float:
        close = datetime.combine(self.expiry, time(15, 30), self.ts.tzinfo)
        return max((close - self.ts).total_seconds() / 60.0, 0.0) / _YEAR_MINUTES

    def price(self, opt_type: str, strike: int) -> Optional[float]:
        key = (opt_type.upper(), int(strike))
        if key in self.chain:
            return self.chain[key]
        if self.atm_iv:                            # BS fallback for out-of-window held legs (real Dhan data)
            return round(bs_price(self.spot, int(strike), self._t_years(), self.rate, self.atm_iv, opt_type), 2)
        return None

    def atm(self, step: int = 100) -> int:
        return int(round(self.spot / step) * step)

    def in_moneyness(self, strike: int, bound: Optional[float] = None) -> bool:
        """Could `strike` plausibly belong to THIS underlying's chain right now?

        Judged on |log(strike / spot)| against `bound` (default: the snapshot's
        moneyness_bound). Returns True when there is nothing to judge against --
        no spot, or the bound disabled with None/0 -- so the guard never
        silently empties a chain it cannot reason about.
        """
        b = self.moneyness_bound if bound is None else bound
        if not b or b <= 0 or not self.spot or self.spot <= 0:
            return True
        return strike > 0 and abs(math.log(strike / self.spot)) <= b

    def nearest_by_premium(self, opt_type: str, target: float,
                           max_log_moneyness: Optional[float] = None) -> Optional[int]:
        """Strike whose premium is closest to `target`, ignoring strikes that are
        implausibly far from spot (see in_moneyness). Inert on clean chains."""
        opt_type = opt_type.upper()
        cands = [(k, p) for (ot, k), p in self.chain.items()
                 if ot == opt_type and self.in_moneyness(k, max_log_moneyness)]
        return min(cands, key=lambda kp: abs(kp[1] - target))[0] if cands else None

    def dte(self) -> int:
        return (self.expiry - self.ts.date()).days

    # --- generic pricing (any Instrument) ------------------------------------
    def instrument_price(self, ins: Instrument) -> Optional[float]:
        if ins.kind == OPTION:
            return self.price(ins.opt_type, ins.strike)
        if ins.kind == FUTURE:
            return self.future
        if ins.symbol == self.symbol:
            return self.spot
        return self.equities.get(ins.symbol)


class CandleFeed(ABC):
    @abstractmethod
    def __iter__(self) -> Iterator[MarketSnapshot]:
        ...


class MockFeed(CandleFeed):
    """Synthetic minute feed: BS-priced option chain + a future + one cash stock.

    Enough to exercise strike selection, per-leg SLs, re-entries, MTM, the cost
    model and indicator strategies across all asset types -- no subscription.
    """

    def __init__(self, symbol: str = "NIFTY", start: str = "2024-09-02", days: int = 5,
                 step: int = 100, iv: float = 0.14, rate: float = 0.065,
                 strikes_each_side: int = 40, spot0: float = 24000.0,
                 drift_per_min: float = 0.05, vol_per_min: float = 5.0,
                 equity_symbol: str = "DEMOEQ", equity0: float = 2900.0, seed: int = 7):
        self.symbol = symbol
        self.start = date.fromisoformat(start)
        self.days = days
        self.step = step
        self.iv = iv
        self.rate = rate
        self.n_side = strikes_each_side
        self.spot0 = spot0
        self.drift = drift_per_min
        self.vol = vol_per_min
        self.equity_symbol = equity_symbol
        self.equity0 = equity0
        self.seed = seed

    def _session_days(self) -> list[date]:
        out, d = [], self.start
        while len(out) < self.days:
            if d.weekday() < 5:                    # Mon-Fri (holidays ignored in mock)
                out.append(d)
            d += timedelta(days=1)
        return out

    def __iter__(self) -> Iterator[MarketSnapshot]:
        rng = random.Random(self.seed)
        sessions = self._session_days()
        expiry = sessions[-1]                      # last day = expiry (0-DTE friendly)
        expiry_close = datetime.combine(expiry, datetime.min.time(), IST) + timedelta(hours=15, minutes=30)
        spot, eq = self.spot0, self.equity0
        for d in sessions:
            base = datetime.combine(d, datetime.min.time(), IST) + timedelta(hours=9, minutes=15)
            for k in range(375):                   # 09:15..15:29
                ts = base + timedelta(minutes=k)
                spot += self.drift + rng.gauss(0.0, self.vol)
                eq += rng.gauss(0.05, eq * 0.0006)
                atm = int(round(spot / self.step) * self.step)
                t_years = max((expiry_close - ts).total_seconds() / 60.0, 0.0) / _YEAR_MINUTES
                chain: dict[tuple[str, int], float] = {}
                for i in range(-self.n_side, self.n_side + 1):
                    strike = atm + i * self.step
                    for ot in ("CE", "PE"):
                        chain[(ot, strike)] = round(bs_price(spot, strike, t_years, self.rate, self.iv, ot), 2)
                fut = round(spot * (1 + self.rate * t_years), 2)   # simple cost-of-carry
                yield MarketSnapshot(ts=ts, symbol=self.symbol, spot=round(spot, 2), expiry=expiry,
                                     chain=chain, future=fut, equities={self.equity_symbol: round(eq, 2)})
