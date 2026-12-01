"""STUB -- SENSEX premium-technical strategy (Quantman screenshot B).

Spec (INCOMPLETE -- screenshot was cut off):
  * Universe BFO:SENSEX. Basket = Buy ATM CE (1 lot), built 09:18; indicators
    (VWAP, SuperTrend 10x2, Pivot Points, RSI14, Previous Candle) computed on
    that CE's COMBINED PREMIUM 5-min series.
  * Case 1 entry: premium below VWAP AND below SuperTrend AND below Pivot S1
    AND RSI < 45 AND below previous candle's low.

MISSING (need from you before coding):
  * What is actually traded on entry (buy the ATM CE? sell? one leg or two?).
  * Exit rules, per-leg SL/target.
  * DTE / time-window filter; any hard square-off time.
  * Whether there is a Case 2 (mirror on the PE side).

RE-ENTRY: directional strategy => max 3 re-entries (re-apply original selection
rule on SL). Only data required: intraday option minute premiums.

This one also needs 5-min indicator plumbing (VWAP/SuperTrend/Pivots/RSI on the
premium series) -- a small indicators module to add alongside the engine.
"""

from __future__ import annotations

from engine import Context, MarketSnapshot, Strategy


class SensexPremium(Strategy):
    name = "sensex_premium"

    def on_bar(self, ctx: Context, snap: MarketSnapshot) -> None:
        raise NotImplementedError("Spec incomplete -- see module docstring.")
