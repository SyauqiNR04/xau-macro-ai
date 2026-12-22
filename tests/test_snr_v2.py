import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from xau.snr import simulate_vectorized  # noqa: E402
from xau.improve import ImproveConfig, build_trades, simulate_trades, news_blackout_mask  # noqa: E402


def _frame(n=300, seed=7):
    rng = np.random.default_rng(seed)
    t = pd.date_range("2026-01-05 07:00", periods=n, freq="5min", tz="UTC")
    close = 2000 + np.cumsum(rng.normal(0, 1, n))
    op = np.r_[close[0], close[:-1]]
    hi = np.maximum(op, close) + rng.uniform(0.1, 1.0, n)
    lo = np.minimum(op, close) - rng.uniform(0.1, 1.0, n)
    sig = np.zeros(n, int)
    sig[rng.choice(np.arange(5, n - 60), 25, replace=False)] = rng.choice([-1, 1], 25)
    df = pd.DataFrame({"time": t, "signal_time": t + pd.Timedelta(minutes=5), "open": op, "high": hi,
                       "low": lo, "close": close, "spread_price": 0.2, "m5_atr14": 1.0, "m15_atr14": 1.5,
                       "signal": sig, "zone_score": 4, "zone_kind": "SUPPORT",
                       "zone_low": lo - 0.5, "zone_high": lo + 0.5})
    return df


def test_baseline_config_matches_original_simulator():
    df = _frame()
    a = simulate_vectorized(df, slippage_usd=0.1, atr_stop_mult=1.5, target_r=2.0, max_hold_bars=48)
    cand, _ = build_trades(df, ImproveConfig(), slippage_usd=0.1)
    b = simulate_trades(df, cand, slippage_usd=0.1, max_hold_bars=48)
    assert len(a) == len(b)
    assert np.allclose(a["R"].to_numpy(float), b["R"].to_numpy(float))


def test_confirm_entry_never_before_signal_close():
    df = _frame()
    cand, _ = build_trades(df, ImproveConfig(confirm=True, struct_sl=True), slippage_usd=0.1)
    assert (cand["entry_idx"] > cand["sig_idx"]).all()
    assert (cand["entry_idx"] <= cand["sig_idx"] + 3).all()


def test_future_bars_do_not_change_earlier_candidates():
    df = _frame()
    cfg = ImproveConfig(confirm=True, struct_sl=True, cost=True)
    full, _ = build_trades(df, cfg, slippage_usd=0.1)
    cut = 200
    part, _ = build_trades(df.iloc[:cut].copy(), cfg, slippage_usd=0.1)
    # kandidat yang entry-nya sudah selesai sebelum potongan harus identik
    f = full[full["entry_idx"] < cut - 1].reset_index(drop=True)
    p = part[part["entry_idx"] < cut - 1].reset_index(drop=True)
    pd.testing.assert_frame_equal(f, p)


def test_stop_entry_candle_cannot_hit_target():
    t = pd.date_range("2026-01-05 08:00", periods=6, freq="5min", tz="UTC")
    df = pd.DataFrame({"time": t, "signal_time": t + pd.Timedelta(minutes=5),
                       "open": [100, 100, 100, 100, 100, 100], "high": [101, 110, 101, 101, 101, 101],
                       "low": [99, 99.5, 99.5, 99.5, 99.5, 99.5], "close": [100.5, 100, 100, 100, 100, 100],
                       "spread_price": 0.1, "m5_atr14": 1.0, "m15_atr14": 1.0,
                       "signal": [1, 0, 0, 0, 0, 0], "zone_score": 3, "zone_kind": "SUPPORT",
                       "zone_low": 99.0, "zone_high": 99.6})
    cand, _ = build_trades(df, ImproveConfig(confirm=True), slippage_usd=0.0)
    tr = simulate_trades(df, cand, slippage_usd=0.0, max_hold_bars=4)
    assert len(tr) == 1
    assert tr.iloc[0].exit_reason != "TP" or tr.iloc[0].exit_time > t[1]


def test_news_blackout_window():
    ev = pd.Series(pd.to_datetime(["2026-01-13 13:30"], utc=True))
    st = pd.Series(pd.to_datetime(["2026-01-13 13:00", "2026-01-13 16:00"], utc=True))
    m = news_blackout_mask(st, ev, 60)
    assert m.tolist() == [True, False]


def test_fomc_blackout_blocks_positions_open_into_event():
    from xau.improve import fomc_blackout_mask, fomc_times
    ev = fomc_times()
    e = ev.iloc[10]
    st = pd.Series([e - pd.Timedelta(hours=5), e - pd.Timedelta(hours=3), e + pd.Timedelta(minutes=60),
                    e + pd.Timedelta(minutes=120)])
    m = fomc_blackout_mask(st, ev, hold_minutes=240, post_min=90)
    assert m.tolist() == [False, True, True, False]


def test_fomc_times_are_utc_afternoon():
    from xau.improve import fomc_times
    t = fomc_times()
    regular = t[t.dt.minute == 0]
    assert t.is_monotonic_increasing and str(t.dt.tz) == "UTC"
    assert regular.dt.hour.isin([14, 15, 18, 19, 21, 22]).all()
