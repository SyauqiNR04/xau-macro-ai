import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from xau.improve import ImproveConfig, build_trades, simulate_trades  # noqa: E402
from xau.modes import MODES, ModeConfig, room_mask, simulate_mode  # noqa: E402


def _frame(n=600, seed=11, start="2026-01-05 07:00"):
    rng = np.random.default_rng(seed)
    t = pd.date_range(start, periods=n, freq="5min", tz="UTC")
    close = 2000 + np.cumsum(rng.normal(0, 1, n))
    op = np.r_[close[0], close[:-1]]
    hi = np.maximum(op, close) + rng.uniform(0.1, 1.0, n)
    lo = np.minimum(op, close) - rng.uniform(0.1, 1.0, n)
    sig = np.zeros(n, int)
    sig[rng.choice(np.arange(5, n - 60), 60, replace=False)] = rng.choice([-1, 1], 60)
    return pd.DataFrame({"time": t, "signal_time": t + pd.Timedelta(minutes=5), "open": op, "high": hi,
                         "low": lo, "close": close, "spread_price": 0.2, "m5_atr14": 1.0, "m15_atr14": 1.5,
                         "signal": sig, "zone_score": 4, "zone_kind": "SUPPORT",
                         "zone_low": lo - 0.5, "zone_high": lo + 0.5})


def _mode(**kw):
    base = dict(name="t", improve={"target_r": 2.0, "max_hold_bars": 48})
    base.update(kw)
    return ModeConfig(**base)


def test_unlimited_mode_matches_v2_simulator():
    df = _frame()
    cfg = ImproveConfig(confirm=True, struct_sl=True)
    cand, _ = build_trades(df, cfg, slippage_usd=0.1)
    a = simulate_trades(df, cand, slippage_usd=0.1, max_hold_bars=48)
    b, _ = simulate_mode(df, cand, _mode(), slippage_usd=0.1)
    assert len(a) == len(b) > 0
    assert np.allclose(a["R"].to_numpy(float), b["R"].to_numpy(float))


def test_force_close_and_daily_trade_cap():
    df = _frame(n=1500, start="2026-01-05 12:00")
    cand, _ = build_trades(df, ImproveConfig(), slippage_usd=0.1)
    m = _mode(force_close_utc=(20, 0), max_trades_day=2)
    tr, skipped = simulate_mode(df, cand, m, slippage_usd=0.1)
    close_time = tr["exit_time"] + pd.Timedelta(minutes=5)
    limit = tr["entry_time"].dt.normalize() + pd.Timedelta(hours=20)
    assert (close_time <= limit).all()
    assert tr.groupby(tr["entry_time"].dt.date).size().max() <= 2
    assert skipped["daily_max_trades"] + skipped["after_force_close"] > 0


def test_daily_loss_stop_blocks_rest_of_day():
    df = _frame(n=1500, start="2026-01-05 00:00")
    cand, _ = build_trades(df, ImproveConfig(), slippage_usd=0.1)
    tr, _ = simulate_mode(df, cand, _mode(daily_loss_r=1.0), slippage_usd=0.1)
    for _, g in tr.groupby(tr["entry_time"].dt.date):
        cum = g["R"].cumsum().to_numpy()
        # tidak boleh ada trade baru setelah kumulatif hari itu <= -1R
        hit = np.flatnonzero(cum <= -1.0)
        if len(hit):
            assert hit[0] == len(cum) - 1


def test_one_position_at_a_time():
    df = _frame()
    cand, _ = build_trades(df, ImproveConfig(), slippage_usd=0.1)
    tr, _ = simulate_mode(df, cand, _mode(), slippage_usd=0.1)
    assert (tr["entry_time"].iloc[1:].to_numpy() > tr["exit_time"].iloc[:-1].to_numpy()).all()


def test_room_mask_blocks_only_when_resistance_too_close():
    df = pd.DataFrame({"swing_hi": [105.0, 101.0, 99.0, np.nan], "swing_lo": [90.0] * 4})
    cand = pd.DataFrame({"sig_idx": [0, 1, 2, 3], "dir": [1, 1, 1, 1], "entry": [100.0] * 4, "risk": [2.0] * 4})
    # ruang 5 (2.5R) lolos, 1 (0.5R) diblok, di atas swing / tanpa swing lolos
    assert room_mask(df, cand, 1.5).tolist() == [True, False, True, True]


def test_modes_are_v3_based_and_long_only():
    for name in ("scalping", "intraday"):
        imp = MODES[name].improve
        assert imp["long_only"] and imp["fomc"] and imp["confirm"] and imp["struct_sl"]
        assert (imp["session_start_utc"], imp["session_end_utc"]) == (12, 17)
    assert MODES["scalping"].max_hold_bars * 5 <= 60
    assert MODES["intraday"].force_close_utc == (20, 0)
