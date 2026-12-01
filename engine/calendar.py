"""Expiry calendar + lot-size history.

Both are date-dependent and both have bitten this project (the Quantman qty-30-vs-15
bug was lot size; entry/exit are pinned to expiry). Everything date-driven goes
through here.

VERIFY before trusting live-money numbers:
  * EXPIRY_RULES weekdays + their effective dates (NSE/BSE changed expiry days
    several times in 2024-2025).
  * HOLIDAYS: the embedded list is a STARTER for 2024 only. Drop a `holidays.txt`
    (one YYYY-MM-DD per line) next to this package to override/extend -- it's
    loaded automatically.
  * LOT_SIZE_HISTORY effective dates.
"""

from __future__ import annotations

import calendar as _cal
from bisect import bisect_right
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

# --- lot sizes (VERIFY effective dates) --------------------------------------
LOT_SIZE_HISTORY: dict[str, list[tuple[date, int]]] = {
    "NIFTY":     [(date(2020, 1, 1), 75), (date(2021, 1, 1), 50), (date(2024, 11, 20), 75)],
    "BANKNIFTY": [(date(2020, 1, 1), 25), (date(2023, 7, 1), 15), (date(2024, 11, 20), 30), (date(2025, 5, 1), 35)],
    "SENSEX":    [(date(2020, 1, 1), 10), (date(2024, 7, 15), 20)],
}


def lot_size(underlying: str, on: date) -> int:
    hist = LOT_SIZE_HISTORY.get(underlying.upper())
    if not hist:
        raise KeyError(f"No lot-size history for {underlying!r}")
    idx = bisect_right([d for d, _ in hist], on) - 1
    if idx < 0:
        raise ValueError(f"{on} predates lot-size history for {underlying}")
    return hist[idx][1]


# --- expiry weekday rules (0=Mon .. 6=Sun). VERIFY the effective-date schedule.
@dataclass(frozen=True)
class ExpiryRule:
    weekly_weekday: int      # weekday of weekly expiry
    monthly_weekday: int     # weekday of monthly expiry (last such weekday of month)


# (effective_date, rule). BANKNIFTY Wed-monthly EMPIRICALLY VERIFIED for Sep-2024
# via Dhan data (ATM premium -> ~0 on Wed 2024-09-25; rolled to Oct on the 26th).
# The 2023 switch date + 2025 rules still need verification against circulars.
EXPIRY_RULES: dict[str, list[tuple[date, ExpiryRule]]] = {
    "NIFTY":     [(date(2020, 1, 1), ExpiryRule(weekly_weekday=3, monthly_weekday=3))],   # Thu
    "BANKNIFTY": [(date(2020, 1, 1), ExpiryRule(weekly_weekday=3, monthly_weekday=3)),    # Thu
                  (date(2023, 9, 1), ExpiryRule(weekly_weekday=2, monthly_weekday=3)),    # weeklies Wed, monthly still Thu
                  (date(2024, 3, 1), ExpiryRule(weekly_weekday=2, monthly_weekday=2))],   # monthly Wed too (user CSV: 25JAN Thu, 29FEB Thu, 27MAR Wed)
    "SENSEX":    [(date(2020, 1, 1), ExpiryRule(weekly_weekday=4, monthly_weekday=4))],   # Fri
}


def _rule(symbol: str, on: date) -> ExpiryRule:
    hist = EXPIRY_RULES[symbol.upper()]
    idx = bisect_right([d for d, _ in hist], on) - 1
    return hist[max(idx, 0)][1]


# --- holidays (STARTER 2024 list; override via holidays.txt) ------------------
_STARTER_HOLIDAYS_2024 = {
    "2024-01-26", "2024-03-08", "2024-03-25", "2024-03-29", "2024-04-11",
    "2024-04-17", "2024-05-01", "2024-06-17", "2024-07-17", "2024-08-15",
    "2024-10-02", "2024-11-01", "2024-11-15", "2024-12-25",
}


def _load_holidays() -> set[date]:
    hs = {date.fromisoformat(s) for s in _STARTER_HOLIDAYS_2024}
    f = Path(__file__).with_name("holidays.txt")
    if f.exists():
        for line in f.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                hs.add(date.fromisoformat(line))
    return hs


HOLIDAYS: set[date] = _load_holidays()


def is_trading_day(d: date) -> bool:
    return d.weekday() < 5 and d not in HOLIDAYS


def previous_trading_day(d: date) -> date:
    d -= timedelta(days=1)
    while not is_trading_day(d):
        d -= timedelta(days=1)
    return d


def next_trading_day(d: date) -> date:
    d += timedelta(days=1)
    while not is_trading_day(d):
        d += timedelta(days=1)
    return d


def _last_weekday_of_month(year: int, month: int, weekday: int) -> date:
    last_dom = _cal.monthrange(year, month)[1]
    d = date(year, month, last_dom)
    while d.weekday() != weekday:
        d -= timedelta(days=1)
    return d


def _shift_for_holiday(d: date) -> date:
    return d if is_trading_day(d) else previous_trading_day(d)


def monthly_expiry(symbol: str, year: int, month: int) -> date:
    """Monthly expiry date (holiday-shifted)."""
    wd = _rule(symbol, date(year, month, 15)).monthly_weekday
    return _shift_for_holiday(_last_weekday_of_month(year, month, wd))


def weekly_expiry_on_or_after(symbol: str, ref: date) -> date:
    """Nearest weekly expiry >= ref (holiday-shifted)."""
    wd = _rule(symbol, ref).weekly_weekday
    d = ref + timedelta((wd - ref.weekday()) % 7)
    return _shift_for_holiday(d)


def expiry_on(symbol: str, ref: date, kind: str = "MONTH") -> date:
    """The governing expiry for `ref`: the next monthly/weekly expiry >= ref."""
    if kind.upper() == "WEEK":
        return weekly_expiry_on_or_after(symbol, ref)
    exp = monthly_expiry(symbol, ref.year, ref.month)
    if exp < ref:                                   # this month's expiry already passed
        y, m = (ref.year + (ref.month == 12)), (ref.month % 12 + 1)
        exp = monthly_expiry(symbol, y, m)
    return exp


def entry_day_after_monthly_expiry(symbol: str, ref: date) -> date:
    """First trading day AFTER the monthly expiry governing `ref` -- the monthly
    strangle's entry day."""
    exp = monthly_expiry(symbol, ref.year, ref.month)
    if exp < ref:
        y, m = (ref.year + (ref.month == 12)), (ref.month % 12 + 1)
        exp = monthly_expiry(symbol, y, m)
    return next_trading_day(exp)


def monthly_cycles(symbol: str, start: date, end: date) -> list[tuple[date, date]]:
    """List of (entry_day, expiry) monthly cycles overlapping [start, end].
    entry_day = first trading day after the PRIOR monthly expiry."""
    out: list[tuple[date, date]] = []
    y, m = start.year, start.month
    while date(y, m, 1) <= end:
        exp = monthly_expiry(symbol, y, m)
        entry = next_trading_day(monthly_expiry(symbol, y - (m == 1), (m - 2) % 12 + 1))
        if exp >= start:
            out.append((entry, exp))
        y, m = (y + (m == 12)), (m % 12 + 1)
    return out
