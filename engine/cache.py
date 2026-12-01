"""On-disk snapshot cache -- pull once, backtest offline forever.

Fetching from Dhan costs API calls and needs connectivity; backtesting doesn't.
So any feed can be dumped to a gzipped JSON-lines file and replayed with
CachedFeed -- travel-proof, deterministic, and free to iterate on.

Pure stdlib (no pandas) so it matches the rest of the engine.
"""

from __future__ import annotations

import gzip
import json
from datetime import date, datetime
from pathlib import Path
from typing import Iterable, Iterator

from .feed import CandleFeed, MarketSnapshot


def save_snapshots(snaps: Iterable[MarketSnapshot], path: str | Path) -> int:
    """Write snapshots to `path` (gzipped JSON lines). Returns count written."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        for s in snaps:
            fh.write(json.dumps({
                "ts": s.ts.isoformat(),
                "symbol": s.symbol,
                "spot": s.spot,
                "expiry": s.expiry.isoformat(),
                "chain": [[ot, k, p] for (ot, k), p in s.chain.items()],
                "future": s.future,
                "equities": s.equities,
                "atm_iv": s.atm_iv,
                "rate": s.rate,
            }) + "\n")
            n += 1
    return n


class CachedFeed(CandleFeed):
    """Replay snapshots previously written by save_snapshots."""

    def __init__(self, path: str | Path):
        self.path = Path(path)

    def __iter__(self) -> Iterator[MarketSnapshot]:
        with gzip.open(self.path, "rt", encoding="utf-8") as fh:
            for line in fh:
                d = json.loads(line)
                yield MarketSnapshot(
                    ts=datetime.fromisoformat(d["ts"]),
                    symbol=d["symbol"],
                    spot=d["spot"],
                    expiry=date.fromisoformat(d["expiry"]),
                    chain={(ot, int(k)): p for ot, k, p in d["chain"]},
                    future=d["future"],
                    equities=d.get("equities", {}),
                    atm_iv=d.get("atm_iv"),
                    rate=d.get("rate", 0.065),
                )
