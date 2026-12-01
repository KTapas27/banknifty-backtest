"""Regression tests for the strike sanity guard and the cache screening pass.

Context: Dhan's rolling-option feed sporadically labels a chain row with another
index's strike (NIFTY ~0.45x BankNifty spot, MIDCPNIFTY ~0.22x). Premium-based
strike selection used to scan the whole chain and could return one of those.

Stdlib unittest (the repo has no pytest):  python -m unittest discover -s tests
"""

from __future__ import annotations

import gzip
import json
import unittest
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from engine.cache import CachedFeed
from engine.dhan import clean_snapshots, drop_foreign_strikes
from engine.feed import MAX_ABS_LOG_MONEYNESS, MarketSnapshot

IST = ZoneInfo("Asia/Kolkata")
REPO = Path(__file__).resolve().parent.parent


def snap(chain: dict, spot: float = 44000.0, **kw) -> MarketSnapshot:
    return MarketSnapshot(ts=datetime(2023, 5, 16, 13, 32, tzinfo=IST), symbol="BANKNIFTY",
                          spot=spot, expiry=date(2023, 5, 25), chain=dict(chain), **kw)


def clean_chain(spot: float = 44000.0, step: int = 100, n: int = 10) -> dict:
    """An honest ATM+/-n chain: premium falls as the CE goes further OTM.
    At spot 44000 the cheapest (furthest OTM) strike is 45000 at Rs.104 -- close
    to, but deliberately not exactly, the Rs.100 the tests select on."""
    atm = int(round(spot / step) * step)
    return {("CE", atm + i * step): max(5.0, 404.0 - 30.0 * i) for i in range(-n, n + 1)}


class TestNearestByPremium(unittest.TestCase):

    def test_foreign_strike_is_not_selected(self):
        """The bug: a NIFTY-grid strike whose premium is the closest match wins."""
        chain = clean_chain()
        chain[("CE", 19600)] = 100.0                      # foreign row, exactly on target
        s = snap(chain)
        self.assertEqual(s.chain[("CE", 45000)], 104.0)   # the honest near-miss
        self.assertEqual(s.nearest_by_premium("CE", 100.0), 45000)

    def test_clean_chain_behaviour_is_unchanged(self):
        """Guard must be inert on chains with nothing implausible in them."""
        s = snap(clean_chain())
        unguarded = min(((k, p) for (ot, k), p in s.chain.items() if ot == "CE"),
                        key=lambda kp: abs(kp[1] - 100.0))[0]
        self.assertEqual(s.nearest_by_premium("CE", 100.0), unguarded)

    def test_wide_but_legitimate_strike_survives(self):
        """A deep-ITM held leg 12% from spot is real data, not contamination.
        (The widest such row in the cache is |log m| = 0.13; foreign rows start
        at 0.62, so the 0.5 default sits in the gap.)"""
        chain = clean_chain()
        chain[("CE", 38800)] = 5200.0                     # |log m| = 0.126
        s = snap(chain)
        self.assertTrue(s.in_moneyness(38800))
        self.assertEqual(s.nearest_by_premium("CE", 5200.0), 38800)

    def test_bound_is_configurable_per_call(self):
        chain = clean_chain()
        chain[("CE", 38800)] = 100.0                      # |log m| = 0.126
        s = snap(chain)
        self.assertEqual(s.nearest_by_premium("CE", 100.0), 38800)
        self.assertEqual(s.nearest_by_premium("CE", 100.0, max_log_moneyness=0.05), 45000)

    def test_bound_is_configurable_per_snapshot(self):
        chain = clean_chain()
        chain[("CE", 38800)] = 100.0
        s = snap(chain, moneyness_bound=0.05)
        self.assertEqual(s.nearest_by_premium("CE", 100.0), 45000)

    def test_guard_can_be_disabled(self):
        chain = clean_chain()
        chain[("CE", 19600)] = 100.0
        for bound in (0, 0.0, None):
            with self.subTest(bound=bound):
                s = snap(chain, moneyness_bound=bound)
                self.assertEqual(s.nearest_by_premium("CE", 100.0), 19600)

    def test_guard_is_inert_without_a_usable_spot(self):
        """Nothing to judge against -> behave exactly as before, don't empty the chain."""
        chain = clean_chain()
        chain[("CE", 19600)] = 100.0
        for bad_spot in (0.0, -1.0):
            with self.subTest(spot=bad_spot):
                s = snap(chain, spot=bad_spot)
                self.assertEqual(s.nearest_by_premium("CE", 100.0), 19600)

    def test_all_candidates_filtered_returns_none(self):
        s = snap({("CE", 19600): 100.0, ("CE", 10050): 80.0})
        self.assertIsNone(s.nearest_by_premium("CE", 100.0))

    def test_empty_chain_returns_none(self):
        self.assertIsNone(snap({}).nearest_by_premium("CE", 100.0))

    def test_non_positive_strike_is_rejected(self):
        self.assertFalse(snap({}).in_moneyness(0))
        self.assertFalse(snap({}).in_moneyness(-100))

    def test_other_opt_type_is_still_excluded(self):
        s = snap({("CE", 44000): 400.0, ("PE", 44000): 100.0})
        self.assertEqual(s.nearest_by_premium("CE", 100.0), 44000)
        self.assertEqual(s.nearest_by_premium("PE", 100.0), 44000)

    def test_price_lookup_is_not_guarded(self):
        """price() is an exact lookup for a strike a strategy already holds --
        guarding it would strand held legs."""
        s = snap({("CE", 19600): 100.0})
        self.assertEqual(s.price("CE", 19600), 100.0)


class TestDropForeignStrikes(unittest.TestCase):

    def test_drops_only_the_foreign_rows(self):
        chain = clean_chain()
        chain[("CE", 19600)] = 100.0                      # NIFTY grid
        chain[("PE", 19600)] = 100.0                      # same minute, other side
        chain[("CE", 10050)] = 60.0                       # MIDCPNIFTY grid
        s = snap(chain)
        kept = {k for k in s.chain if k[1] not in (19600, 10050)}
        self.assertEqual(drop_foreign_strikes([s]), 3)
        self.assertEqual(set(s.chain), kept)

    def test_is_idempotent(self):
        s = snap({**clean_chain(), ("CE", 19600): 100.0})
        self.assertEqual(drop_foreign_strikes([s]), 1)
        self.assertEqual(drop_foreign_strikes([s]), 0)

    def test_leaves_snapshots_without_spot_alone(self):
        s = snap({("CE", 19600): 100.0}, spot=0.0)
        self.assertEqual(drop_foreign_strikes([s]), 0)
        self.assertIn(("CE", 19600), s.chain)

    def test_bound_is_configurable(self):
        s = snap({**clean_chain(), ("CE", 38800): 100.0})  # |log m| = 0.126
        self.assertEqual(drop_foreign_strikes([s], bound=0.5), 0)
        self.assertEqual(drop_foreign_strikes([s], bound=0.05), 1)

    def test_clean_snapshots_runs_the_pass(self):
        snaps = [snap({**clean_chain(), ("CE", 19600): 100.0})]
        out = clean_snapshots(snaps, expiry=date(2023, 5, 25))
        self.assertEqual(len(out), 1)
        self.assertNotIn(("CE", 19600), out[0].chain)


class TestAgainstRealCache(unittest.TestCase):
    """The case named in the bug report, replayed from the real cache file."""

    PATH = REPO / "out" / "cache" / "BANKNIFTY_2023-05-25.jsonl.gz"

    @classmethod
    def setUpClass(cls):
        if not cls.PATH.exists():
            raise unittest.SkipTest(f"{cls.PATH} not present")
        cls.raw = None
        with gzip.open(cls.PATH, "rt") as fh:
            for line in fh:
                if '"2023-05-16T13:32' in line:
                    cls.raw = json.loads(line)
                    break
        if cls.raw is None:
            raise unittest.SkipTest("2023-05-16 13:32 snapshot not in cache")

    def setUp(self):
        # Fresh per test: drop_foreign_strikes() mutates the chain in place.
        d = self.raw
        self.snap = MarketSnapshot(
            ts=datetime.fromisoformat(d["ts"]), symbol=d["symbol"], spot=d["spot"],
            expiry=date.fromisoformat(d["expiry"]),
            chain={(ot, int(k)): p for ot, k, p in d["chain"]}, atm_iv=d.get("atm_iv"))

    def test_the_reported_bad_row_is_present(self):
        self.assertIn(("CE", 7100), self.snap.chain)      # |log m| = 1.83
        self.assertIn(("PE", 7100), self.snap.chain)

    def test_guard_rejects_it(self):
        self.assertFalse(self.snap.in_moneyness(7100))
        for ot in ("CE", "PE"):
            picked = self.snap.nearest_by_premium(ot, self.snap.chain[(ot, 7100)])
            self.assertNotEqual(picked, 7100)
            self.assertTrue(self.snap.in_moneyness(picked))

    def test_screening_leaves_the_real_chain_intact(self):
        before = dict(self.snap.chain)
        drop_foreign_strikes([self.snap])
        self.assertEqual(set(before) - set(self.snap.chain), {("CE", 7100), ("PE", 7100)})
        self.assertEqual(len(self.snap.chain), 40)        # 21+21 offsets, minus the two bad labels


class TestCachedFeedIsUnchanged(unittest.TestCase):
    """Replaying a cache must not itself drop anything -- screening is explicit."""

    PATH = REPO / "out" / "cache" / "BANKNIFTY_2023-05-25.jsonl.gz"

    def test_cached_feed_still_yields_the_raw_chain(self):
        if not self.PATH.exists():
            self.skipTest(f"{self.PATH} not present")
        for s in CachedFeed(self.PATH):
            if s.ts.strftime("%Y-%m-%d %H:%M") == "2023-05-16 13:32":
                self.assertIn(("CE", 7100), s.chain)
                self.assertEqual(s.moneyness_bound, MAX_ABS_LOG_MONEYNESS)
                return
        self.skipTest("target minute not found")


if __name__ == "__main__":
    unittest.main()
