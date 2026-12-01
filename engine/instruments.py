"""Instrument model -- one abstraction for options, futures and equities.

Everything the portfolio trades is an Instrument. Its `segment()` decides which
cost schedule applies; its `key()` is how the feed prices it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional

OPTION, FUTURE, EQUITY = "OPTION", "FUTURE", "EQUITY"


@dataclass(frozen=True)
class Instrument:
    kind: str                       # OPTION | FUTURE | EQUITY
    symbol: str = ""                # underlying / ticker, e.g. 'NIFTY', 'RELIANCE'
    opt_type: str = ""              # 'CE' / 'PE'   (options only)
    strike: int = 0                 # options only
    expiry: Optional[date] = None   # options / futures
    product: str = "NRML"           # 'MIS' intraday | 'NRML' carry | 'CNC' delivery

    # --- pricing key (matches how MarketSnapshot stores quotes) --------------
    def key(self) -> str:
        if self.kind == OPTION:
            return f"OPT:{self.symbol}:{self.expiry}:{self.opt_type}:{self.strike}"
        if self.kind == FUTURE:
            return f"FUT:{self.symbol}:{self.expiry}"
        return f"EQ:{self.symbol}"

    # --- cost segment --------------------------------------------------------
    def segment(self) -> str:
        if self.kind == OPTION:
            return "OPT"
        if self.kind == FUTURE:
            return "FUT"
        return "EQ_INTRADAY" if self.product == "MIS" else "EQ_DELIVERY"

    def label(self) -> str:
        if self.kind == OPTION:
            return f"{self.symbol} {self.opt_type} {self.strike}"
        if self.kind == FUTURE:
            return f"{self.symbol} FUT"
        return self.symbol


# convenience builders
def option(symbol: str, opt_type: str, strike: int, expiry) -> Instrument:
    return Instrument(OPTION, symbol=symbol, opt_type=opt_type.upper(),
                      strike=int(strike), expiry=expiry)


def future(symbol: str, expiry=None) -> Instrument:
    return Instrument(FUTURE, symbol=symbol, expiry=expiry)


def equity(symbol: str, product: str = "MIS") -> Instrument:
    return Instrument(EQUITY, symbol=symbol, product=product)
