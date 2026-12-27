"""Pemindai live harus tetap jalan saat hari ini sudah ada trade (posisi terbuka maupun tertutup)."""
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
import frozen_live_signal as fls  # noqa: E402
from xau.modes import MODES  # noqa: E402

DAY = pd.Timestamp("2024-07-09", tz="UTC")               # Selasa, bukan hari CPI/NFP/FOMC


def frame(direction=1, bars_after=3, last=None):
    """Candle datar dengan satu sinyal pukul 13:00 UTC yang terpicu di candle berikutnya."""
    n = 6 + bars_after
    t = pd.date_range(DAY + pd.Timedelta(hours=12, minutes=35), periods=n, freq="5min")
    df = pd.DataFrame({"time": t, "signal_time": t + pd.Timedelta(minutes=5), "open": 2000.0, "high": 2000.5, "low": 1999.5,
                       "close": 2000.0, "spread_price": 0.1, "m5_atr14": 2.0, "m15_atr14": 3.0, "signal": 0,
                       "zone_low": 1998.0, "zone_high": 2002.0, "zone_score": 4, "zone_kind": "SUPPORT" if direction == 1 else "RESISTANCE",
                       "zone_pivots": 3, "zone_timeframes": 1})
    df.loc[4, "signal"] = direction
    df.loc[5:, ["open", "close"]] = 2000.0 + direction
    df.loc[5:, "high"], df.loc[5:, "low"] = (2001.5, 1999.8) if direction == 1 else (2000.2, 1998.5)
    if last:
        for k, v in last.items():
            df.loc[n - 1, k] = v
    return df


def scan(df, mode=MODES["v3_reference"]):
    return fls.scan_mode(df, mode, pd.DatetimeIndex([DAY - pd.Timedelta(days=30)]), 0.10, DAY)


def test_scan_with_open_trade_today():
    out = scan(frame())
    assert len(out["trades_today"]) == 1
    t = out["trades_today"][0]
    assert t["direction"] == "LONG" and t["open"] is True and t["R"] is None


def test_scan_with_closed_trade_today():
    t = scan(frame(last={"low": 1990.0}))["trades_today"][0]
    assert t["direction"] == "LONG" and t["open"] is False and t["exit_reason"] == "SL" and t["R"] < -1.0


def test_buy_only_strategies_never_trade_sell():
    out = scan(frame(direction=-1))
    assert out["trades_today"] == [] and all(s["status"].startswith("FILTERED") for s in out["setups"])
