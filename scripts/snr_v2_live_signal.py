"""USANG: untuk forward test pakai scripts/frozen_live_signal.py (strategi beku v3 + intraday).

Pemindai sinyal SnR v2 untuk UJI DEMO / forward test (tidak membuka order).

Aturan v2 yang dipakai = varian ``I_all_no_fib`` dari ablation development:
  sinyal SnR asli + blackout news + sesi London/NY + filter biaya + konfirmasi stop-entry
  (anti fake candle) + stop struktural di luar zona.

Output: ringkasan di terminal dan file JSON reports/snr_v2_live_signal.json
(format terstruktur yang nantinya bisa dibaca agen LLM sebagai "tool output").

Jalankan setelah data M5/M15/H1/H4 diperbarui (mis. python .\\src\\download_intraday_mt5.py):
    python .\\scripts\\snr_v2_live_signal.py
    python .\\scripts\\snr_v2_live_signal.py --slippage 0.10 --lookback-hours 12
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from xau.snr import build_signals  # noqa: E402
from xau.improve import make_config, news_blackout_mask, news_times  # noqa: E402

VARIANT = "I_all_no_fib"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--slippage", type=float, default=0.10)
    ap.add_argument("--lookback-hours", type=float, default=12.0,
                    help="jendela candle yang dievaluasi loop zona (pivot tetap dari seluruh histori)")
    args = ap.parse_args()
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    s, ex, d = cfg["strategy"], cfg["execution"], cfg["data"]
    c = make_config(VARIANT, target_r=s["target_r"], max_hold_bars=s["max_hold_bars"])

    m5_last = pd.read_csv(ROOT / d["raw_dir"] / f"{d['symbol_file']}_m5.csv", usecols=["time"]).iloc[-1, 0]
    last_t = pd.to_datetime(m5_last, utc=True)
    start = last_t - pd.Timedelta(hours=args.lookback_hours)
    df = build_signals(ROOT / d["raw_dir"], d["symbol_file"], left=s["pivot_left"], right=s["pivot_right"],
                       max_age_days=s["max_pivot_age_days"], tolerance_atr=s["zone_tolerance_atr"],
                       min_pivots=s["min_zone_pivots"], max_width_atr=s["max_zone_width_atr"],
                       min_body_range_ratio=s["min_body_range_ratio"],
                       spread_points_multiplier=ex["spread_points_multiplier"], start_time=start)
    df = df.reset_index(drop=True)
    n = len(df)
    events = news_times(ROOT / d["processed_dir"] / "cpi_release_calendar.csv", start, last_t + pd.Timedelta(days=40))
    upcoming = events[(events > last_t) & (events < last_t + pd.Timedelta(hours=24))]

    result = {"variant": VARIANT, "last_closed_m5_open_utc": str(last_t),
              "data_note": "Waktu dalam UTC. Harga = bid; buy stop memakai ask (bid + spread).",
              "upcoming_news_24h_utc": [str(x) for x in upcoming], "setups": []}

    recent = np.flatnonzero(df["signal"].to_numpy() != 0)
    recent = recent[recent >= n - 1 - c.confirm_bars]  # sinyal yang masih bisa di-trigger
    for i in recent:
        row = df.iloc[i]
        direction = "LONG" if row.signal == 1 else "SHORT"
        atr5 = float(row.m5_atr14); atr15 = float(row.m15_atr14) if np.isfinite(row.m15_atr14) else atr5
        spread = float(df["spread_price"].iloc[-1])
        trig = float(row.high) + spread if direction == "LONG" else float(row.low)
        inval = float(row.zone_low) if direction == "LONG" else float(row.zone_high)
        buf = c.struct_buffer_m15_atr * atr15
        entry_est = trig + args.slippage if direction == "LONG" else trig - args.slippage
        stop = float(row.zone_low) - buf if direction == "LONG" else float(row.zone_high) + buf
        risk = max(abs(entry_est - stop), c.min_risk_m5_atr * atr5)
        stop = entry_est - risk if direction == "LONG" else entry_est + risk
        target = entry_est + c.target_r * risk if direction == "LONG" else entry_est - c.target_r * risk
        checks = {
            "session_ok": c.session_start_utc <= row.signal_time.hour < c.session_end_utc,
            "news_ok": not bool(news_blackout_mask(pd.Series([row.signal_time]), events, c.news_window_min)[0]),
            "cost_ok": (spread + 2 * args.slippage) / risk <= c.max_cost_to_risk,
            "risk_ok": risk <= c.max_risk_m5_atr * atr5,
        }
        status = "PENDING"
        for j in range(i + 1, min(i + c.confirm_bars, n - 1) + 1):
            b = df.iloc[j]
            if (direction == "LONG" and b.low < inval) or (direction == "SHORT" and b.high + b.spread_price > inval):
                status = "INVALIDATED (harga menembus sisi lain zona = fake)"
                break
            if (direction == "LONG" and b.high + b.spread_price >= trig) or (direction == "SHORT" and b.low <= trig):
                status = f"TRIGGERED pada candle {b.time}"
                break
        else:
            if i + c.confirm_bars <= n - 1:
                status = "EXPIRED (tidak ter-trigger dalam batas candle)"
        if not all(checks.values()):
            status = "FILTERED: " + ", ".join(k for k, v in checks.items() if not v)
        result["setups"].append({
            "signal_candle_utc": str(row.time), "direction": direction, "status": status,
            "zone": {"kind": row.zone_kind, "low": round(float(row.zone_low), 3), "high": round(float(row.zone_high), 3),
                     "pivots": int(row.zone_pivots), "timeframes": int(row.zone_timeframes)},
            "order": {"type": "BUY STOP" if direction == "LONG" else "SELL STOP",
                      "trigger_price": round(trig, 3), "stop_loss": round(stop, 3), "take_profit": round(target, 3),
                      "risk_usd_per_oz": round(risk, 3), "cancel_if_price_crosses": round(inval, 3),
                      "valid_for_m5_candles": c.confirm_bars},
            "trend": {"h4": "BULL" if row.h4_ema50 > row.h4_ema200 else "BEAR",
                      "h1": "BULL" if row.h1_ema20 > row.h1_ema50 else "BEAR"},
            "checks": checks})

    if not result["setups"]:
        last = df.iloc[-1]
        result["status"] = "NO_SETUP"
        result["context"] = {"close": float(last.close),
                             "h4_trend": "BULL" if last.h4_ema50 > last.h4_ema200 else "BEAR",
                             "h1_trend": "BULL" if last.h1_ema20 > last.h1_ema50 else "BEAR",
                             "nearby_zones": json.loads(last.current_zones_json or "[]")}
    out = ROOT / d["reports_dir"] / "snr_v2_live_signal.json"
    out.write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    print(json.dumps(result, indent=2, default=str))
    print(f"\nTersimpan: {out}\nUji di akun DEMO dulu. Ini bukan saran finansial.")


if __name__ == "__main__":
    main()
