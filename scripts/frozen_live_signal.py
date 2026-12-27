"""Pemindai live untuk strategi BEKU (frozen_strategies.yaml) — UJI DEMO / forward test, tidak membuka order.

Memakai fungsi yang sama dengan backtest (build_signals, build_trades, filter MTF, simulate_mode),
jadi aturan live = aturan yang diuji. Output: reports/frozen_live_signal.json (dibaca bot/agen nanti).

Jalankan setelah data diperbarui dari MT5:
    python .\\src\\download_intraday_mt5.py
    python .\\scripts\\frozen_live_signal.py
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from xau.snr import build_signals  # noqa: E402
from xau.improve import (add_h1_swing_context, fomc_blackout_mask, fomc_times,  # noqa: E402
                         make_config, news_blackout_mask, news_times)
from xau.modes import MODES, build_mode_candidates, mtf_mask, room_mask, simulate_mode  # noqa: E402


def trend(a, b):
    return "BULL" if a > b else "BEAR"


def bias_context(row):
    return {"h4": {"ema50_vs_ema200": trend(row.h4_ema50, row.h4_ema200), "close_vs_ema50": trend(row.h4_close, row.h4_ema50)},
            "h1": {"ema20_vs_ema50": trend(row.h1_ema20, row.h1_ema50), "close_vs_ema20": trend(row.h1_close, row.h1_ema20)},
            "m15": {"ema20_vs_ema50": trend(row.m15_ema20, row.m15_ema50), "close_vs_ema20": trend(row.m15_close, row.m15_ema20)},
            "close": round(float(row.close), 3)}


def scan_mode(df, mode, events, slip, now_day):
    c = make_config(mode.name, **mode.improve)
    n = len(df)
    # trade hari ini menurut simulasi yang sama dengan backtest (untuk batas harian)
    cand, _ = build_mode_candidates(df, mode, slippage_usd=slip, events=events)
    tr, _ = simulate_mode(df, cand, mode, slippage_usd=slip)
    today = tr[tr["entry_time"].dt.normalize() == now_day] if len(tr) else tr
    last_time = df["time"].iloc[-1]
    trades = []
    for _, t in today.iterrows():
        held = int(((t.exit_time - t.entry_time) / pd.Timedelta(minutes=5))) + 1
        # simulate_mode menutup posisi yang belum selesai di candle terakhir sebagai TIME: itu masih TERBUKA
        is_open = t.exit_reason == "TIME" and t.exit_time == last_time and held < mode.max_hold_bars
        trades.append({"entry_time_utc": str(t.entry_time), "direction": t.direction,
                       "entry": round(float(t.entry), 3), "stop_loss": round(float(t.stop), 3),
                       "take_profit": round(float(t.target), 3), "open": bool(is_open),
                       "exit_time_utc": None if is_open else str(t.exit_time),
                       "exit": None if is_open else round(float(t.exit), 3),
                       "exit_reason": None if is_open else t.exit_reason,
                       "R": None if is_open else round(float(t.R), 3),
                       "unrealized_R": round(float(t.R), 3) if is_open else None})
    closed_r = sum(x["R"] for x in trades if x["R"] is not None)
    out = {"mode": mode.name, "description": mode.description,
           "today": {"trades": int(len(today)), "realized_R_closed": round(float(closed_r), 3),
                     "max_trades_day": mode.max_trades_day, "daily_loss_r": mode.daily_loss_r},
           "trades_today": trades,
           "setups": []}
    if mode.max_trades_day is not None and len(today) >= mode.max_trades_day:
        out["day_blocked"] = "batas trade harian tercapai"
    if mode.daily_loss_r is not None and len(today) and today["R"].sum() <= -mode.daily_loss_r:
        out["day_blocked"] = "batas rugi harian tercapai"
    fired = {int(k): v for k, v in zip(cand["sig_idx"], cand.index)}

    recent = np.flatnonzero(df["signal"].to_numpy() != 0)
    recent = recent[recent >= n - 1 - c.confirm_bars]
    for i in recent:
        row = df.iloc[i]
        d = int(row.signal)
        spread = float(df["spread_price"].iloc[-1])
        atr5 = float(row.m5_atr14)
        atr15 = float(row.m15_atr14) if np.isfinite(row.m15_atr14) else atr5
        trig = float(row.high) + spread if d == 1 else float(row.low)
        inval = float(row.zone_low) if d == 1 else float(row.zone_high)
        entry = trig + slip if d == 1 else trig - slip
        stop = float(row.zone_low) - c.struct_buffer_m15_atr * atr15 if d == 1 else float(row.zone_high) + c.struct_buffer_m15_atr * atr15
        risk = max(abs(entry - stop), c.min_risk_m5_atr * atr5)
        stop = entry - risk if d == 1 else entry + risk
        target = entry + c.target_r * risk if d == 1 else entry - c.target_r * risk
        st = pd.Series([row.signal_time])
        checks = {"long_only_ok": (d == 1) or not c.long_only,
                  "session_ok": c.session_start_utc <= row.signal_time.hour < c.session_end_utc,
                  "news_ok": not bool(news_blackout_mask(st, events, c.news_window_min)[0]),
                  "fomc_ok": not bool(fomc_blackout_mask(st, fomc_times(), 5 * c.max_hold_bars, c.fomc_post_min)[0]),
                  "cost_ok": (spread + 2 * slip) / risk <= c.max_cost_to_risk,
                  "risk_ok": risk <= c.max_risk_m5_atr * atr5}
        for name, m in mtf_mask(df, np.array([i]), mode).items():
            checks[name] = bool(np.asarray(m)[0])
        if mode.room_min_r is not None:
            est = pd.DataFrame({"sig_idx": [i], "dir": [d], "entry": [entry], "risk": [risk]})
            checks["room_to_h1_swing"] = bool(room_mask(df, est, mode.room_min_r)[0])
        status = "PENDING"
        if i in fired:
            k = fired[i]
            entry, stop, target, risk = (float(cand.at[k, x]) for x in ("entry", "stop", "target", "risk"))
            status = f"TRIGGERED pada candle {df['time'].iloc[int(cand.at[k, 'entry_idx'])]}"
        else:
            for j in range(i + 1, min(i + c.confirm_bars, n - 1) + 1):
                b = df.iloc[j]
                if (d == 1 and b.low < inval) or (d == -1 and b.high + b.spread_price > inval):
                    status = "INVALIDATED (harga menembus sisi lain zona)"
                    break
            else:
                if i + c.confirm_bars <= n - 1:
                    status = "EXPIRED"
        if not all(checks.values()):
            status = "FILTERED: " + ", ".join(k for k, v in checks.items() if not v)
        elif out.get("day_blocked") and status == "PENDING":
            status = "BLOCKED: " + out["day_blocked"]
        out["setups"].append({
            "signal_candle_utc": str(row.time), "direction": "LONG" if d == 1 else "SHORT", "status": status,
            "zone": {"kind": row.zone_kind, "low": round(float(row.zone_low), 3), "high": round(float(row.zone_high), 3),
                     "pivots": int(row.zone_pivots), "timeframes": int(row.zone_timeframes)},
            "order": {"type": "BUY STOP" if d == 1 else "SELL STOP", "trigger_price": round(trig, 3),
                      "entry_est": round(entry, 3), "stop_loss": round(stop, 3), "take_profit": round(target, 3),
                      "risk_usd_per_oz": round(risk, 3), "cancel_if_price_crosses": round(inval, 3),
                      "valid_for_m5_candles": c.confirm_bars, "max_hold_m5_candles": mode.max_hold_bars,
                      "force_close_utc": list(mode.force_close_utc) if mode.force_close_utc else None},
            "checks": checks})
    return out


SELL_WATCH = replace(MODES["v3_reference"], name="sell_watch",
                     improve={**MODES["v3_reference"].improve, "long_only": False},
                     description="Pantauan SELL (cermin v3 saat H4 dan H1 turun); simulasi, tanpa order")


def scan_sell_watch(df, events, slip, now_day) -> dict:
    """Pantauan SELL: aturan v3 yang dicerminkan. Hasilnya disimpan di luar ``strategies``, jadi tidak pernah
    sampai ke eksekutor, jurnal forward test, atau akun lain."""
    sell = df.copy()
    sell["signal"] = np.where(sell["signal"].to_numpy(int) == -1, -1, 0)
    return scan_mode(sell, SELL_WATCH, events, slip, now_day)


def run_scan(slippage: float = 0.10, lookback_hours: float = 24.0, write: bool = True) -> dict:
    """Pindai data M5 terbaru untuk semua strategi beku. Dipakai juga oleh bot Telegram."""
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    frozen = yaml.safe_load((ROOT / "frozen_strategies.yaml").read_text(encoding="utf-8"))
    s, ex, d = cfg["strategy"], cfg["execution"], cfg["data"]
    m5_last = pd.read_csv(ROOT / d["raw_dir"] / f"{d['symbol_file']}_m5.csv", usecols=["time"]).iloc[-1, 0]
    last_t = pd.to_datetime(m5_last, utc=True)
    start = last_t - pd.Timedelta(hours=lookback_hours)
    df = build_signals(ROOT / d["raw_dir"], d["symbol_file"], left=s["pivot_left"], right=s["pivot_right"],
                       max_age_days=s["max_pivot_age_days"], tolerance_atr=s["zone_tolerance_atr"],
                       min_pivots=s["min_zone_pivots"], max_width_atr=s["max_zone_width_atr"],
                       min_body_range_ratio=s["min_body_range_ratio"],
                       spread_points_multiplier=ex["spread_points_multiplier"], start_time=start)
    df = df.loc[df["signal_time"] > start].reset_index(drop=True)
    df = add_h1_swing_context(df, ROOT / d["raw_dir"], d["symbol_file"]).reset_index(drop=True)
    events = news_times(ROOT / d["processed_dir"] / "cpi_release_calendar.csv", start, last_t + pd.Timedelta(days=40))
    upcoming = events[(events > last_t) & (events < last_t + pd.Timedelta(hours=48))]
    fomc = fomc_times()
    warnings = []
    if fomc.max() < last_t + pd.Timedelta(days=60):
        warnings.append("Kalender FOMC hampir/sudah habis: perbarui FOMC_DATES_NY")
    cpi_max = pd.read_csv(ROOT / d["processed_dir"] / "cpi_release_calendar.csv", encoding="utf-8-sig",
                          usecols=["release_datetime_utc"]).iloc[:, 0].pipe(pd.to_datetime, utc=True).max()
    if cpi_max < last_t + pd.Timedelta(days=60):
        warnings.append("Kalender CPI hampir/sudah habis: jalankan scripts/update_cpi_schedule.py")
    if pd.Timestamp.now(tz="UTC") - last_t > pd.Timedelta(minutes=30):
        warnings.append(f"Data M5 terakhir {last_t} sudah lebih dari 30 menit; perbarui dari MT5")

    last = df.iloc[-1]
    result = {"frozen_id": frozen["frozen_id"], "last_closed_m5_open_utc": str(last_t),
              "note": "Waktu UTC. Harga = bid; buy stop memakai ask (bid + spread). Uji DEMO. Bukan saran finansial.",
              "warnings": warnings, "bias": bias_context(last),
              "nearby_zones": json.loads(last.current_zones_json or "[]"),
              "upcoming_news_48h_utc": [str(x) for x in upcoming],
              "next_fomc_utc": str(fomc[fomc > last_t].min()) if (fomc > last_t).any() else None,
              "strategies": {}}
    now_day = last_t.normalize()
    for role, spec in frozen["strategies"].items():
        result["strategies"][role] = scan_mode(df, MODES[spec["mode"]], events, slippage, now_day)
    for role, spec in frozen["strategies"].items():
        result["strategies"][role]["role_label"] = spec.get("role", role)
    try:
        result["sell_watch"] = scan_sell_watch(df, events, slippage, now_day)
    except Exception as e:  # pantauan tidak boleh mengganggu strategi beku
        result["sell_watch"] = {"error": f"{type(e).__name__}: {e}"}
    if write:
        out = ROOT / d["reports_dir"] / "frozen_live_signal.json"
        out.write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--slippage", type=float, default=0.10)
    ap.add_argument("--lookback-hours", type=float, default=24.0)
    args = ap.parse_args()
    result = run_scan(args.slippage, args.lookback_hours)
    print(json.dumps(result, indent=2, default=str))
    print(f"\nTersimpan: {ROOT / 'reports' / 'frozen_live_signal.json'}")


if __name__ == "__main__":
    main()
