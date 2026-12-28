"""Trend following H4: arah, SL, celah harga, biaya, dan larangan memakai data masa depan."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
import research_v4_trend_h4 as r  # noqa: E402
from xau.data import add_indicators  # noqa: E402

T0 = pd.Timestamp("2024-07-08", tz="UTC")


def m5(prices, low=None, high=None, spread=0.0):
    p = np.array(prices, float)
    return pd.DataFrame({"time": pd.date_range(T0, periods=len(p), freq="5min"), "open": p, "close": p,
                         "low": p if low is None else np.array(low, float), "high": p if high is None else np.array(high, float),
                         "spread_price": spread})


def sig(rows):
    s = pd.DataFrame(rows, columns=["bar", "enter", "exit_long", "exit_short"])
    s["at"], s["atr"] = T0 + pd.to_timedelta(s.bar * 5, unit="min"), 5.0
    return s


def test_buy_and_sell_with_costs():
    s = sig([(1, 1, False, False), (3, 0, True, False)])
    t = r.simulate(m5([100, 100, 110, 120, 120], spread=0.2), s, 0.1).iloc[0]
    assert t.direction == "LONG" and t.R == pytest.approx((119.9 - 100.3) / 10)
    s = sig([(1, -1, False, False), (3, 0, False, True)])
    t = r.simulate(m5([100, 100, 90, 80, 80], spread=0.2), s, 0.1).iloc[0]
    assert t.direction == "SHORT" and t.R == pytest.approx((99.9 - 80.3) / 10)


def test_stop_and_gap():
    s = sig([(1, 1, False, False), (4, 0, True, False)])
    assert r.simulate(m5([100, 100, 100, 100, 100], low=[100, 100, 89, 100, 100]), s, 0.0).R[0] == pytest.approx(-1)
    assert r.simulate(m5([100, 100, 80, 100, 100]), s, 0.0).R[0] == pytest.approx(-2)      # celah harga: rugi lebih dari 1R


def test_floating_loss_counts_in_drawdown():
    df = m5([100, 100, 100, 100, 100], low=[100, 100, 95, 100, 100])
    tr = r.simulate(df, sig([(1, 1, False, False), (4, 0, True, False)]), 0.0)
    assert tr.R[0] == 0 and r.stats(tr, df)["dd_pct"] == pytest.approx(0.5)


def test_signals_both_ways_and_no_future():
    rng = np.random.default_rng(3)
    c = 2000 + np.cumsum(np.sin(np.arange(1500) / 120) * 2 + rng.normal(0, 3, 1500))
    o = np.r_[c[0], c[:-1]]
    h4 = add_indicators(pd.DataFrame({"time": pd.date_range(T0, periods=1500, freq="4h"), "open": o, "close": c,
                                      "high": np.maximum(o, c) + 1, "low": np.minimum(o, c) - 1}), "h4")
    full = r.h4_signals(h4, 20, 10)
    assert {1, -1} <= set(full.enter)
    e = full.enter.to_numpy()
    assert (h4.h4_ema50 > h4.h4_ema200)[e == 1].all() and (h4.h4_ema50 < h4.h4_ema200)[e == -1].all()
    cut = add_indicators(h4.iloc[:900][["time", "open", "high", "low", "close"]], "h4")
    pd.testing.assert_frame_equal(r.h4_signals(cut, 20, 10), full.iloc[:900])
