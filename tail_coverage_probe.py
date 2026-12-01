#!/usr/bin/env python3
"""
tail_coverage_probe.py

Purpose
-------
Before building the whole Python backtester, answer ONE de-risking question:

    For a BankNifty monthly short strangle held to expiry, how often does a
    FIXED sold strike drift more than +/-10 strikes (+/-1000 pts) away from the
    live ATM -- i.e. outside the window that Dhan's expired-options endpoint
    (`/v2/charts/rollingoption`, ATM+/-10 for index options) can return?

Those out-of-window minutes are exactly where you CANNOT price your held leg,
and they cluster in big directional moves -- the same tail scenarios where your
Rs.20,000 combined stop-loss is supposed to fire. If coverage is bad in a known
 bad month, you must plan a fallback (Black-Scholes model price or EOD bhavcopy)
BEFORE trusting any backtest.

How it works
------------
Dhan's rolling-option response includes, per minute, both the live `spot` and
the absolute `strike` it treats as ATM. So a single CALL/ATM request gives us:
  - the entry ATM (=> our fixed sold CE = ATM+100, sold PE = ATM-100), and
  - the ATM path over the contract's life.
We then compute, per minute, how far each fixed sold strike sits from the live
ATM and flag the minutes beyond +/-10 strikes.

Run
---
  pip install requests pandas
  export DHAN_ACCESS_TOKEN=...        # requires an active Dhan Data API sub
  python tail_coverage_probe.py                 # defaults to the Sep-2024 cycle
  python tail_coverage_probe.py --inspect       # dump raw first response, verify schema

VERIFY ON FIRST RUN (things I could not execute against your account):
  1. SECURITY_ID for the BankNifty underlying (see note by the constant).
  2. EXPIRY_CODE semantics for the rolling endpoint.
  3. That timestamps decode to ~09:15-15:30 IST.
  4. The exact Aug/Sep-2024 monthly expiry dates (expiry day has changed over time).
Use --inspect first; fix the constants; then run the probe.
"""

from __future__ import annotations

import argparse
import os
import sys
import json
from pathlib import Path

import requests
import pandas as pd


# --------------------------------------------------------------------------- #
# Config -- VERIFY the starred items against Dhan's instrument master.
# --------------------------------------------------------------------------- #
BASE_URL = "https://api.dhan.co/v2/charts/rollingoption"

# (*) BankNifty underlying securityId. The Dhan doc example uses 13 (NIFTY).
#     For BANKNIFTY it is commonly 25 -- confirm in the Instrument List:
#     https://dhanhq.co/docs/v2/instruments/  (filter UNDERLYING = BANKNIFTY).
SECURITY_ID = 25

EXCHANGE_SEGMENT = "NSE_FNO"
INSTRUMENT = "OPTIDX"
EXPIRY_FLAG = "MONTH"
EXPIRY_CODE = 1          # (*) selects the monthly contract for the window; verify.
INTERVAL = "1"           # 1-minute candles

STRIKE_STEP = 100        # BankNifty strikes are 100 apart
OTM_OFFSET_STRIKES = 1   # OTM1 = ATM +/- 100 = 1 strike out
DHAN_STRIKE_WINDOW = 10  # endpoint serves ATM +/- 10 strikes for index options

ENTRY_TIME = "09:20"     # strategy enters 9:20 AM on first trading day post-expiry

OUT_DIR = Path(__file__).resolve().parent / "out"


# --------------------------------------------------------------------------- #
# Tiny .env loader (avoids a python-dotenv dependency)
# --------------------------------------------------------------------------- #
def _load_dotenv() -> None:
    env_path = Path(__file__).resolve().parent / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


def _token() -> str:
    _load_dotenv()
    tok = os.getenv("DHAN_ACCESS_TOKEN")
    if not tok:
        sys.exit("ERROR: set DHAN_ACCESS_TOKEN (env var or .env file).")
    return tok


# --------------------------------------------------------------------------- #
# API call
# --------------------------------------------------------------------------- #
def fetch_atm_series(from_date: str, to_date: str) -> dict:
    """Fetch the ATM CALL minute series for the contract window.

    We only need spot + strike + timestamp to reconstruct coverage, but we also
    pull close/volume as a sanity check that real data came back.
    """
    body = {
        "exchangeSegment": EXCHANGE_SEGMENT,
        "interval": INTERVAL,
        "securityId": SECURITY_ID,
        "instrument": INSTRUMENT,
        "expiryFlag": EXPIRY_FLAG,
        "expiryCode": EXPIRY_CODE,
        "strike": "ATM",
        "drvOptionType": "CALL",
        "requiredData": ["open", "close", "volume", "spot", "strike"],
        "fromDate": from_date,
        "toDate": to_date,   # non-inclusive
    }
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "access-token": _token(),
    }
    resp = requests.post(BASE_URL, headers=headers, json=body, timeout=60)
    if resp.status_code != 200:
        txt = resp.text
        if "DH-902" in txt or "Data APIs" in txt:
            sys.exit(
                "ERROR: Dhan says you haven't subscribed to the Data APIs.\n"
                "  -> Subscribe (Rs.499+GST/mo) at Profile > DhanHQ Trading APIs.\n"
                "     (Your token itself works -- this is the only thing missing.)\n"
                "  Meanwhile, exercise the whole pipeline offline with:  --mock"
            )
        sys.exit(f"ERROR {resp.status_code}: {txt[:500]}")
    return resp.json()


def make_mock_payload(from_date: str, to_date: str) -> dict:
    """Synthetic BankNifty-like minute series for OFFLINE testing (no subscription).

    Mimics the exact `rollingoption` response shape, and bakes in a deliberate
    ~2500-pt rally so the FIXED sold CE drifts >10 strikes ITM -- which exercises
    the out-of-window detection end to end and shows you what an uncovered
    stretch looks like, all for free.
    """
    import random
    random.seed(42)
    days = pd.bdate_range(from_date, pd.Timestamp(to_date) - pd.Timedelta(days=1))
    session = 375  # 09:15..15:29 market minutes
    n_total = max(len(days) * session, 1)
    spot, atm, tstamp, close = [], [], [], []
    price = 51000.0
    for d in days:
        start = pd.Timestamp(d).tz_localize("Asia/Kolkata") + pd.Timedelta(hours=9, minutes=15)
        for k in range(session):
            price += random.gauss(2500.0 / n_total, 6.0)   # upward drift + noise
            atm_k = round(price / 100.0) * 100
            t = start + pd.Timedelta(minutes=k)
            spot.append(round(price, 2))
            atm.append(int(atm_k))
            tstamp.append(int(t.tz_convert("UTC").timestamp()))
            close.append(round(max(price - atm_k, 5.0), 2))
    return {"data": {"ce": {"spot": spot, "strike": atm, "timestamp": tstamp,
                            "close": close, "open": [], "volume": []},
                     "pe": None}}


def to_frame(payload: dict) -> pd.DataFrame:
    """Flatten the parallel-array `ce` block into a tidy per-minute frame."""
    ce = (payload.get("data") or {}).get("ce")
    if not ce or not ce.get("timestamp"):
        sys.exit("ERROR: empty `data.ce` -- check SECURITY_ID / EXPIRY_CODE / dates "
                 "(run with --inspect to see the raw response).")
    df = pd.DataFrame({
        "ts": pd.to_datetime(ce["timestamp"], unit="s", utc=True)
                .tz_convert("Asia/Kolkata"),
        "spot": ce["spot"],
        "atm_strike": ce["strike"],   # Dhan's own ATM strike at each minute
        "close": ce.get("close"),
    })
    return df.sort_values("ts").reset_index(drop=True)


# --------------------------------------------------------------------------- #
# Coverage analysis
# --------------------------------------------------------------------------- #
def analyse(df: pd.DataFrame) -> dict:
    # Entry bar = first bar at/after ENTRY_TIME on the first trading day present.
    first_day = df["ts"].dt.date.min()
    h, m = map(int, ENTRY_TIME.split(":"))
    day0 = df[df["ts"].dt.date == first_day]
    entry_rows = day0[(day0["ts"].dt.hour > h) |
                      ((day0["ts"].dt.hour == h) & (day0["ts"].dt.minute >= m))]
    if entry_rows.empty:
        sys.exit(f"ERROR: no bar at/after {ENTRY_TIME} on {first_day}.")
    entry = entry_rows.iloc[0]

    entry_atm = float(entry["atm_strike"])
    sold_ce = entry_atm + OTM_OFFSET_STRIKES * STRIKE_STEP
    sold_pe = entry_atm - OTM_OFFSET_STRIKES * STRIKE_STEP

    # Only the held period counts (entry bar onward).
    held = df[df["ts"] >= entry["ts"]].copy()

    # Offset of each FIXED sold strike from the LIVE ATM, in strikes.
    #   CE positive => still OTM above; negative => gone ITM (spot rose).
    #   PE positive => still OTM below; negative => gone ITM (spot fell).
    held["ce_off"] = (sold_ce - held["atm_strike"]) / STRIKE_STEP
    held["pe_off"] = (held["atm_strike"] - sold_pe) / STRIKE_STEP

    held["ce_out"] = held["ce_off"].abs() > DHAN_STRIKE_WINDOW
    held["pe_out"] = held["pe_off"].abs() > DHAN_STRIKE_WINDOW
    held["either_out"] = held["ce_out"] | held["pe_out"]

    n = len(held)
    summary = {
        "entry_time": str(entry["ts"]),
        "entry_spot": round(float(entry["spot"]), 1),
        "entry_atm": entry_atm,
        "sold_CE": sold_ce,
        "sold_PE": sold_pe,
        "bars_held": n,
        "ce_out_pct": round(100 * held["ce_out"].mean(), 2),
        "pe_out_pct": round(100 * held["pe_out"].mean(), 2),
        "either_out_pct": round(100 * held["either_out"].mean(), 2),
        "ce_max_itm_strikes": round(-held["ce_off"].min(), 1),  # deepest ITM
        "pe_max_itm_strikes": round(-held["pe_off"].min(), 1),
        "spot_low": round(float(held["spot"].min()), 1),
        "spot_high": round(float(held["spot"].max()), 1),
    }
    return {"summary": summary, "held": held}


def out_windows(held: pd.DataFrame) -> pd.DataFrame:
    """Contiguous stretches where either leg is un-retrievable."""
    out = held[held["either_out"]].copy()
    if out.empty:
        return pd.DataFrame(columns=["start", "end", "minutes"])
    grp = (out["ts"].diff() > pd.Timedelta(minutes=1)).cumsum()
    rows = []
    for _, g in out.groupby(grp):
        rows.append({"start": str(g["ts"].iloc[0]),
                     "end": str(g["ts"].iloc[-1]),
                     "minutes": len(g)})
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def main() -> None:
    ap = argparse.ArgumentParser(description="Dhan expired-options tail-coverage probe")
    # Defaults target the Sep-2024 BankNifty monthly contract (a high-vol month):
    #   entry = first trading day after Aug expiry; held to Sep expiry.
    #   VERIFY these expiry dates against your own calendar.
    ap.add_argument("--from", dest="from_date", default="2024-08-29",
                    help="contract start (YYYY-MM-DD), day after prior monthly expiry")
    ap.add_argument("--to", dest="to_date", default="2024-09-26",
                    help="contract end +1 (YYYY-MM-DD); toDate is non-inclusive")
    ap.add_argument("--inspect", action="store_true",
                    help="print raw first response and exit (schema check)")
    ap.add_argument("--mock", action="store_true",
                    help="use a synthetic response (no token/subscription needed)")
    args = ap.parse_args()

    payload = (make_mock_payload(args.from_date, args.to_date) if args.mock
               else fetch_atm_series(args.from_date, args.to_date))

    if args.inspect:
        print(json.dumps(payload, indent=2)[:4000])
        ce = (payload.get("data") or {}).get("ce") or {}
        if ce.get("timestamp"):
            first = pd.to_datetime(ce["timestamp"][:3], unit="s", utc=True) \
                      .tz_convert("Asia/Kolkata")
            print("\nFirst 3 timestamps (IST) -- expect ~09:15-09:20:",
                  [str(t) for t in first])
        return

    df = to_frame(payload)
    res = analyse(df)
    s = res["summary"]

    OUT_DIR.mkdir(exist_ok=True)
    res["held"].to_csv(OUT_DIR / "coverage_detail.csv", index=False)
    windows = out_windows(res["held"])
    windows.to_csv(OUT_DIR / "coverage_out_windows.csv", index=False)

    print("\n=== Tail-coverage probe:", args.from_date, "->", args.to_date, "===")
    print(f"Entry {s['entry_time']}  spot={s['entry_spot']}  ATM={s['entry_atm']}")
    print(f"Sold strangle: CE {s['sold_CE']} / PE {s['sold_PE']}")
    print(f"Spot travelled: {s['spot_low']} .. {s['spot_high']}")
    print(f"Bars held: {s['bars_held']}")
    print("-" * 52)
    print(f"CE out-of-window: {s['ce_out_pct']}%   (deepest ITM {s['ce_max_itm_strikes']} strikes)")
    print(f"PE out-of-window: {s['pe_out_pct']}%   (deepest ITM {s['pe_max_itm_strikes']} strikes)")
    print(f"EITHER leg un-retrievable: {s['either_out_pct']}% of held minutes")
    print("-" * 52)
    if windows.empty:
        print("VERDICT: full coverage this cycle -- Dhan alone is enough here.")
    else:
        print(f"VERDICT: {len(windows)} uncovered stretch(es) -- fallback pricing needed.")
        print(windows.to_string(index=False))
    print(f"\nWrote: {OUT_DIR/'coverage_detail.csv'}, {OUT_DIR/'coverage_out_windows.csv'}")


if __name__ == "__main__":
    main()
