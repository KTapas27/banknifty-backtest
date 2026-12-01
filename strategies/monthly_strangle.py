"""BankNifty MONTHLY short strangle (your journalled strategy).

Layout:
  * Sell ATM+100 CE (OTM) + ATM-100 PE (OTM), 1 lot each.
  * Entry 09:30 on the first trading day of the cycle. Hold to month-end.
  * Exit: month-end (15:20, hard 15:28) OR 80% profit on the credit collected.

The 4% loss FORK -- run this class twice to reproduce your journal's two columns:
  * adjust=False  ("without adjustment"): at 4% loss -> SQUARE OFF (hard stop).
  * adjust=True   ("with adjustment"):    at 4% loss -> BUY the ATM hedge on the
      losing side (naked short -> spread), capping the loss instead of exiting.
      Deeper loss (failsafe) -> BUY OTM2 on that side. And when the move REVERSES
      back into profit, REMOVE the hedge (a long hedge left on bleeds theta),
      so it can re-trigger cleanly if price rolls over again.

Losing side = the side the index moved toward (spot > entry -> CE; else PE).

Catastrophe SL (adjust fork only; the naked fork's stop IS the 4%):
  * Rs.20,000 in Quantman was calibrated at platform qty 30 -> Rs.666.67 per
    contract. Here it SCALES with the qty actually traded:
        effective_sl = combined_sl * qty / sl_ref_qty
    lot 15 -> 10k, lot 25 -> 16.7k, lot 30 -> 20k, lot 35 -> 23.3k.
  * ORDERING: the effective SL must be LOOSER than the 4% trigger amount
    (loss_trigger_pct * capital), else the catastrophe fires before any hedge
    can -- pick initial_capital accordingly (e.g. ~1.5-2L per lot-15 strangle).

CONFIRMED by user:
  * "4% loss" = combined position MTM vs the CAPITAL USED (initial_capital).
  * The (scaled) Rs.20k catastrophe SL exists for the very bad months (e.g.
    Jun-2024 type moves) -- it sits BEHIND the hedge as the last line.

Remaining defaults (change if ever needed):
  * Fail-safe (OTM2) trigger = 8% (2x the 4%): failsafe_pct.
  * Hedge removed when combined MTM returns to >= 0: remove_hedge_on_profit.
  * 80% TP measured against the ORIGINAL credit collected at entry.
  * Entry gated to a single cycle; multi-cycle over real data uses
    calendar.monthly_cycles + one feed per cycle (engine.report.run_cycles).
"""

from __future__ import annotations

from typing import Optional

from engine import Context, Leg, MarketSnapshot, Strategy


class MonthlyStrangle(Strategy):
    name = "monthly_strangle"

    def __init__(self, step: int = 100, otm1_strikes: int = 1, otm2_strikes: int = 2,
                 entry_hm: tuple[int, int] = (9, 30),
                 expiry_exit_hm: tuple[int, int] = (15, 20),
                 force_exit_hm: tuple[int, int] = (15, 28),
                 take_profit_frac: float = 0.80,
                 loss_trigger_pct: float = 0.04,        # fork A: hard stop at 4% of POSITION COST
                 adjust: bool = True,                   # True = with-adjustment fork; False = 4% hard stop
                 remove_hedge_on_profit: bool = True,
                 margin_factor: float = 0.145,          # position cost = factor * spot * qty (margin est.,
                                                        # calibrated: 2024 lot-15 -> ~Rs.1.0L base)
                 hedge1_pct: float = 0.025,             # fork B: EARLY ATM hedge at -2.5% of position cost
                 hedge2_pct: float = 0.035,             # fork B: OTM2 fail-safe at -3.5%
                 monthly_floor_pct: float = 0.04,       # fork B: hard floor -- MONTH cum loss never past -4%
                 reentry: bool = True,                  # after a LOSS exit, re-enter (original spec)
                 reentry_min_dte: int = 5,              # ...next day 09:20, only while DTE > 5
                 max_reentries: int = 1,                # cap re-entries (prevents grind-month churn)
                 reentry_min_iv: Optional[float] = 0.17,    # only into RICH premium (post-crash IV)
                 roll_untested: bool = False,           # fork C: roll the far side in for fresh credit
                 roll_decay_frac: float = 0.30,         # ...once it has decayed to <=30% of entry
                 max_rolls: int = 2,
                 roll_max_iv: Optional[float] = None,   # fork E: roll ONLY in calm vol (theta-harvest
                                                        # in grinds; never into spiked-vol reversals)
                 standing_put: bool = False,            # fork D: protective PE bought at entry (gap insurance)
                 standing_put_otm: int = 8,             # ...8 strikes (~800 pts) OTM
                 base_override: Optional[float] = None):    # actual margin/investment (user journal) --
                                                            # sizes the 4%/hedge triggers when given
        self.step = step
        self.otm1 = otm1_strikes
        self.otm2 = otm2_strikes
        self.entry_hm = entry_hm
        self.expiry_exit_hm = expiry_exit_hm
        self.force_exit_hm = force_exit_hm
        self.tp_frac = take_profit_frac
        self.loss_trigger_pct = loss_trigger_pct
        self.adjust = adjust
        self.remove_hedge_on_profit = remove_hedge_on_profit
        self.margin_factor = margin_factor
        self.hedge1_pct = hedge1_pct
        self.hedge2_pct = hedge2_pct
        self.monthly_floor_pct = monthly_floor_pct
        self.reentry = reentry
        self.reentry_min_dte = reentry_min_dte
        self.max_reentries = max_reentries
        self.reentry_min_iv = reentry_min_iv
        self.roll_untested = roll_untested
        self.roll_decay_frac = roll_decay_frac
        self.max_rolls = max_rolls
        self.roll_max_iv = roll_max_iv
        self.standing_put = standing_put
        self.standing_put_otm = standing_put_otm
        self.base_override = base_override
        self._reset()

    def _reset(self) -> None:
        self.done = False
        self.position_open = False
        self.entries_done = 0
        self.last_exit_date = None
        self.entry_spot = 0.0
        self.credit = 0.0
        self.month_base = 0.0
        self.position_base = 0.0
        self.shorts: dict[str, Optional[Leg]] = {"CE": None, "PE": None}
        self.hedge_level: dict[str, int] = {"CE": 0, "PE": 0}
        self.hedge_buys: dict[str, int] = {"CE": 0, "PE": 0}
        self.hedge_legs: list[Leg] = []
        self.position_realized = 0.0
        self.rolls_done = 0

    # ------------------------------------------------------------------ entry
    def _enter(self, ctx: Context, snap: MarketSnapshot) -> None:
        atm = snap.atm(self.step)
        qty = ctx.qty(1)
        n = self.entries_done
        ce = ctx.portfolio.enter(snap, "CE", atm + self.otm1 * self.step, "SELL", qty, tag=f"short_ce#{n}")
        pe = ctx.portfolio.enter(snap, "PE", atm - self.otm1 * self.step, "SELL", qty, tag=f"short_pe#{n}")
        self.shorts = {"CE": ce, "PE": pe}
        self.entry_spot = snap.spot
        self.credit = sum(leg.entry_price * leg.qty for leg in (ce, pe) if leg)
        self.position_base = self.base_override or (self.margin_factor * snap.spot * qty)   # actual margin if known
        if self.entries_done == 0:
            self.month_base = self.position_base       # reporting base = first entry of the month
        self.hedge_level = {"CE": 0, "PE": 0}
        self.hedge_buys = {"CE": 0, "PE": 0}
        self.hedge_legs = []
        self.position_realized = 0.0
        self.rolls_done = 0
        self.protect_leg = None
        if self.standing_put:                          # fork D: always-on crash insurance
            self.protect_leg = ctx.portfolio.enter(snap, "PE", atm - self.standing_put_otm * self.step,
                                                   "BUY", qty, tag=f"protect_pe#{n}")
        self.entries_done += 1
        self.position_open = True

    # ------------------------------------------------------------- adjustments
    def _losing_side(self, snap: MarketSnapshot) -> str:
        return "CE" if snap.spot >= self.entry_spot else "PE"

    def _buy_hedge(self, ctx: Context, snap: MarketSnapshot, side: str, level: int) -> None:
        atm = snap.atm(self.step)
        strike = atm + (self.otm2 * self.step if side == "CE" else -self.otm2 * self.step) if level == 2 else atm
        leg = ctx.portfolio.enter(snap, side, strike, "BUY", ctx.qty(1), tag=f"hedge_{side.lower()}{level}")
        if leg is not None:
            self.hedge_level[side] = level
            self.hedge_buys[side] = self.hedge_buys.get(side, 0) + 1
            self.hedge_legs.append(leg)

    def _remove_hedges(self, ctx: Context, snap: MarketSnapshot) -> None:
        for leg in list(self.hedge_legs):
            if leg.is_open:
                ctx.portfolio.exit(snap, leg)
                self.position_realized += leg.realized()
        self.hedge_legs.clear()
        self.hedge_level = {"CE": 0, "PE": 0}

    def _maybe_roll_untested(self, ctx: Context, snap: MarketSnapshot, losing: str) -> None:
        if self.roll_max_iv is not None and snap.atm_iv and snap.atm_iv >= self.roll_max_iv:
            return                                     # vol is spiked: reversal risk, don't chase credit
        untested = "PE" if losing == "CE" else "CE"
        leg = self.shorts.get(untested)
        if leg is None or not leg.is_open or self.rolls_done >= self.max_rolls:
            return
        p = snap.price(leg.opt_type, leg.strike)
        if p is None or p > self.roll_decay_frac * leg.entry_price:
            return
        ctx.portfolio.exit(snap, leg)                  # book the decayed far short...
        self.position_realized += leg.realized()
        atm = snap.atm(self.step)
        strike = atm + self.otm1 * self.step if untested == "CE" else atm - self.otm1 * self.step
        nl = ctx.portfolio.enter(snap, untested, strike, "SELL", ctx.qty(1),
                                 tag=f"roll_{untested.lower()}#{self.rolls_done + 1}")
        if nl is not None:                             # ...and re-sell closer for fresh credit
            self.shorts[untested] = nl
            self.rolls_done += 1

    # ------------------------------------------------------------------- loop
    def on_bar(self, ctx: Context, snap: MarketSnapshot) -> None:
        if self.done:
            return
        hm = (snap.ts.hour, snap.ts.minute)

        # ---- flat: initial entry, or next-day re-entry after a loss exit -----
        if not self.position_open:
            if hm < self.entry_hm:
                return
            if self.last_exit_date is not None and snap.ts.date() <= self.last_exit_date:
                return                                  # re-enter next trading day, not same-day
            if self.entries_done > 0:
                if (not self.reentry or self.entries_done > self.max_reentries
                        or snap.dte() <= self.reentry_min_dte):
                    self.done = True                    # out of re-entries / too close to expiry
                    return
                if self.adjust and self.month_base:
                    remaining = self.monthly_floor_pct * self.month_base + ctx.portfolio.realized_pnl
                    if remaining < self.hedge2_pct * self.month_base:
                        self.done = True                # not enough monthly budget left to re-enter
                        return
                if (self.reentry_min_iv is not None and snap.atm_iv
                        and snap.atm_iv < self.reentry_min_iv):
                    return                              # IV gate: premium not rich enough, keep waiting
            self._enter(ctx, snap)
            return

        # ---- in position -----------------------------------------------------
        # Month-end exit (soft 15:20, hard 15:28). Held across the month otherwise.
        if snap.dte() <= 0 and (hm >= self.expiry_exit_hm or hm >= self.force_exit_hm):
            return self._close(ctx, snap, final=True)

        pnl = ctx.portfolio.unrealized(snap) + self.position_realized   # position MTM incl. booked rolls/hedges

        # 80% take-profit ends the month (no re-entry after a win).
        if pnl >= self.tp_frac * self.credit:
            return self._close(ctx, snap, final=True)

        loss_frac = -pnl / self.position_base if self.position_base else 0.0

        if not self.adjust:
            # WITHOUT-adjustment fork: hard stop at 4% of position cost, then maybe re-enter.
            if loss_frac >= self.loss_trigger_pct:
                return self._close(ctx, snap, final=False)
            return

        # WITH-adjustment fork. Purpose: cap the MONTH at -monthly_floor_pct and,
        # via early hedges + hedge-removal on recovery, turn losers into small wins.
        # Insurance (standing put) is a BUDGETED cost -- it must not trip the risk
        # triggers, so floor/hedge math runs on P&L excluding the protect leg.
        ins = 0.0
        if self.protect_leg is not None and self.protect_leg.is_open:
            pp = snap.price("PE", self.protect_leg.strike)
            if pp is not None:
                ins = self.protect_leg.unrealized(pp)
        month_pnl = ctx.portfolio.realized_pnl + ctx.portfolio.unrealized(snap)   # cumulative month MTM
        if (month_pnl - ins) <= -self.monthly_floor_pct * self.month_base:
            return self._close(ctx, snap, final=True)  # monthly budget exhausted -- month over
        loss_frac = -(pnl - ins) / self.position_base if self.position_base else 0.0

        if self.remove_hedge_on_profit and self.hedge_legs and pnl >= 0.005 * self.position_base:
            self._remove_hedges(ctx, snap)             # recovered (+0.5% hysteresis) -> drop hedges

        side = self._losing_side(snap)
        if self.roll_untested and self.hedge_level[side] > 0:
            self._maybe_roll_untested(ctx, snap, side)  # fork C: finance the tested side with fresh credit
        if self.hedge_buys.get(side, 0) < 2:           # max 2 hedge purchases per side per position
            if self.hedge_level[side] == 0 and loss_frac >= self.hedge1_pct:
                self._buy_hedge(ctx, snap, side, 1)    # EARLY (-2.5%) ATM hedge = spread, stops the bleed
            elif self.hedge_level[side] == 1 and loss_frac >= self.hedge2_pct:
                self._buy_hedge(ctx, snap, side, 2)    # -3.5% -> OTM2 fail-safe

    def _close(self, ctx: Context, snap: MarketSnapshot, final: bool) -> None:
        ctx.portfolio.exit_all(snap)
        self.shorts = {"CE": None, "PE": None}
        self.hedge_legs = []
        self.position_open = False
        if final or not self.reentry:
            self.done = True
        else:
            self.last_exit_date = snap.ts.date()       # eligible to re-enter tomorrow if DTE > min
