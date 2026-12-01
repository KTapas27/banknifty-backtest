"""Date-aware transaction costs for ALL segments (equity/futures/options).

Rates come from the Zerodha charges table. Encoded as easily-editable constants
because several change over time (esp. options STT) and by exchange. VERIFY the
starred values against the current table before trusting live-money numbers.

Segments: EQ_DELIVERY, EQ_INTRADAY, FUT, OPT.
Turnover = price * qty (notional for eq/fut; premium for options).
GST = 18% of (brokerage + txn + sebi).  SEBI = Rs.10 / crore.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

SEBI_RATE = 10.0 / 1e7  # Rs.10 per crore

# Options STT (sell side, on premium) changed over 2022-2026. (start_incl, rate)
_OPT_STT_SELL = [
    (date(2020, 1, 1), 0.000500),   # 0.0500%
    (date(2023, 4, 1), 0.000625),   # 0.0625%
    (date(2024, 10, 1), 0.001000),  # 0.1000%  (*) verify exact effective date
]


@dataclass
class SegmentRates:
    brokerage: str          # 'zero' | 'cap20' (min(20, 0.03%)) | 'flat20'
    stt_buy: float
    stt_sell: float         # for OPT, None -> use date schedule
    txn: float              # exchange txn on turnover
    stamp_buy: float


# (*) NSE values; BSE/SENSEX differ -- pass exchange='BSE' to adjust txn.
_SEGMENTS: dict[str, SegmentRates] = {
    "EQ_DELIVERY": SegmentRates("zero",   0.001,  0.001,   0.0000307, 0.00015),
    "EQ_INTRADAY": SegmentRates("cap20",  0.0,    0.00025, 0.0000307, 0.00003),
    "FUT":         SegmentRates("cap20",  0.0,    0.0002,  0.0000173, 0.00002),
    "OPT":         SegmentRates("flat20", 0.0,    None,    0.0003503, 0.00003),  # type: ignore[arg-type]
}

_TXN_BSE = {"OPT": 0.000325, "EQ_DELIVERY": 0.0000375, "EQ_INTRADAY": 0.0000375, "FUT": 0.0}


@dataclass
class Charge:
    brokerage: float
    stt: float
    txn: float
    sebi: float
    stamp: float
    gst: float

    @property
    def total(self) -> float:
        return self.brokerage + self.stt + self.txn + self.sebi + self.stamp + self.gst


def _opt_stt_sell(d: date) -> float:
    rate = _OPT_STT_SELL[0][1]
    for start, r in _OPT_STT_SELL:
        if d >= start:
            rate = r
    return rate


class CostModel:
    def __init__(self, brokerage_flat: float = 20.0, exchange: str = "NSE"):
        self.brokerage_flat = brokerage_flat
        self.exchange = exchange

    def _brokerage(self, kind: str, turnover: float) -> float:
        if not turnover:
            return 0.0
        if kind == "zero":
            return 0.0
        if kind == "flat20":
            return self.brokerage_flat
        return min(self.brokerage_flat, 0.0003 * turnover)  # cap20

    def charges(self, segment: str, side: str, turnover: float, when: datetime) -> Charge:
        r = _SEGMENTS[segment]
        side = side.upper()
        d = when.date()
        brokerage = self._brokerage(r.brokerage, turnover)
        if segment == "OPT":
            stt = (_opt_stt_sell(d) if side == "SELL" else 0.0) * turnover
        else:
            stt = (r.stt_sell if side == "SELL" else r.stt_buy) * turnover
        txn_rate = _TXN_BSE.get(segment, r.txn) if self.exchange == "BSE" else r.txn
        txn = txn_rate * turnover
        sebi = SEBI_RATE * turnover
        stamp = r.stamp_buy * turnover if side == "BUY" else 0.0
        gst = 0.18 * (brokerage + txn + sebi)
        return Charge(*(round(x, 4) for x in (brokerage, stt, txn, sebi, stamp, gst)))

    # kept for readability where the caller already knows it's an option
    def option_charges(self, side: str, premium_value: float, when: datetime) -> Charge:
        return self.charges("OPT", side, premium_value, when)
