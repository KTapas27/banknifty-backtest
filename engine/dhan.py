"""Dhan data bridge: low-level client + DhanFeed.

Written against the documented v2 shapes:
  * options : POST /v2/charts/rollingoption  (expired options, minute, ATM+/-10)
  * intraday: POST /v2/charts/intraday        (spot/futures/equity minute)

UNTESTED until the Data API sub is live -- on first contact, verify:
  * DHAN_SECURITY_ID for each underlying (doc example uses 13 = NIFTY),
  * expiry_code semantics, timestamp timezone, and the response field names.
The recommended flow is fetch-once -> cache to disk -> replay with CachedFeed
(see fetch_data.py); DhanFeed itself is iterated once by the fetcher.
"""

from __future__ import annotations

import os
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Iterator, Optional
from zoneinfo import ZoneInfo

import requests

from .feed import MAX_ABS_LOG_MONEYNESS, CandleFeed, MarketSnapshot

IST = ZoneInfo("Asia/Kolkata")
_ROLLING = "https://api.dhan.co/v2/charts/rollingoption"
_INTRADAY = "https://api.dhan.co/v2/charts/intraday"

# (*) VERIFY every id against Dhan's instrument list.
DHAN_SECURITY_ID = {"NIFTY": 13, "BANKNIFTY": 25, "SENSEX": 51}


def load_token() -> str:
    """Token from DHAN_ACCESS_TOKEN env or a local .env (same as the probe)."""
    if not os.getenv("DHAN_ACCESS_TOKEN"):
        for base in (Path.cwd(), Path(__file__).resolve().parent.parent):
            env = base / ".env"
            if env.exists():
                for line in env.read_text().splitlines():
                    if line.strip().startswith("DHAN_ACCESS_TOKEN="):
                        os.environ.setdefault("DHAN_ACCESS_TOKEN", line.split("=", 1)[1].strip().strip('"'))
    tok = os.getenv("DHAN_ACCESS_TOKEN")
    if not tok:
        raise RuntimeError("Set DHAN_ACCESS_TOKEN (env or .env).")
    return tok


def _chunks(from_date: str, to_date: str, max_days: int = 30) -> list[tuple[str, str]]:
    a, b = date.fromisoformat(from_date), date.fromisoformat(to_date)
    out, cur = [], a
    while cur < b:
        nxt = min(cur + timedelta(days=max_days), b)
        out.append((cur.isoformat(), nxt.isoformat()))
        cur = nxt
    return out


class DhanClient:
    def __init__(self, token: Optional[str] = None):
        self.token = token or load_token()

    def _post(self, url: str, body: dict, retries: int = 4) -> dict:
        headers = {"Accept": "application/json", "Content-Type": "application/json",
                   "access-token": self.token}
        last_err = None
        for attempt in range(retries):
            try:
                r = requests.post(url, headers=headers, json=body, timeout=60)
            except (requests.exceptions.ConnectionError,
                    requests.exceptions.ChunkedEncodingError,
                    requests.exceptions.Timeout) as e:
                last_err = e                            # transient network drop -> back off, retry
                time.sleep(2 ** attempt)
                continue
            if r.status_code in (500, 502, 503, 504, 429):
                last_err = RuntimeError(f"Dhan {r.status_code}")
                time.sleep(2 ** attempt)
                continue
            if r.status_code != 200:
                if "DH-902" in r.text or "Data APIs" in r.text:
                    raise RuntimeError("Dhan Data API not subscribed (Rs.499/mo). Subscribe, then retry.")
                raise RuntimeError(f"Dhan error {r.status_code}: {r.text[:300]}")
            time.sleep(0.15)                            # be gentle in bulk pulls
            return r.json()
        raise RuntimeError(f"Dhan request failed after {retries} retries: {last_err}")

    def rolling_option(self, security_id: int, expiry_flag: str, expiry_code: int,
                       strike: str, opt_type: str, from_date: str, to_date: str,
                       interval: str = "1") -> dict:
        """One strike-offset series ('ATM', 'ATM+3', 'ATM-10') for CALL/PUT.
        Returns the flat 'ce' or 'pe' block (parallel arrays incl. strike/spot/iv)."""
        body = {"exchangeSegment": "NSE_FNO", "interval": interval, "securityId": security_id,
                "instrument": "OPTIDX", "expiryFlag": expiry_flag, "expiryCode": expiry_code,
                "strike": strike, "drvOptionType": opt_type.upper(),
                "requiredData": ["open", "high", "low", "close", "volume", "iv", "oi", "spot", "strike"],
                "fromDate": from_date, "toDate": to_date}
        data = self._post(_ROLLING, body).get("data", {})
        return data.get("ce" if opt_type.upper() == "CALL" else "pe") or {}

    def intraday(self, security_id: int, exchange_segment: str, instrument: str,
                 from_date: str, to_date: str, interval: str = "1", oi: bool = False) -> dict:
        body = {"securityId": str(security_id), "exchangeSegment": exchange_segment,
                "instrument": instrument, "interval": interval, "oi": oi,
                "fromDate": from_date, "toDate": to_date}
        return self._post(_INTRADAY, body)


class DhanFeed(CandleFeed):
    """Assemble per-minute MarketSnapshots (ATM+/-window chain) for one cycle.

    Out-of-window held strikes are priced by MarketSnapshot's BS fallback, driven
    by the per-minute ATM IV we capture here.
    """

    def __init__(self, symbol: str, expiry: date, expiry_code: int, from_date: str,
                 to_date: str, *, expiry_flag: str = "MONTH", step: int = 100,
                 window: int = 10, client: Optional[DhanClient] = None):
        self.symbol = symbol.upper()
        self.expiry = expiry
        self.expiry_code = expiry_code
        self.from_date = from_date
        self.to_date = to_date
        self.expiry_flag = expiry_flag
        self.step = step
        self.window = window
        self.client = client or DhanClient()
        self._snaps: Optional[list[MarketSnapshot]] = None

    def _offset_labels(self) -> list[str]:
        labs = ["ATM"]
        for i in range(1, self.window + 1):
            labs += [f"ATM+{i}", f"ATM-{i}"]
        return labs

    def _load(self) -> list[MarketSnapshot]:
        sec = DHAN_SECURITY_ID[self.symbol]
        merged: dict[int, dict] = {}                # epoch -> {spot, iv_atm, chain{}}
        for opt_type, ot in (("CALL", "CE"), ("PUT", "PE")):
            for lab in self._offset_labels():
                for f, t in _chunks(self.from_date, self.to_date):
                    d = self.client.rolling_option(sec, self.expiry_flag, self.expiry_code,
                                                   lab, opt_type, f, t)
                    ts = d.get("timestamp") or []
                    close, strike, spot, iv = (d.get("close") or [], d.get("strike") or [],
                                               d.get("spot") or [], d.get("iv") or [])
                    for i, epoch in enumerate(ts):
                        m = merged.setdefault(epoch, {"spot": None, "iv_atm": None, "chain": {}})
                        if i < len(strike) and i < len(close):
                            m["chain"][(ot, int(strike[i]))] = close[i]
                        if i < len(spot):
                            m["spot"] = spot[i]
                        if lab == "ATM" and ot == "CE" and i < len(iv):
                            m["iv_atm"] = (iv[i] / 100.0) if iv[i] and iv[i] > 1 else iv[i]
        snaps = []
        for epoch in sorted(merged):
            m = merged[epoch]
            if m["spot"] is None:
                continue
            snaps.append(MarketSnapshot(
                ts=datetime.fromtimestamp(epoch, tz=IST), symbol=self.symbol,
                spot=m["spot"], expiry=self.expiry, chain=m["chain"],
                atm_iv=m["iv_atm"] or 0.15))
        return clean_snapshots(snaps, self.expiry, step=self.step)

    def __iter__(self) -> Iterator[MarketSnapshot]:
        if self._snaps is None:
            self._snaps = self._load()
        return iter(self._snaps)


def clean_snapshots(snaps: list[MarketSnapshot], expiry: date, step: int = 100,
                    rate: float = 0.065,
                    bound: float = MAX_ABS_LOG_MONEYNESS) -> list[MarketSnapshot]:
    """Data hygiene for a fetched cycle (used by DhanFeed and re-usable on caches):
      1. Drop bars AFTER expiry -- Dhan's toDate is inclusive in practice, and the
         rolling series switches to the next contract the day after expiry.
      2. Drop corrupt spot bars: >10% off the cycle median (observed: BankNifty
         spot ~13.2k amid ~54k), plus single-bar spikes vs agreeing neighbours.
      3. Drop chain rows carrying another underlying's strike (see
         drop_foreign_strikes).
      4. Dhan returned empty iv arrays -> recompute per-minute ATM IV by inverting
         Black-Scholes from the ATM CE premium (carry last good value forward).
    """
    from .pricing import implied_vol

    snaps = [s for s in snaps if s.ts.date() <= expiry]
    spots = sorted(s.spot for s in snaps)
    if not spots:
        return []
    median = spots[len(spots) // 2]
    snaps = [s for s in snaps if abs(s.spot / median - 1.0) <= 0.10]
    clean: list[MarketSnapshot] = []
    for i, s in enumerate(snaps):
        if 0 < i < len(snaps) - 1:
            p, n = snaps[i - 1].spot, snaps[i + 1].spot
            if p and n and abs(s.spot - p) / p > 0.03 and abs(s.spot - n) / n > 0.03 \
                    and abs(n - p) / p < 0.03:
                continue
        clean.append(s)
    drop_foreign_strikes(clean, bound=bound)
    last_iv = None
    for s in clean:
        atm = s.atm(step)
        ce = s.chain.get(("CE", atm))
        iv = implied_vol(ce, s.spot, atm, s._t_years(), rate, "CE") if ce else None
        if iv is not None:
            last_iv = iv
        s.atm_iv = last_iv or 0.15
    return clean


def drop_foreign_strikes(snaps: list[MarketSnapshot],
                         bound: float = MAX_ABS_LOG_MONEYNESS) -> int:
    """Strip chain rows whose strike cannot belong to this underlying. In place;
    returns the number of (opt_type, strike) entries removed.

    WHY (measured over the whole cache, 34.7M chain entries): ~0.09% of rows
    carry a strike from a DIFFERENT index -- NIFTY (~0.45x BankNifty spot) and
    MIDCPNIFTY (~0.22x), on their own 50/25-point strike grids. The premium on
    those rows is the CORRECT BankNifty premium for the ATM+/-k strike that is
    simultaneously missing from the snapshot (98.7% match a linear interpolation
    of its neighbours to within 10%): only the `strike` LABEL is wrong.

    Upstream, not ours. The CE and the PE series are two separate API calls, yet
    every single corrupted strike value (15,490 of them) appears in BOTH at the
    same minute -- so the bad label is fixed in Dhan's backend for that contract
    and minute, not something the fetcher could have introduced. Re-fetching
    reproduces it; screening is the fix.

    The two populations separate cleanly, which is why 0.5 is a safe default:
    the widest legitimate row in the cache is |log(strike/spot)| = 0.13 (a
    deep-ITM held leg), the closest foreign row is 0.62.
    """
    dropped = 0
    for s in snaps:
        if not s.spot or s.spot <= 0:
            continue                                # no spot to judge against -- leave it alone
        bad = [key for key in s.chain if not s.in_moneyness(key[1], bound)]
        for key in bad:
            del s.chain[key]
        dropped += len(bad)
    return dropped
