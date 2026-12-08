"""Tests for apex_pyramid.pyramid.

The equivalence tests compare the standard-library port with the original October numpy code
(APEX_v09_Cross_AI_Handoff/code) on the October synthetic fixture. They are skipped where numpy
is not installed. Run from the repository root:  python3 -m unittest apex_pyramid.test_pyramid
"""
import math
import random
import sys
import types
import unittest
from pathlib import Path

from apex_pyramid import pyramid as P

ROOT = Path(__file__).resolve().parents[1]
OCT_CODE = ROOT / "APEX_v09_Cross_AI_Handoff" / "code"

try:
    import numpy as np
except ImportError:  # the Mac's python3 has no numpy
    np = None


def _october_modules():
    # The October modules import sklearn for MLP experiments these tests never call.
    class _Stub(types.ModuleType):
        def __getattr__(self, name):
            return Warning if name.endswith("Warning") else object
    for name in ("sklearn", "sklearn.neural_network", "sklearn.preprocessing", "sklearn.pipeline",
                 "sklearn.exceptions", "sklearn.linear_model", "sklearn.metrics", "sklearn.model_selection"):
        sys.modules.setdefault(name, _Stub(name))
    sys.path.insert(0, str(OCT_CODE))
    import trading_backtest_v06 as v6
    import trading_backtest_v08 as v8
    import trading_backtest_v09 as v9
    return v6, v8, v9


def _synthetic_lists(v6):
    d = v6.synthetic()
    return d, {k: [float(x) for x in d[k]] for k in ("open", "high", "low", "close")} | {"ts": [int(x) for x in d["ts"]]}


def _close(a, b, tol=1e-9):
    if isinstance(a, float) and math.isnan(a):
        return isinstance(b, float) and math.isnan(b)
    return abs(a - b) <= tol * max(1.0, abs(a), abs(b))


@unittest.skipIf(np is None, "numpy not installed; equivalence with the October code not checked here")
class OctoberEquivalence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.v6, cls.v8, cls.v9 = _october_modules()
        cls.nd, cls.ld = _synthetic_lists(cls.v6)

    def test_indicators_match(self):
        v6, nd, ld = self.v6, self.nd, self.ld
        pairs = [
            (v6.atr(nd["high"], nd["low"], nd["close"], 14), P.atr(ld["high"], ld["low"], ld["close"], 14)),
            (v6.sma(nd["close"], 200), P.sma(ld["close"], 200)),
            (v6.rolling_std_returns(nd["close"], 30, 365), P.rolling_std_returns(ld["close"], 30, 365)),
            (v6.choppiness(nd["high"], nd["low"], nd["close"], 14), P.choppiness(ld["high"], ld["low"], ld["close"], 14)),
        ]
        for ref, got in pairs:
            self.assertEqual(len(ref), len(got))
            for a, b in zip(ref, got):
                self.assertTrue(_close(float(a), b, 1e-7), (a, b))

    def test_states_match(self):
        ref, _ = self.v9.classify_states(self.nd)
        got, _ = P.classify_states(self.ld)
        self.assertEqual(list(ref), got)
        self.assertGreater(sum(s == "bull_core" for s in got), 50)

    def test_pyramid_and_stats_match(self):
        state, _ = P.classify_states(self.ld)
        mask = [s == "bull_core" for s in state]
        for cost in (6.0, 25.0, 85.0):
            ref = self.v8.t20_intrabar_pyramid(self.nd, np.array(mask), stages=(1, 2.5, 4), trail_atrs=(3.2, 1.8, 1.0), cost_bps=cost)
            got = P.t20_intrabar_pyramid(self.ld, mask, (1, 2.5, 4), (3.2, 1.8, 1.0), cost_bps=cost)
            for a, b in zip(ref["returns"], got["returns"]):
                self.assertTrue(_close(float(a), b, 1e-7), (a, b))
            rs, gs = self.v6.stats(ref["returns"][1:]), P.stats(got["returns"][1:])
            for k in ("cagr", "sharpe", "sortino", "max_drawdown", "total_x", "win_day_rate", "ann_vol"):
                self.assertTrue(_close(rs[k], gs[k], 1e-6), (k, rs[k], gs[k]))


def _trend(n=400, drift=0.004, vol=0.01, seed=1, start=100.0):
    rnd = random.Random(seed)
    o, h, l, c = [], [], [], []
    px = start
    for _ in range(n):
        op = px
        cl = op * math.exp(drift + vol * rnd.gauss(0, 1))
        hi = max(op, cl) * (1 + abs(rnd.gauss(0, vol / 2)))
        lo = min(op, cl) * (1 - abs(rnd.gauss(0, vol / 2)))
        o.append(op); h.append(hi); l.append(lo); c.append(cl)
        px = cl
    return {"ts": list(range(n)), "open": o, "high": h, "low": l, "close": c}


class RecyclePyramid(unittest.TestCase):
    def test_no_leverage_no_costs_tracks_price(self):
        d = _trend(drift=0.002, vol=0.001)
        r = P.recycle_pyramid(d, [True] * len(d["close"]), lev0=1.0, lev_step=0.0, lev_max=1.0, take_profit=1e9,
                              skim=0.0, fee_bps=0.0, funding_apr=0.0, trail_atr=1e9)
        # ATR(14) is first defined on day 13, so the first entry is at the open of day 14; then it holds.
        self.assertAlmostEqual(r["wealth"][-1], d["close"][-1] / d["open"][14], places=9)
        self.assertEqual(r["stats"]["entries"], 1)
        self.assertEqual(r["stats"]["liquidations"], 0)

    def test_recycle_banks_cash_and_raises_leverage(self):
        d = _trend(drift=0.01, vol=0.002)
        r = P.recycle_pyramid(d, [True] * len(d["close"]), lev0=2.0, lev_step=0.25, lev_max=3.0, take_profit=0.2,
                              skim=0.5, fee_bps=0.0, funding_apr=0.0, trail_atr=1e9, log_events=True)
        s = r["stats"]
        self.assertGreater(s["recycles"], 4)
        self.assertGreater(s["final_bank_x"], 0.0)
        self.assertLessEqual(r["state"]["lev_limit"], 3.0 + 1e-12)
        self.assertAlmostEqual(r["state"]["lev_limit"], 3.0)
        banked = sum(e.get("banked", 0.0) for e in r["events"])
        self.assertAlmostEqual(banked, r["bank"], places=9)

    def test_bank_survives_liquidation(self):
        d = _trend(n=120, drift=0.01, vol=0.002)
        n = len(d["close"])
        # Crash 30% intraday on the last day.
        d["low"][n - 1] = d["open"][n - 1] * 0.70
        r = P.recycle_pyramid(d, [True] * n, lev0=5.0, lev_step=0.0, lev_max=5.0, take_profit=0.1, skim=0.5,
                              fee_bps=0.0, funding_apr=0.0, trail_atr=1e9)
        self.assertEqual(r["stats"]["liquidations"], 1)
        self.assertEqual(r["trading"][-1], 0.0)
        self.assertGreater(r["wealth"][-1], 0.0)
        self.assertAlmostEqual(r["wealth"][-1], r["bank"])

    def test_100x_is_liquidated_by_a_normal_day(self):
        d = _trend(n=60, drift=0.0, vol=0.02, seed=7)
        r = P.recycle_pyramid(d, [True] * len(d["close"]), lev0=100.0, lev_step=0.0, lev_max=100.0, take_profit=0.2,
                              skim=0.25, fee_bps=6.0, funding_apr=0.10, trail_atr=3.2)
        self.assertGreaterEqual(r["stats"]["liquidations"], 1)

    def test_funding_is_charged_on_borrowing_only(self):
        d = _trend(n=80, drift=0.0, vol=0.001)
        g = [True] * len(d["close"])
        kw = dict(lev_step=0, take_profit=1e9, skim=0, fee_bps=0, trail_atr=1e9)
        r1 = P.recycle_pyramid(d, g, lev0=1.0, lev_max=1, funding_apr=0.5, **kw)
        r2 = P.recycle_pyramid(d, g, lev0=3.0, lev_max=3, funding_apr=0.5, **kw)
        r3 = P.recycle_pyramid(d, g, lev0=3.0, lev_max=3, funding_apr=0.0, **kw)
        self.assertEqual(r1["stats"]["paid_funding"], 0.0)
        self.assertGreater(r2["stats"]["paid_funding"], 0.0)
        # 2 units borrowed per unit of equity at 50%/yr for 66 days costs roughly 18% of equity.
        self.assertAlmostEqual(r3["wealth"][-1] - r2["wealth"][-1], r2["stats"]["paid_funding"], delta=0.02)

    def test_no_lookahead_in_signal_timing(self):
        # Changing data on the last day must not change any earlier wealth.
        d = _trend(n=300, drift=0.004, vol=0.01, seed=3)
        state, _ = P.classify_states(d)
        g = P.gate_from_states(state, "early_bull")
        a = P.recycle_pyramid(d, g, **{k: v for k, v in P.DEFAULTS.items() if k != "gate"})
        d2 = {k: list(v) for k, v in d.items()}
        d2["close"][-1] *= 1.5; d2["high"][-1] *= 1.5
        state2, _ = P.classify_states(d2)
        b = P.recycle_pyramid(d2, P.gate_from_states(state2, "early_bull"), **{k: v for k, v in P.DEFAULTS.items() if k != "gate"})
        self.assertEqual(a["wealth"][:-1], b["wealth"][:-1])


if __name__ == "__main__":
    unittest.main()
