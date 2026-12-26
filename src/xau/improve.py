"""Perbaikan SnR v2: filter anti-fake-candle, confluence Fibonacci, blackout news, dan stop struktural.

Semua fungsi bekerja di atas output ``build_signals`` (tidak mengubah logika zona asli) dan
hanya memakai informasi yang sudah tersedia pada ``signal_time`` (close candle M5 sinyal).

Ringkasan filter (bisa dinyalakan satu per satu untuk ablation):
- news      : blokir sinyal ±window menit dari rilis CPI (kalender BLS terverifikasi) dan
              perkiraan NFP (Jumat pertama setiap bulan, 12:00-14:30 UTC).
- session   : hanya sesi London + New York (default 07:00-17:00 UTC); hindari rollover
              dan jam sepi saat spread melebar.
- cost      : tolak setup bila (spread + 2*slippage) terlalu besar dibanding risiko.
- fib       : zona SnR harus overlap dengan golden pocket 0.5-0.786 dari swing H1 terakhir
              yang searah tren (swing dari pivot H1 terkonfirmasi).
- confirm   : entry bukan di open candle berikutnya, tetapi stop-entry saat harga menembus
              high (LONG) / low (SHORT) candle sinyal dalam N candle. Batal bila harga
              menembus sisi lain zona lebih dulu (indikasi fake candle).
- struct_sl : stop di luar zona + buffer ATR M15, bukan 1.5*ATR M5 dari entry.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from pathlib import Path

import numpy as np
import pandas as pd

from .data import add_indicators, load_bars
from .snr import confirmed_pivots


@dataclass
class ImproveConfig:
    # filter switches
    news: bool = False
    session: bool = False
    cost: bool = False
    fib: bool = False
    confirm: bool = False
    struct_sl: bool = False
    long_only: bool = False
    fomc: bool = False
    # parameters (ditetapkan di awal, bukan hasil optimasi)
    news_window_min: int = 60
    session_start_utc: int = 7
    session_end_utc: int = 17
    max_cost_to_risk: float = 0.15
    fib_low: float = 0.5
    fib_high: float = 0.786
    fib_min_swing_h1_atr: float = 2.0
    confirm_bars: int = 3
    struct_buffer_m15_atr: float = 0.5
    min_risk_m5_atr: float = 1.0
    max_risk_m5_atr: float = 4.0
    atr_stop_mult: float = 1.5
    target_r: float = 2.0
    max_hold_bars: int = 48
    fomc_post_min: int = 90
    # assumed slippage for the cost filter (dihitung dengan slippage skenario saat simulasi)
    name: str = field(default="custom")

    def to_dict(self):
        return asdict(self)


# ---------------------------------------------------------------- news calendar
def news_times(cpi_calendar_csv, start, end):
    """Waktu rilis (UTC) CPI dari kalender BLS + perkiraan NFP (Jumat pertama, 13:30 UTC)."""
    times = []
    path = Path(cpi_calendar_csv)
    if path.exists():
        cal = pd.read_csv(path, encoding="utf-8-sig")
        t = pd.to_datetime(cal["release_datetime_utc"], utc=True, errors="coerce").dropna()
        times.append(t)
    months = pd.date_range(pd.Timestamp(start).tz_convert(None).normalize().replace(day=1),
                           pd.Timestamp(end).tz_convert(None), freq="MS")
    nfp = []
    for m in months:
        first_friday = m + pd.Timedelta(days=(4 - m.weekday()) % 7)
        # 12:30 UTC (EDT) / 13:30 UTC (EST): pakai 13:00 sebagai tengah, window diperlebar di bawah
        nfp.append(first_friday + pd.Timedelta(hours=13))
    times.append(pd.Series(pd.to_datetime(nfp, utc=True)))
    return pd.concat(times, ignore_index=True).sort_values().reset_index(drop=True)


def news_blackout_mask(signal_time, events, window_min):
    """True bila signal_time berada di dalam ±window (NFP diberi +30 menit karena ketidakpastian DST)."""
    ev = np.sort(events.to_numpy(dtype="datetime64[ns]"))
    st = signal_time.to_numpy(dtype="datetime64[ns]")
    w = np.timedelta64(int(window_min) + 30, "m")
    pos = np.searchsorted(ev, st)
    prev_ev = ev[np.clip(pos - 1, 0, len(ev) - 1)]
    next_ev = ev[np.clip(pos, 0, len(ev) - 1)]
    near_prev = np.abs(st - prev_ev) <= w
    near_next = np.abs(next_ev - st) <= w
    return near_prev | near_next


# ---------------------------------------------------------------- FOMC calendar
# Tanggal pernyataan FOMC terjadwal + darurat 2020 (14:00 waktu New York; darurat 15 Mar 2020
# diumumkan Minggu 17:00 ET). Sumber: kalender federalreserve.gov. Diketik manual -> cek ulang
# sebelum dipakai untuk keputusan final.
FOMC_DATES_NY = [
    "2020-01-29 14:00", "2020-03-03 10:00", "2020-03-15 17:00", "2020-04-29 14:00", "2020-06-10 14:00",
    "2020-07-29 14:00", "2020-09-16 14:00", "2020-11-05 14:00", "2020-12-16 14:00",
    "2021-01-27 14:00", "2021-03-17 14:00", "2021-04-28 14:00", "2021-06-16 14:00", "2021-07-28 14:00",
    "2021-09-22 14:00", "2021-11-03 14:00", "2021-12-15 14:00",
    "2022-01-26 14:00", "2022-03-16 14:00", "2022-05-04 14:00", "2022-06-15 14:00", "2022-07-27 14:00",
    "2022-09-21 14:00", "2022-11-02 14:00", "2022-12-14 14:00",
    "2023-02-01 14:00", "2023-03-22 14:00", "2023-05-03 14:00", "2023-06-14 14:00", "2023-07-26 14:00",
    "2023-09-20 14:00", "2023-11-01 14:00", "2023-12-13 14:00",
    "2024-01-31 14:00", "2024-03-20 14:00", "2024-05-01 14:00", "2024-06-12 14:00", "2024-07-31 14:00",
    "2024-09-18 14:00", "2024-11-07 14:00", "2024-12-18 14:00",
    "2025-01-29 14:00", "2025-03-19 14:00", "2025-05-07 14:00", "2025-06-18 14:00", "2025-07-30 14:00",
    "2025-09-17 14:00", "2025-10-29 14:00", "2025-12-10 14:00",
    # 2026-2027: diverifikasi dari federalreserve.gov/monetarypolicy/fomccalendars.htm pada 2026-12-22.
    # 2027 masih tentatif menurut Fed; 2027-10-27 = Monetary Policy Strategy Meeting (tetap diblokir).
    "2026-01-28 14:00", "2026-03-18 14:00", "2026-04-29 14:00", "2026-06-17 14:00", "2026-07-29 14:00",
    "2026-09-16 14:00", "2026-10-28 14:00", "2026-12-09 14:00",
    "2027-01-27 14:00", "2027-03-17 14:00", "2027-04-28 14:00", "2027-06-09 14:00", "2027-07-28 14:00",
    "2027-09-15 14:00", "2027-10-27 14:00", "2027-11-17 14:00",
]


def fomc_times():
    t = pd.to_datetime(pd.Series(FOMC_DATES_NY)).dt.tz_localize("America/New_York").dt.tz_convert("UTC")
    return t.sort_values().reset_index(drop=True)


def fomc_blackout_mask(signal_time, events, hold_minutes, post_min):
    """True bila posisi yang dibuka pada signal_time masih bisa terbuka saat FOMC
    (signal dalam [event - hold, event + post])."""
    ev = np.sort(events.to_numpy(dtype="datetime64[ns]"))
    st = signal_time.to_numpy(dtype="datetime64[ns]")
    pos = np.searchsorted(ev, st)
    nxt = ev[np.clip(pos, 0, len(ev) - 1)]
    prv = ev[np.clip(pos - 1, 0, len(ev) - 1)]
    before = (nxt >= st) & (nxt - st <= np.timedelta64(int(hold_minutes), "m"))
    after = (prv <= st) & (st - prv <= np.timedelta64(int(post_min), "m"))
    return before | after


# ---------------------------------------------------------------- fibonacci context
def add_h1_swing_context(df, raw_dir, symbol_file="xauusdm", left=3, right=3):
    """Tambahkan pivot high/low H1 terkonfirmasi terakhir (kausal, via confirmed_at)."""
    h1 = add_indicators(load_bars(f"{raw_dir}/{symbol_file}_h1.csv"), "h1")
    piv = confirmed_pivots(h1, "h1", left, right)
    out = df.sort_values("signal_time").copy()
    for kind, tag in (("RESISTANCE", "swing_hi"), ("SUPPORT", "swing_lo")):
        p = piv.loc[piv["kind"] == kind, ["confirmed_at", "pivot_time", "price"]].rename(
            columns={"pivot_time": f"{tag}_time", "price": tag})
        out = pd.merge_asof(out, p.sort_values("confirmed_at"), left_on="signal_time",
                            right_on="confirmed_at", direction="backward", allow_exact_matches=True)
        out = out.drop(columns=["confirmed_at"])
    return out


def fib_confluence_mask(df, sig, cfg: ImproveConfig):
    """LONG: swing low lalu swing high (impuls naik); zona harus overlap golden pocket retracement.
    SHORT: simetris. Swing harus cukup besar (>= k * ATR H1)."""
    hi, lo = df["swing_hi"].to_numpy(float), df["swing_lo"].to_numpy(float)
    hi_t = df["swing_hi_time"].to_numpy("datetime64[ns]")
    lo_t = df["swing_lo_time"].to_numpy("datetime64[ns]")
    rng = hi - lo
    atr_h1 = df["h1_atr14"].to_numpy(float)
    zl, zh = df["zone_low"].to_numpy(float), df["zone_high"].to_numpy(float)
    big = np.isfinite(rng) & (rng >= cfg.fib_min_swing_h1_atr * atr_h1)
    # LONG pocket: hi - [fib_high, fib_low] * rng
    l_lo, l_hi = hi - cfg.fib_high * rng, hi - cfg.fib_low * rng
    long_ok = big & (lo_t < hi_t) & (zl <= l_hi) & (zh >= l_lo)
    # SHORT pocket: lo + [fib_low, fib_high] * rng
    s_lo, s_hi = lo + cfg.fib_low * rng, lo + cfg.fib_high * rng
    short_ok = big & (hi_t < lo_t) & (zl <= s_hi) & (zh >= s_lo)
    return np.where(sig == 1, long_ok, np.where(sig == -1, short_ok, False))


# ---------------------------------------------------------------- trade construction
def build_trades(df, cfg: ImproveConfig, *, slippage_usd, events=None):
    """Kembalikan kandidat trade (sebelum simulasi) beserta alasan penolakan per filter."""
    sig_all = df["signal"].to_numpy(int)
    idx = np.flatnonzero(sig_all != 0)
    idx = idx[idx + 1 < len(df)]
    sig = sig_all[idx]
    keep = np.ones(len(idx), bool)
    reasons = {}

    def apply(name, mask):
        nonlocal keep
        reasons[name] = int((keep & ~mask).sum())
        keep &= mask

    if cfg.long_only:
        apply("long_only", sig == 1)
    st = df["signal_time"].iloc[idx]
    if cfg.news and events is not None:
        apply("news", ~news_blackout_mask(st, events, cfg.news_window_min))
    if cfg.fomc:
        apply("fomc", ~fomc_blackout_mask(st, fomc_times(), 5 * cfg.max_hold_bars, cfg.fomc_post_min))
    if cfg.session:
        h = st.dt.hour.to_numpy()
        apply("session", (h >= cfg.session_start_utc) & (h < cfg.session_end_utc))
    if cfg.fib:
        apply("fib", fib_confluence_mask(df.iloc[idx], sig, cfg))

    op = df["open"].to_numpy(float); hi = df["high"].to_numpy(float)
    lo = df["low"].to_numpy(float); spr = df["spread_price"].to_numpy(float)
    atr5 = df["m5_atr14"].to_numpy(float); atr15 = df["m15_atr14"].to_numpy(float)
    zl = df["zone_low"].to_numpy(float); zh = df["zone_high"].to_numpy(float)
    n = len(df)

    entry_idx = idx + 1
    entry_px = np.full(len(idx), np.nan)
    stop_entry = np.zeros(len(idx), bool)
    if cfg.confirm:
        filled = np.zeros(len(idx), bool)
        trig = np.where(sig == 1, hi[idx], lo[idx])
        inval = np.where(sig == 1, zl[idx], zh[idx])
        for k in range(1, cfg.confirm_bars + 1):
            j = np.minimum(idx + k, n - 1)
            pending = ~filled & (idx + k < n)
            ask_hi, ask_op = hi[j] + spr[j], op[j] + spr[j]
            # invalidasi: menembus sisi lain zona (bid untuk LONG, ask untuk SHORT) => fake, batal
            invalid = np.where(sig == 1, lo[j] < inval, ask_hi > inval)
            trig_hit = np.where(sig == 1, ask_hi >= trig + spr[idx], lo[j] <= trig)
            # konservatif: bila invalidasi & trigger di candle yang sama, anggap batal
            fill_now = pending & trig_hit & ~invalid
            px = np.where(sig == 1, np.maximum(ask_op, trig + spr[idx]) + slippage_usd,
                          np.minimum(op[j], trig) - slippage_usd)
            entry_idx = np.where(fill_now, j, entry_idx)
            entry_px = np.where(fill_now, px, entry_px)
            filled |= fill_now
            cancel = pending & invalid & ~fill_now
            filled |= cancel  # tutup pending; entry_px tetap NaN
        stop_entry[:] = True
        apply("confirm", np.isfinite(entry_px))
    else:
        e = np.minimum(entry_idx, n - 1)
        entry_px = np.where(sig == 1, op[e] + spr[e] + slippage_usd, op[e] - slippage_usd)

    if cfg.struct_sl:
        buf = cfg.struct_buffer_m15_atr * np.nan_to_num(atr15[idx], nan=atr5[idx])
        stop = np.where(sig == 1, zl[idx] - buf, zh[idx] + buf)
        risk = np.where(sig == 1, entry_px - stop, stop - entry_px)
        # risk minimum agar stop tidak terlalu sempit; maksimum agar setup tidak terlalu lebar
        risk = np.maximum(risk, cfg.min_risk_m5_atr * atr5[idx])
        stop = np.where(sig == 1, entry_px - risk, entry_px + risk)
        apply("risk_cap", risk <= cfg.max_risk_m5_atr * atr5[idx])
    else:
        risk = cfg.atr_stop_mult * atr5[idx]
        stop = np.where(sig == 1, entry_px - risk, entry_px + risk)
    if cfg.cost:
        e = np.minimum(entry_idx, n - 1)
        apply("cost", (spr[e] + 2 * slippage_usd) / risk <= cfg.max_cost_to_risk)

    valid = keep & np.isfinite(entry_px) & np.isfinite(risk) & (risk > 0)
    target = np.where(sig == 1, entry_px + cfg.target_r * risk, entry_px - cfg.target_r * risk)
    cand = pd.DataFrame({"sig_idx": idx, "entry_idx": entry_idx, "dir": sig, "entry": entry_px,
                         "stop": stop, "target": target, "risk": risk, "stop_entry": stop_entry})
    return cand.loc[valid].reset_index(drop=True), reasons


def simulate_trades(df, cand, *, slippage_usd, max_hold_bars=48):
    """Simulasi barrier sama seperti simulate_vectorized, tetapi dengan entry/stop/target per trade.
    Untuk stop-entry: pada candle entry hanya stop yang dicek (konservatif), target mulai candle berikutnya."""
    cols = ["entry_time", "exit_time", "direction", "entry", "exit", "stop", "target", "exit_reason", "R",
            "zone_score", "zone_kind", "signal_time"]
    if cand.empty:
        return pd.DataFrame(columns=cols)
    n = len(df)
    e = cand["entry_idx"].to_numpy(int); d = cand["dir"].to_numpy(int)
    entry = cand["entry"].to_numpy(float); stop = cand["stop"].to_numpy(float)
    target = cand["target"].to_numpy(float); risk = cand["risk"].to_numpy(float)
    se = cand["stop_entry"].to_numpy(bool)
    idx = e[:, None] + np.arange(max_hold_bars)[None, :]
    inb = idx < n
    sidx = np.minimum(idx, n - 1)
    op = df["open"].to_numpy(float)[sidx]; hi = df["high"].to_numpy(float)[sidx]
    lo = df["low"].to_numpy(float)[sidx]; spr = df["spread_price"].to_numpy(float)[sidx]
    long = d[:, None] == 1
    first_col = np.zeros_like(inb); first_col[:, 0] = True
    # pada candle entry stop-entry, open sudah lewat => gunakan hanya high/low
    use_open = ~(se[:, None] & first_col)
    stop_hit = np.where(long, (use_open & (op <= stop[:, None])) | (lo <= stop[:, None]),
                        (use_open & (op + spr >= stop[:, None])) | (hi + spr >= stop[:, None])) & inb
    target_hit = np.where(long, (use_open & (op >= target[:, None])) | (hi >= target[:, None]),
                          (use_open & (op + spr <= target[:, None])) | (lo + spr <= target[:, None])) & inb
    target_hit &= ~(se[:, None] & first_col)
    hit = stop_hit | target_hit
    has = hit.any(axis=1)
    first = np.argmax(hit, axis=1)
    rows = np.arange(len(e))
    stop_first = stop_hit[rows, first]
    exit_idx = sidx[rows, first].copy()
    ho, hs = op[rows, first], spr[rows, first]
    gap_ok = use_open[rows, first]
    stop_px = np.where(d == 1, np.where(gap_ok & (ho <= stop), ho, stop) - slippage_usd,
                       np.where(gap_ok & (ho + hs >= stop), ho + hs, stop) + slippage_usd)
    target_px = np.where(d == 1, target - slippage_usd,
                         np.where(gap_ok & (ho + hs <= target), ho + hs, target) + slippage_usd)
    exit_px = np.where(stop_first, stop_px, target_px)
    reason = np.where(stop_first, "SL", "TP").astype(object)
    last = np.minimum(e + max_hold_bars - 1, n - 1)
    nh = ~has
    exit_idx[nh] = last[nh]
    lc = df["close"].to_numpy(float)[last]; ls = df["spread_price"].to_numpy(float)[last]
    exit_px[nh] = np.where(d[nh] == 1, lc[nh] - slippage_usd, lc[nh] + ls[nh] + slippage_usd)
    reason[nh] = "TIME"
    accepted, free = [], -1
    for j in np.argsort(e, kind="stable"):
        if e[j] > free:
            accepted.append(j)
            free = int(exit_idx[j])
    a = np.asarray(accepted, int)
    pnl = np.where(d[a] == 1, exit_px[a] - entry[a], entry[a] - exit_px[a])
    t = df["time"].to_numpy()
    si = cand["sig_idx"].to_numpy(int)[a]
    return pd.DataFrame({
        "entry_time": t[e[a]], "exit_time": t[exit_idx[a]],
        "direction": np.where(d[a] == 1, "LONG", "SHORT"),
        "entry": entry[a], "exit": exit_px[a], "stop": stop[a], "target": target[a],
        "exit_reason": reason[a], "R": pnl / risk[a],
        "zone_score": df["zone_score"].to_numpy()[si], "zone_kind": df["zone_kind"].to_numpy()[si],
        "signal_time": df["signal_time"].to_numpy()[si],
    })


VARIANTS = {
    "A_baseline": dict(),
    "B_news_session": dict(news=True, session=True),
    "C_cost": dict(cost=True),
    "D_fib": dict(fib=True),
    "E_confirm": dict(confirm=True),
    "F_struct_sl": dict(struct_sl=True),
    "G_confirm_structsl": dict(confirm=True, struct_sl=True),
    "H_all": dict(news=True, session=True, cost=True, fib=True, confirm=True, struct_sl=True),
    "I_all_no_fib": dict(news=True, session=True, cost=True, confirm=True, struct_sl=True),
    "J_all_long_only": dict(news=True, session=True, cost=True, fib=True, confirm=True, struct_sl=True,
                            long_only=True),
}


def make_config(name, **overrides):
    base = dict(VARIANTS[name]) if name in VARIANTS else {}
    base.update(overrides)
    return ImproveConfig(name=name, **base)
