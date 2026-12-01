"""Demo FUTURES strategy -- proves the engine trades futures.

EMA(9/21) crossover on 5-min future candles: go long on golden cross, flat on
death cross. Illustrative only.
"""

from __future__ import annotations

from engine import Context, MarketSnapshot, Strategy
from engine.indicators import EMA, CandleAggregator


class DemoFutures(Strategy):
    name = "demo_futures"

    def __init__(self, lots: int = 1, fast: int = 9, slow: int = 21):
        self.lots = lots
        self.agg = CandleAggregator(minutes=5)
        self.fast = EMA(fast)
        self.slow = EMA(slow)
        self.prev_diff = None
        self.long_leg = None

    def on_bar(self, ctx: Context, snap: MarketSnapshot) -> None:
        if snap.future is None:
            return
        candle = self.agg.update(snap.ts, snap.future)
        if candle is None:
            return                                  # only act on completed 5-min candles
        f = self.fast.update(candle.close)
        s = self.slow.update(candle.close)
        if self.slow.value is None:
            return
        diff = f - s
        if self.prev_diff is not None:
            crossed_up = self.prev_diff <= 0 < diff
            crossed_dn = self.prev_diff >= 0 > diff
            if crossed_up and self.long_leg is None:
                self.long_leg = ctx.portfolio.enter_future(snap, "BUY", ctx.qty(self.lots), tag="fut_long")
            elif crossed_dn and self.long_leg is not None:
                ctx.portfolio.exit(snap, self.long_leg)
                self.long_leg = None
        self.prev_diff = diff
