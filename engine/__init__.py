"""Data-source-agnostic backtesting engine (options / futures / equities).

Wire order:  CandleFeed -> Backtester(strategy, Context(Portfolio, CostModel)) -> Result
Feeds: MockFeed (free) | CachedFeed (replay a saved pull) | DhanFeed (live, needs sub).
"""

from . import calendar, indicators, instruments
from .backtest import Backtester, Result
from .cache import CachedFeed, save_snapshots
from .costs import Charge, CostModel
from .feed import CandleFeed, MarketSnapshot, MockFeed
from .instruments import EQUITY, FUTURE, OPTION, Instrument
from .portfolio import Leg, Portfolio
from .report import MultiCycleResult, run_cycles
from .strategy import Context, Strategy

__all__ = [
    "Backtester", "Result", "Charge", "CostModel", "CandleFeed", "MarketSnapshot",
    "MockFeed", "CachedFeed", "save_snapshots", "Instrument", "OPTION", "FUTURE",
    "EQUITY", "Leg", "Portfolio", "Context", "Strategy", "MultiCycleResult",
    "run_cycles", "calendar", "indicators", "instruments",
]

# DhanFeed / DhanClient live in engine.dhan (import requests); import lazily to
# keep the core import-light:  from engine.dhan import DhanFeed
