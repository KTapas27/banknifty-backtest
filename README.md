# BankNifty backtest — tail-coverage probe

De-risks the Python backtester before you build it. Answers one question for a
known high-volatility month: **how often does a fixed sold strike drift outside
the ±10-strike window Dhan's expired-options endpoint can serve?** Those minutes
are where you can't price your held leg — and they land in exactly the big moves
your ₹20,000 stop-loss cares about.

## Run
```bash
pip install requests pandas
cp .env.example .env          # paste your Dhan Data API token
python tail_coverage_probe.py --inspect     # 1) verify schema + constants
python tail_coverage_probe.py               # 2) run the probe (Sep-2024 default)
```

## Verify on first run (I couldn't execute these against your account)
1. **`SECURITY_ID`** — BankNifty underlying id. Doc example uses 13 (NIFTY);
   BANKNIFTY is commonly **25**. Confirm in Dhan's Instrument List.
2. **`EXPIRY_CODE`** — the rolling endpoint's expiry selector; confirm it picks
   the intended monthly contract.
3. **Timestamps** — `--inspect` prints the first few; they should read
   ~09:15–09:20 IST.
4. **Expiry dates** — the `--from/--to` defaults assume Aug/Sep-2024 monthly
   expiry days; check against your own calendar.

## Output
- Console verdict: % of held minutes each leg is un-retrievable + deepest ITM.
- `out/coverage_detail.csv` — per-minute spot, ATM, offsets, out-flags.
- `out/coverage_out_windows.csv` — contiguous uncovered stretches.

## Reading the result
- **0 uncovered minutes** → Dhan alone is enough; build straight on it.
- **Uncovered stretches during a drawdown** → add a fallback price (Black-Scholes
  from IV+spot+strike+time, or EOD bhavcopy settlement) for those windows before
  trusting any P&L, since that's where the SL logic lives.

Then run it on a calm month too (e.g. a rangebound cycle) to confirm coverage is
fine there — that tells you the fallback is only needed in the tails.

---

# Backtest engine (options · futures · equities)

Data-source-agnostic, multi-asset. Runs on a synthetic `MockFeed` today (free, no
token); swap one line to `DhanFeed` once the Data API sub is live. Pure-Python —
no numpy/pandas, so it's immune to the version clash the probe hits.

```
run_backtest.py            CLI: pick a strategy, run on mock, print stats
fetch_data.py              pull one cycle from Dhan -> cache (needs sub)
engine/
  instruments.py Instrument model (OPTION / FUTURE / EQUITY) + cost segment
  feed.py        MarketSnapshot (+ BS fallback for out-of-window legs) + MockFeed
  dhan.py        DhanClient + DhanFeed (live data bridge; needs sub)
  cache.py       save_snapshots + CachedFeed (pull once, replay offline)
  pricing.py     Black-Scholes (mock chain + out-of-window fallback)
  costs.py       date-aware costs for ALL segments (eq delivery/intraday, fut, opt)
  portfolio.py   Leg / Portfolio: enter (option/future/equity), exits, MTM, P&L
  indicators.py  CandleAggregator + VWAP/SuperTrend/RSI/ATR/Pivots/SMA/EMA
  calendar.py    lot-size history + expiry calendar (monthly/weekly + holidays)
  report.py      run_cycles + MultiCycleResult (per-cycle table, win rate, CSV)
  strategy.py    Strategy ABC + Context      backtest.py  loop + Result
strategies/
  demo_strangle.py   options smoke test        nifty_0dte.py        DONE (screenshot A)
  demo_futures.py    futures smoke test        monthly_strangle.py  DONE (journalled + A/B variants)
  demo_equity.py     equity smoke test         sensex_premium.py    STUB (screenshot B — needs legs/exit)
```

## When the Data API subscription lands
Everything below is already built — this is the run order, not a build list.
```
# Phase 0 verify plumbing
python tail_coverage_probe.py --inspect          # expect JSON, not 451
#   -> confirm BankNifty securityId (dhan.py), expiry_code, IST timestamps

# Phase 1 real coverage verdict
python tail_coverage_probe.py                     # a bad month + a calm month

# Phase 2 pull + cache one cycle (repeat per cycle / script the loop)
python fetch_data.py --symbol BANKNIFTY --from 2024-08-30 --to 2024-09-27 \
    --expiry 2024-09-26 --expiry-code 1

# Phase 3 backtest offline against the cache; compare to your journal
#   feed = CachedFeed("out/cache/BANKNIFTY_2024-09-26.jsonl.gz")
#   run_cycles([...], lambda: MonthlyStrangle(), lot_size_for=calendar.lot_size...)
```
Then fine-tune: A/B the `spot_hedge_trigger_pct` / `recovery_exit` variants, adjust
the `VERIFY` constants (securityId, expiry weekdays, holidays, STT dates, lot sizes).

## Run
```bash
python run_backtest.py --strategy nifty_0dte --lot-size 75    # options
python run_backtest.py --strategy demo_futures --lot-size 75  # futures
python run_backtest.py --strategy demo_equity  --lot-size 1   # equities
python -m unittest discover -s tests -t .                     # tests (stdlib, no pytest)
```

## Known upstream data defect: foreign strikes in the chain
Dhan's `rollingoption` responses sporadically label a row with **another index's
strike** — NIFTY (~0.45x BankNifty spot) or MIDCPNIFTY (~0.22x), on their own
50/25-point grids — while `close` stays the correct BankNifty premium for the
ATM±k strike that is simultaneously missing from that minute. It is upstream,
not a fetcher bug: CE and PE are separate API calls and both carry the identical
bad label at the same minute, so re-fetching reproduces it.

Scale across the cache: 31,292 of 34.7M chain entries (0.090%), in 33 of 387
files. The two populations separate cleanly — the widest legitimate row is
|log(strike/spot)| = 0.13 (a deep-ITM held leg), the closest foreign row is 0.62
— so the `MAX_ABS_LOG_MONEYNESS = 0.5` default in `engine/feed.py` splits them
with room on both sides.

Two defences, both on that one constant:
* **Selection guard** — `snap.nearest_by_premium()` skips strikes beyond the
  bound, so a premium-based selector can never return one. Override per call
  (`max_log_moneyness=`) or per snapshot (`moneyness_bound=`); `0`/`None`
  disables it. Exact-key lookups (`snap.price()`) are deliberately NOT guarded —
  they serve legs a strategy already holds.
* **Cleaning pass** — `engine.dhan.drop_foreign_strikes()` strips the rows;
  `clean_snapshots()` now runs it, so new pulls are screened on the way in.

Caches fetched before this landed are screened with:
```bash
python clean_cache.py                  # DRY RUN: report per file, write nothing
python clean_cache.py --apply          # rewrite out/cache/*.jsonl.gz in place
```
Screening changes no backtest result to date: the monthly-strangle forks select
by ATM offset and look strikes up by exact key, and all 2023–2025 fork A–E
outputs are byte-identical with and without it.

## Writing a strategy
Implement `on_bar(self, ctx, snap)`. Each minute `snap` gives you:
`snap.spot`, `snap.atm()`, `snap.nearest_by_premium('CE',100)` (moneyness-guarded),
`snap.price('CE',strike)` (options), `snap.future`, `snap.equities['TICKER']`,
`snap.dte()`. Act via the portfolio:
`ctx.portfolio.enter(snap, 'CE', strike, 'SELL', ctx.qty(1))` (option),
`.enter_future(...)`, `.enter_equity(...)`, `.exit(leg)`, `.exit_all()`.
The engine handles MTM, the correct cost segment, and P&L. For signal strategies
pull indicators from `engine.indicators`. See the three `demo_*` strategies.
