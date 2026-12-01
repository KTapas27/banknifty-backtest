"""Demo EQUITY strategy -- proves the engine trades cash stocks.

Buys the demo stock on the first bar (intraday, MIS) and holds; the backtester
squares it off at the end. Illustrative only -- shows equity cost segment + P&L.
"""

from __future__ import annotations

from engine import Context, MarketSnapshot, Strategy


class DemoEquity(Strategy):
    name = "demo_equity"

    def __init__(self, symbol: str = "DEMOEQ", shares: int = 100, product: str = "MIS"):
        self.symbol = symbol
        self.shares = shares
        self.product = product
        self.done = False

    def on_bar(self, ctx: Context, snap: MarketSnapshot) -> None:
        if not self.done and self.symbol in snap.equities:
            ctx.portfolio.enter_equity(snap, self.symbol, "BUY", self.shares,
                                       product=self.product, tag="eq_long")
            self.done = True
