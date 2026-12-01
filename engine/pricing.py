"""Minimal Black-Scholes option pricing.

Used two ways:
  1. by MockFeed, to synthesise a full option chain for offline testing;
  2. later, as the FALLBACK price when Dhan's ATM+/-10 window can't serve a
     deep-ITM held leg (see tail_coverage_probe.py).
Deliberately dependency-free (pure math) so it never fights the numpy/pyarrow
version mess.
"""

from __future__ import annotations

import math


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def bs_price(spot: float, strike: float, t_years: float, rate: float,
             sigma: float, opt_type: str) -> float:
    """Black-Scholes premium. opt_type is 'CE' or 'PE'.

    Falls back to intrinsic value at/after expiry or with non-positive vol.
    """
    opt_type = opt_type.upper()
    if t_years <= 0 or sigma <= 0:
        return max(spot - strike, 0.0) if opt_type == "CE" else max(strike - spot, 0.0)
    d1 = (math.log(spot / strike) + (rate + 0.5 * sigma ** 2) * t_years) / (sigma * math.sqrt(t_years))
    d2 = d1 - sigma * math.sqrt(t_years)
    if opt_type == "CE":
        return spot * _norm_cdf(d1) - strike * math.exp(-rate * t_years) * _norm_cdf(d2)
    return strike * math.exp(-rate * t_years) * _norm_cdf(-d2) - spot * _norm_cdf(-d1)


def implied_vol(price: float, spot: float, strike: float, t_years: float,
                rate: float = 0.065, opt_type: str = "CE") -> float | None:
    """Invert bs_price by bisection. Returns None if the premium is at/below
    intrinsic or already expired (no vol information)."""
    if t_years <= 0 or price <= 0:
        return None
    intrinsic = max(spot - strike, 0.0) if opt_type.upper() == "CE" else max(strike - spot, 0.0)
    if price <= intrinsic + 1e-9:
        return None
    lo, hi = 0.01, 3.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if bs_price(spot, strike, t_years, rate, mid, opt_type) < price:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2
