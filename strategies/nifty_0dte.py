"""NIFTY 0-DTE short strangle (Quantman screenshot A).

Spec:
  * Universe NIFTY; trade ONLY on expiry day (Days To Expire == 0).
  * Entry 09:19: sell 1 lot CE + 1 lot PE, each at the strike nearest ~Rs.100
    premium (snap.nearest_by_premium).
  * 50% StopLoss per leg (exit when premium >= 150% of entry). Legs independent.
  * Re-Entry 1 per leg (NON-directional -> 1 re-entry). On SL, that leg re-enters
    IMMEDIATELY by re-applying its rule (re-pick the strike nearest ~Rs.100 at
    that moment) -- not the same strike, no wait for the 09:19 gate.
  * Exit all at 15:20.

Only data required: intraday option minute premiums.
This rule set is SCREENSHOT-scoped; it does not apply to the monthly strangle.
"""

from __future__ import annotations

from engine import Context, Leg, MarketSnapshot, Strategy

SIDES = ("CE", "PE")


class Nifty0DTE(Strategy):
    name = "nifty_0dte"

    def __init__(self, target_premium: float = 100.0, sl_pct: float = 0.5,
                 max_reentries: int = 1, entry_hm: tuple[int, int] = (9, 19),
                 exit_hm: tuple[int, int] = (15, 20)):
        self.target_premium = target_premium
        self.sl_pct = sl_pct
        self.max_reentries = max_reentries
        self.entry_hm = entry_hm
        self.exit_hm = exit_hm
        self._reset_day(None)

    # --- per-day state (0-DTE runs one expiry day at a time) ------------------
    def _reset_day(self, day) -> None:
        self.day = day
        self.entered = False
        self.done = False
        self.legs: dict[str, Leg | None] = {"CE": None, "PE": None}
        self.entries_used = {"CE": 0, "PE": 0}   # counts the original + re-entries

    def _sell(self, ctx: Context, snap: MarketSnapshot, ot: str) -> None:
        strike = snap.nearest_by_premium(ot, self.target_premium)
        if strike is None:
            return
        leg = ctx.portfolio.enter(snap, ot, strike, "SELL", ctx.qty(1),
                                   tag=f"short_{ot.lower()}#{self.entries_used[ot]}")
        if leg is not None:
            self.legs[ot] = leg
            self.entries_used[ot] += 1

    # --- main loop ------------------------------------------------------------
    def on_bar(self, ctx: Context, snap: MarketSnapshot) -> None:
        if snap.ts.date() != self.day:
            self._reset_day(snap.ts.date())

        if snap.dte() != 0 or self.done:          # only trade on expiry day
            return

        hm = (snap.ts.hour, snap.ts.minute)

        # Hard exit for the day.
        if hm >= self.exit_hm:
            ctx.portfolio.exit_all(snap)
            self.legs = {"CE": None, "PE": None}
            self.done = True
            return

        # Entry (once), at/after 09:19.
        if not self.entered:
            if hm >= self.entry_hm:
                for ot in SIDES:
                    self._sell(ctx, snap, ot)
                self.entered = True
            return

        # Per-leg 50% stop, with one immediate re-entry.
        for ot in SIDES:
            leg = self.legs[ot]
            if leg is None or not leg.is_open:
                continue
            p = snap.price(leg.opt_type, leg.strike)
            if p is not None and p >= leg.entry_price * (1 + self.sl_pct):
                ctx.portfolio.exit(snap, leg)
                self.legs[ot] = None
                if self.entries_used[ot] <= self.max_reentries:   # budget: 1 original + N re-entries
                    self._sell(ctx, snap, ot)
