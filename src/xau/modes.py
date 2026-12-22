"""Dua mode entry di atas aturan SnR v3: SCALPING dan INTRADAY, masing-masing dengan multi timeframe.

Dasar (sama untuk kedua mode) = v3 terpilih dari ``run_snr_v3_optimize.py``:
zona SnR kausal (pivot M15/H1), rejection M5, tren H4 EMA50>EMA200 + H1 EMA20>EMA50, LONG-only,
sesi 12-17 UTC, blackout CPI/NFP/FOMC, filter biaya <= 20% risiko, stop-entry konfirmasi,
SL struktural di luar zona.

Yang ditambahkan per mode ("cara trading yang benar"):

SCALPING  — H1 (bias) -> M15 (setup) -> M5 (entry)
  * H1   : harga di atas EMA20 H1 (tren sedang aktif, bukan sekadar EMA bersilang).
  * M15  : EMA20 M15 > EMA50 M15 (momentum timeframe setup searah).
  * M5   : rejection di zona + buy stop di atas high candle sinyal, berlaku 3 candle (15 menit).
  * Kelola: SL zona - 0.25 ATR M15, target 1R, tahan maks 12 candle M5 (1 jam).
  * Risiko harian: maks 4 trade/hari, berhenti setelah rugi -2R di hari itu.

INTRADAY  — H4 (bias) -> H1 (zona/struktur) -> M15 (konfirmasi) -> M5 (eksekusi)
  * H4   : close H4 di atas EMA50 H4 (bias naik yang masih berjalan).
  * H1   : zona harus dikonfirmasi pivot H1 (zona multi-timeframe M15+H1).
  * M15  : close M15 terakhir di atas EMA20 M15 (pullback selesai di timeframe konfirmasi).
  * M5   : rejection + buy stop, berlaku 5 candle (v3).
  * Kelola: SL zona - 0.5 ATR M15, target 2R, ruang ke swing high H1 terakhir >= 1.5R
            (jangan beli tepat di bawah resistance), semua posisi ditutup 20:00 UTC (tanpa menginap).
  * Risiko harian: maks 2 trade/hari, berhenti setelah rugi -2R.

Semua kolom timeframe besar sudah di-align hanya dari candle yang SUDAH TUTUP (lihat
``align_closed_timeframe``), jadi filter MTF tidak mengintip masa depan. Parameter di atas
ditetapkan sebelum backtest; mode ini tidak dioptimasi.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .improve import build_trades, make_config

V3_BASE = dict(news=True, session=True, cost=True, confirm=True, struct_sl=True, long_only=True, fomc=True,
               session_start_utc=12, session_end_utc=17, max_cost_to_risk=0.20, confirm_bars=5,
               target_r=1.5, max_hold_bars=48)


@dataclass
class ModeConfig:
    name: str
    improve: dict
    mtf: str = "none"                 # none | scalping | intraday
    force_close_utc: tuple | None = None  # (jam, menit) tutup semua posisi
    max_trades_day: int | None = None
    daily_loss_r: float | None = None
    room_min_r: float | None = None   # jarak minimal ke swing high H1 (dalam R)
    description: str = field(default="")

    @property
    def target_r(self):
        return self.improve["target_r"]

    @property
    def max_hold_bars(self):
        return self.improve["max_hold_bars"]


MODES = {
    "v3_reference": ModeConfig("v3_reference", dict(V3_BASE), description="v3 apa adanya (pembanding)"),
    "scalping": ModeConfig(
        "scalping",
        {**V3_BASE, "confirm_bars": 3, "target_r": 1.0, "max_hold_bars": 12, "struct_buffer_m15_atr": 0.25,
         "min_risk_m5_atr": 0.75, "max_risk_m5_atr": 3.0},
        mtf="scalping", max_trades_day=4, daily_loss_r=2.0,
        description="H1 bias -> M15 setup -> M5 entry; target 1R, maks 1 jam"),
    "intraday": ModeConfig(
        "intraday",
        {**V3_BASE, "confirm_bars": 5, "target_r": 2.0, "max_hold_bars": 96},
        mtf="intraday", force_close_utc=(20, 0), max_trades_day=2, daily_loss_r=2.0, room_min_r=1.5,
        description="H4 bias -> H1 zona -> M15 konfirmasi -> M5 eksekusi; target 2R, tutup 20:00 UTC"),
}


def mtf_mask(df, sig_idx, mode: ModeConfig):
    """Filter multi timeframe pada candle sinyal (semua kolom HTF dari candle yang sudah tutup)."""
    r = df.iloc[sig_idx]
    d = r["signal"].to_numpy(int)
    long = d == 1
    if mode.mtf == "scalping":
        h1_ok = np.where(long, r["h1_close"] > r["h1_ema20"], r["h1_close"] < r["h1_ema20"])
        m15_ok = np.where(long, r["m15_ema20"] > r["m15_ema50"], r["m15_ema20"] < r["m15_ema50"])
        return {"mtf_h1_value": h1_ok, "mtf_m15_trend": m15_ok}
    if mode.mtf == "intraday":
        h4_ok = np.where(long, r["h4_close"] > r["h4_ema50"], r["h4_close"] < r["h4_ema50"])
        h1_zone = r["zone_timeframes"].to_numpy(int) >= 2
        m15_ok = np.where(long, r["m15_close"] > r["m15_ema20"], r["m15_close"] < r["m15_ema20"])
        return {"mtf_h4_value": h4_ok, "mtf_h1_zone": h1_zone, "mtf_m15_confirm": m15_ok}
    return {}


def room_mask(df, cand, min_r):
    """Ruang ke swing high H1 terkonfirmasi terakhir (LONG) / swing low (SHORT) >= min_r * risk.
    Bila harga sudah di atas swing tersebut (tidak ada resistance H1 di atas), dianggap lolos."""
    si = cand["sig_idx"].to_numpy(int)
    d = cand["dir"].to_numpy(int)
    entry, risk = cand["entry"].to_numpy(float), cand["risk"].to_numpy(float)
    hi = df["swing_hi"].to_numpy(float)[si]
    lo = df["swing_lo"].to_numpy(float)[si]
    room = np.where(d == 1, hi - entry, entry - lo)
    blocked = np.isfinite(room) & (room > 0) & (room < min_r * risk)
    return ~blocked


def build_mode_candidates(df, mode: ModeConfig, *, slippage_usd, events=None):
    cfg = make_config(mode.name, **mode.improve)
    cand, reasons = build_trades(df, cfg, slippage_usd=slippage_usd, events=events)
    keep = np.ones(len(cand), bool)
    for name, m in mtf_mask(df, cand["sig_idx"].to_numpy(int), mode).items():
        m = np.asarray(m, bool)
        reasons[name] = int((keep & ~m).sum())
        keep &= m
    if mode.room_min_r is not None:
        m = room_mask(df, cand, mode.room_min_r)
        reasons["room_to_h1_swing"] = int((keep & ~m).sum())
        keep &= m
    return cand.loc[keep].reset_index(drop=True), reasons


def simulate_mode(df, cand, mode: ModeConfig, *, slippage_usd):
    """Simulasi berurutan di candle M5: satu posisi sekaligus, batas harian, dan tutup paksa.

    Aturan eksekusi sama dengan ``simulate_trades`` (LONG keluar di bid, SHORT di ask; candle
    stop-entry hanya mengecek stop; bila stop & target kena di candle yang sama => stop).
    Return (trades, skipped) dengan skipped = jumlah kandidat yang ditolak aturan harian.
    """
    cols = ["entry_time", "exit_time", "direction", "entry", "exit", "stop", "target", "exit_reason", "R",
            "risk", "zone_score", "zone_kind", "signal_time"]
    skipped = {"daily_max_trades": 0, "daily_loss_stop": 0, "after_force_close": 0}
    if cand.empty:
        return pd.DataFrame(columns=cols), skipped
    n = len(df)
    t = df["time"].to_numpy("datetime64[ns]")
    op = df["open"].to_numpy(float); hi = df["high"].to_numpy(float)
    lo = df["low"].to_numpy(float); cl = df["close"].to_numpy(float)
    spr = df["spread_price"].to_numpy(float)
    bar = np.timedelta64(5, "m")
    order = np.argsort(cand["entry_idx"].to_numpy(int), kind="stable")
    rows, busy = [], -1
    day_key, day_trades, day_r = None, 0, 0.0
    for j in order:
        c = cand.iloc[j]
        e, d = int(c["entry_idx"]), int(c["dir"])
        if e <= busy or e >= n:
            continue
        day = t[e].astype("datetime64[D]")
        if day != day_key:
            day_key, day_trades, day_r = day, 0, 0.0
        if mode.max_trades_day is not None and day_trades >= mode.max_trades_day:
            skipped["daily_max_trades"] += 1
            continue
        if mode.daily_loss_r is not None and day_r <= -mode.daily_loss_r:
            skipped["daily_loss_stop"] += 1
            continue
        end = min(e + mode.max_hold_bars - 1, n - 1)
        if mode.force_close_utc is not None:
            h, m = mode.force_close_utc
            fc = day + np.timedelta64(h * 60 + m, "m")
            last_ok = int(np.searchsorted(t, fc - bar, side="right")) - 1  # candle yang tutup <= fc
            if last_ok < e:
                skipped["after_force_close"] += 1
                continue
            end = min(end, last_ok)
        entry, stop, target, risk = float(c["entry"]), float(c["stop"]), float(c["target"]), float(c["risk"])
        s = slice(e, end + 1)
        o, h_, l_, sp = op[s], hi[s], lo[s], spr[s]
        first = np.zeros(len(o), bool); first[0] = True
        use_open = ~(bool(c["stop_entry"]) & first)
        if d == 1:
            stop_hit = (use_open & (o <= stop)) | (l_ <= stop)
            tgt_hit = (use_open & (o >= target)) | (h_ >= target)
        else:
            stop_hit = (use_open & (o + sp >= stop)) | (h_ + sp >= stop)
            tgt_hit = (use_open & (o + sp <= target)) | (l_ + sp <= target)
        if bool(c["stop_entry"]):
            tgt_hit[0] = False
        hit = stop_hit | tgt_hit
        if hit.any():
            k = int(np.argmax(hit))
            x = e + k
            gap = use_open[k]
            if stop_hit[k]:
                reason = "SL"
                if d == 1:
                    px = (o[k] if gap and o[k] <= stop else stop) - slippage_usd
                else:
                    px = (o[k] + sp[k] if gap and o[k] + sp[k] >= stop else stop) + slippage_usd
            else:
                reason = "TP"
                if d == 1:
                    px = target - slippage_usd
                else:
                    px = (o[k] + sp[k] if gap and o[k] + sp[k] <= target else target) + slippage_usd
        else:
            x = end
            reason = "EOD" if (mode.force_close_utc is not None and end < e + mode.max_hold_bars - 1
                               and end < n - 1) else "TIME"
            px = cl[x] - slippage_usd if d == 1 else cl[x] + spr[x] + slippage_usd
        pnl = px - entry if d == 1 else entry - px
        R = pnl / risk
        rows.append({"entry_time": t[e], "exit_time": t[x], "direction": "LONG" if d == 1 else "SHORT",
                     "entry": entry, "exit": px, "stop": stop, "target": target, "exit_reason": reason, "R": R,
                     "risk": risk, "zone_score": df["zone_score"].iat[int(c["sig_idx"])],
                     "zone_kind": df["zone_kind"].iat[int(c["sig_idx"])],
                     "signal_time": df["signal_time"].iat[int(c["sig_idx"])]})
        busy = x
        day_trades += 1
        day_r += R
    out = pd.DataFrame(rows, columns=cols)
    for col in ("entry_time", "exit_time"):
        out[col] = pd.to_datetime(out[col], utc=True)
    return out, skipped
