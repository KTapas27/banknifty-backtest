"""Demo strategy -- ONLY to prove the engine runs end to end in mock mode.

Not one of your real strategies. It sells a simple ATM+/-1 strangle at the first
bar after 09:20 on the first day, applies a naive 50%-per-leg stop, and exits at
15:20. Delete once the real strategies land.
"""

from __future__ import annotations

from engine import Context, MarketSnapshot, Strategy


class DemoStrangle(Strategy):
    name = "demo_strangle"

    def __init__(self, step: int = 100, sl_pct: float = 0.5):
        self.step = step
        self.sl_pct = sl_pct
        self.entered = False

    def _hhmm(self, snap: MarketSnapshot) -> tuple[int, int]:
        return snap.ts.hour, snap.ts.minute

    def on_bar(self, ctx: Context, snap: MarketSnapshot) -> None:
        h, m = self._hhmm(snap)

        # Entry: first bar at/after 09:20, once.
        if not self.entered and (h, m) >= (9, 20):
            atm = snap.atm(self.step)
            ctx.portfolio.enter(snap, "CE", atm + self.step, "SELL", ctx.qty(1), tag="short_ce")
            ctx.portfolio.enter(snap, "PE", atm - self.step, "SELL", ctx.qty(1), tag="short_pe")
            self.entered = True
            return

        # Per-leg 50% stop: buy back if premium rose to 150% of entry.
        for leg in list(ctx.portfolio.open_legs):
            p = snap.price(leg.opt_type, leg.strike)
            if p is not None and p >= leg.entry_price * (1 + self.sl_pct):
                ctx.portfolio.exit(snap, leg)

        # Hard exit at 15:20.
        if (h, m) >= (15, 20):
            ctx.portfolio.exit_all(snap)
