"""Strategy registry. Add real strategies here as they're implemented."""

from .demo_equity import DemoEquity
from .demo_futures import DemoFutures
from .demo_strangle import DemoStrangle
from .monthly_strangle import MonthlyStrangle
from .nifty_0dte import Nifty0DTE
from .sensex_premium import SensexPremium

REGISTRY = {
    "demo": DemoStrangle,
    "demo_futures": DemoFutures,
    "demo_equity": DemoEquity,
    "monthly_strangle": MonthlyStrangle,
    "nifty_0dte": Nifty0DTE,
    "sensex_premium": SensexPremium,
}

__all__ = ["REGISTRY", "DemoStrangle", "DemoFutures", "DemoEquity",
           "MonthlyStrangle", "Nifty0DTE", "SensexPremium"]
