"""Strategy interface.

A strategy sees one MarketSnapshot per minute and acts through the Portfolio on
the Context. Keep strategy state on the instance; keep execution in the Portfolio.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from .feed import MarketSnapshot
from .portfolio import Portfolio


@dataclass
class Context:
    portfolio: Portfolio
    lot_size: int = 75           # NIFTY default; set per underlying (see calendar.lot_size)
    params: dict[str, Any] = field(default_factory=dict)

    def qty(self, lots: int) -> int:
        return lots * self.lot_size


class Strategy(ABC):
    """Override on_bar; on_start/on_end are optional lifecycle hooks."""

    name: str = "strategy"

    def on_start(self, ctx: Context) -> None:
        ...

    @abstractmethod
    def on_bar(self, ctx: Context, snap: MarketSnapshot) -> None:
        ...

    def on_end(self, ctx: Context, snap: MarketSnapshot) -> None:
        ...
