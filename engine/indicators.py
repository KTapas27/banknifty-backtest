"""Streaming indicators for signal-based strategies.

Feed per-minute (ts, price[, volume]) into a CandleAggregator to build N-minute
candles, then push completed candles into the indicators. All are incremental
(no pandas) so they run inside the per-bar loop cheaply.

Covers what the SENSEX screenshot needs (VWAP, SuperTrend, Pivot Points, RSI,
previous candle) plus common extras (SMA/EMA/ATR).
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime
from typing import Optional


@dataclass
class Candle:
    ts: datetime          # bucket start
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0

    @property
    def typical(self) -> float:
        return (self.high + self.low + self.close) / 3.0


class CandleAggregator:
    """Aggregate ticks into fixed N-minute candles. update() returns a Candle
    when a bucket completes (i.e. the incoming tick opened a new bucket)."""

    def __init__(self, minutes: int = 5):
        self.minutes = minutes
        self._cur: Optional[Candle] = None
        self._bucket: Optional[int] = None

    def _bucket_id(self, ts: datetime) -> int:
        return (ts.hour * 60 + ts.minute) // self.minutes

    def update(self, ts: datetime, price: float, volume: float = 0.0) -> Optional[Candle]:
        b = self._bucket_id(ts)
        completed: Optional[Candle] = None
        if self._cur is None or b != self._bucket:
            completed = self._cur
            self._cur = Candle(ts=ts, open=price, high=price, low=price, close=price, volume=volume)
            self._bucket = b
        else:
            c = self._cur
            c.high = max(c.high, price)
            c.low = min(c.low, price)
            c.close = price
            c.volume += volume
        return completed


class SMA:
    def __init__(self, period: int):
        self.period = period
        self.buf: deque[float] = deque(maxlen=period)

    def update(self, x: float) -> Optional[float]:
        self.buf.append(x)
        return sum(self.buf) / len(self.buf) if len(self.buf) == self.period else None


class EMA:
    def __init__(self, period: int):
        self.k = 2.0 / (period + 1)
        self.value: Optional[float] = None

    def update(self, x: float) -> float:
        self.value = x if self.value is None else (x - self.value) * self.k + self.value
        return self.value


class RSI:
    """Wilder's RSI."""

    def __init__(self, period: int = 14):
        self.period = period
        self.prev: Optional[float] = None
        self.avg_gain = self.avg_loss = 0.0
        self.count = 0

    def update(self, close: float) -> Optional[float]:
        if self.prev is None:
            self.prev = close
            return None
        change = close - self.prev
        self.prev = close
        gain, loss = max(change, 0.0), max(-change, 0.0)
        self.count += 1
        if self.count <= self.period:
            self.avg_gain += gain / self.period
            self.avg_loss += loss / self.period
            if self.count < self.period:
                return None
        else:
            self.avg_gain = (self.avg_gain * (self.period - 1) + gain) / self.period
            self.avg_loss = (self.avg_loss * (self.period - 1) + loss) / self.period
        if self.avg_loss == 0:
            return 100.0
        rs = self.avg_gain / self.avg_loss
        return 100.0 - 100.0 / (1.0 + rs)


class ATR:
    """Wilder's ATR from candles."""

    def __init__(self, period: int = 10):
        self.period = period
        self.prev_close: Optional[float] = None
        self.value: Optional[float] = None
        self.count = 0
        self._seed = 0.0

    def update(self, c: Candle) -> Optional[float]:
        if self.prev_close is None:
            tr = c.high - c.low
        else:
            tr = max(c.high - c.low, abs(c.high - self.prev_close), abs(c.low - self.prev_close))
        self.prev_close = c.close
        self.count += 1
        if self.count <= self.period:
            self._seed += tr
            if self.count == self.period:
                self.value = self._seed / self.period
            return self.value
        self.value = (self.value * (self.period - 1) + tr) / self.period
        return self.value


class SuperTrend:
    """SuperTrend(period, multiplier). Returns (line, direction) where
    direction = +1 uptrend (price above line) / -1 downtrend."""

    def __init__(self, period: int = 10, multiplier: float = 2.0):
        self.mult = multiplier
        self.atr = ATR(period)
        self.final_upper: Optional[float] = None
        self.final_lower: Optional[float] = None
        self.line: Optional[float] = None
        self.direction = 1

    def update(self, c: Candle) -> Optional[tuple[float, int]]:
        atr = self.atr.update(c)
        if atr is None:
            return None
        mid = (c.high + c.low) / 2.0
        basic_upper = mid + self.mult * atr
        basic_lower = mid - self.mult * atr
        fu = self.final_upper
        fl = self.final_lower
        self.final_upper = basic_upper if fu is None or basic_upper < fu or c.close > fu else fu
        self.final_lower = basic_lower if fl is None or basic_lower > fl or c.close < fl else fl
        if self.line is None:
            self.line = self.final_upper
        if self.line == fu:
            self.direction = -1 if c.close <= self.final_upper else 1
        else:
            self.direction = 1 if c.close >= self.final_lower else -1
        self.line = self.final_lower if self.direction == 1 else self.final_upper
        return self.line, self.direction


class SessionVWAP:
    """Volume-weighted average price, reset each calendar day."""

    def __init__(self):
        self.day = None
        self.pv = 0.0
        self.vol = 0.0
        self.value: Optional[float] = None

    def update(self, c: Candle) -> Optional[float]:
        d = c.ts.date()
        if d != self.day:
            self.day, self.pv, self.vol = d, 0.0, 0.0
        v = c.volume if c.volume > 0 else 1.0     # premium series often lacks volume -> unit weight
        self.pv += c.typical * v
        self.vol += v
        self.value = self.pv / self.vol if self.vol else None
        return self.value


class PivotPoints:
    """Traditional daily pivots computed from the PREVIOUS day's H/L/C."""

    def __init__(self):
        self.day = None
        self.d_high = self.d_low = None
        self.d_close = None
        self.levels: dict[str, float] = {}

    def _finalize(self) -> None:
        if self.d_high is None:
            return
        p = (self.d_high + self.d_low + self.d_close) / 3.0
        self.levels = {
            "P": p,
            "R1": 2 * p - self.d_low, "S1": 2 * p - self.d_high,
            "R2": p + (self.d_high - self.d_low), "S2": p - (self.d_high - self.d_low),
        }

    def update(self, c: Candle) -> dict[str, float]:
        d = c.ts.date()
        if self.day is None:
            self.day, self.d_high, self.d_low, self.d_close = d, c.high, c.low, c.close
        elif d != self.day:
            self._finalize()                       # roll: today's pivots use yesterday's HLC
            self.day, self.d_high, self.d_low, self.d_close = d, c.high, c.low, c.close
        else:
            self.d_high = max(self.d_high, c.high)
            self.d_low = min(self.d_low, c.low)
            self.d_close = c.close
        return self.levels
