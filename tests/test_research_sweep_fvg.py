"""Aturan sweep dan FVG: contoh buatan tangan, dan sinyal tidak boleh memakai data masa depan."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
import research_v4_sweep_fvg as r  # noqa: E402

T0 = pd.Timestamp("2024-07-09 12:00", tz="UTC")


def m5(low, close, open_=None):
    n = len(low)
    low, close = np.array(low, float), np.array(close, float)
    op = close.copy() if open_ is None else np.array(open_, float)
    return pd.DataFrame({"time": pd.date_range(T0, periods=n, freq="5min"), "open": op, "low": low, "close": close,
                         "high": np.maximum(op, close) + 0.1, "lower_wick": np.minimum(op, close) - low, "m5_atr14": 1.0,
                         "bull_momentum": False, "h4_bull": True, "h1_bull": True, "swing_lo": 100.0,
                         "swing_lo_time": T0 - pd.Timedelta(hours=6)})


def test_sweep_first_break_and_reclaim():
    df = m5([101, 99, 98.5, 99, 101], [102, 99.5, 100.5, 101, 102])
    out = r.sweep_signals(df)
    assert list(np.flatnonzero(out.signal)) == [2]                       # hanya sekali per low
    assert out.zone_low[2] == 98.5 and out.zone_high[2] == 100.0


def test_sweep_too_slow_or_downtrend_is_ignored():
    slow = m5([99, 98, 98, 99, 101], [99.5, 99, 99, 101, 102])
    assert r.sweep_signals(slow).signal.sum() == 0
    df = m5([101, 99, 101], [102, 101, 102])
    df["h1_bull"] = False
    assert r.sweep_signals(df).signal.sum() == 0


def gap15():
    # high candle 1 = 100, low candle 3 = 102 -> celah 100..102, siap dipakai pukul 12:00
    return pd.DataFrame({"time": pd.date_range(T0 - pd.Timedelta(minutes=45), periods=3, freq="15min"),
                         "open": [99.5, 100, 103], "high": [100, 103.2, 104], "low": [99, 99.9, 102],
                         "close": [99.8, 103, 103.5], "m15_atr14": 2.0})


def test_fvg_first_retest_with_rejection():
    out = r.fvg_signals(m5([103, 101.5, 101], [103.5, 103, 103]), gap15())
    assert list(np.flatnonzero(out.signal)) == [1]
    assert (out.zone_low[1], out.zone_high[1]) == (100.0, 102.0)


def test_fvg_dead_after_close_below_gap():
    assert r.fvg_signals(m5([103, 99, 101], [103.5, 99.5, 103]), gap15()).signal.sum() == 0


def test_signals_do_not_use_future():
    rng = np.random.default_rng(7)
    n = 3000
    c = 2000 + np.cumsum(rng.normal(0, 1, n))
    o = np.r_[c[0], c[:-1]]
    df = m5(np.minimum(o, c) - rng.exponential(0.8, n), c, o)
    df["high"] = np.maximum(o, c) + rng.exponential(0.8, n)
    seg = np.arange(n) // 60
    df["swing_lo"] = df.groupby(seg)["low"].transform("min").shift(60).to_numpy()
    df["swing_lo_time"] = pd.Series(T0 + pd.to_timedelta(seg * 300, unit="min"))
    g = df.groupby(np.arange(n) // 3)
    m15 = pd.DataFrame({"time": g["time"].first(), "open": g["open"].first(), "high": g["high"].max(),
                        "low": g["low"].min(), "close": g["close"].last()}).reset_index(drop=True)
    m15["m15_atr14"] = 1.0
    cut = 1800
    for full, part in ((r.sweep_signals(df), r.sweep_signals(df.iloc[:cut].reset_index(drop=True))),
                       (r.fvg_signals(df, m15), r.fvg_signals(df.iloc[:cut].reset_index(drop=True), m15.iloc[:cut // 3]))):
        assert part.signal.sum() > 0
        for col in ("signal", "zone_low", "zone_high"):
            np.testing.assert_array_equal(full[col].to_numpy()[:cut], part[col].to_numpy())
