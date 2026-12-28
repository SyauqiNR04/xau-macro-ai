"""Riset v4: trend following dua arah (BUY dan SELL) di H4 — protokol di docs/v4-trend-h4-research.md.

Hanya data DEVELOPMENT 2020–2024. Holdout tetap disegel. Strategi beku tidak diubah.
    python .\\scripts\\research_v4_trend_h4.py            (backtest)
    python .\\scripts\\research_v4_trend_h4.py --count    (hanya jumlah sinyal, tanpa hasil)
"""
from __future__ import annotations

import json
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
from research_v4_circuit_breaker import PERIODS  # noqa: E402
from research_v4_sweep_fvg import load_dev  # noqa: E402
from xau.data import add_indicators, load_bars  # noqa: E402
from xau.metrics import expectancy_bootstrap_ci  # noqa: E402
from xau.modes import MODES, build_mode_candidates, simulate_mode  # noqa: E402

VARIANTS = {"H4 20/10": (20, 10), "H4 55/20": (55, 20)}   # candle H4: masuk / keluar (angka klasik Turtle)
STOP_ATR = 2.0
RISK_PCT = 1.0
H4 = pd.Timedelta(hours=4)


def h4_signals(h4, n_in, n_out):
    """Keputusan memakai candle H4 yang sudah tutup dan puncak/dasar candle-candle SEBELUMNYA."""
    out = pd.DataFrame({"at": h4["time"] + H4, "atr": h4["h4_atr14"]})
    c = h4["close"]
    up, down = h4["h4_ema50"] > h4["h4_ema200"], h4["h4_ema50"] < h4["h4_ema200"]
    warm = np.arange(len(h4)) >= 200
    out["enter"] = np.where(warm & up & (c > h4["high"].shift(1).rolling(n_in).max()), 1,
                            np.where(warm & down & (c < h4["low"].shift(1).rolling(n_in).min()), -1, 0))
    out["exit_long"] = c < h4["low"].shift(1).rolling(n_out).min()
    out["exit_short"] = c > h4["high"].shift(1).rolling(n_out).max()
    return out


def simulate(m5, sig, slip, swap_year=0.0):
    """Satu posisi sekaligus. Masuk/keluar di pembukaan M5 setelah candle H4 tutup; stop loss dicek tiap candle M5.
    Harga data = bid; BUY masuk di ask, SELL keluar di ask. Celah harga melewati SL dihitung di harga pembukaan."""
    t = m5["time"].to_numpy("datetime64[ns]")
    o, h, l, sp = (m5[x].to_numpy(float) for x in ("open", "high", "low", "spread_price"))
    at = np.searchsorted(t, sig["at"].to_numpy("datetime64[ns]"), side="left")
    ent, atr = sig["enter"].to_numpy(int), sig["atr"].to_numpy(float)
    xl, xs = sig["exit_long"].to_numpy(bool), sig["exit_short"].to_numpy(bool)
    rows, k, free = [], 0, -1
    while k < len(sig):
        d, i = ent[k], int(at[k])
        if d == 0 or i >= len(t) or i <= free or not np.isfinite(atr[k]):
            k += 1
            continue
        entry = o[i] + sp[i] + slip if d == 1 else o[i] - slip
        risk = STOP_ATR * atr[k]
        stop = entry - d * risk
        ex = np.flatnonzero((xl if d == 1 else xs)[k + 1:])
        j = int(at[k + 1 + ex[0]]) if len(ex) else len(t)
        j = max(j, i + 1)
        hit = np.flatnonzero(l[i:j] <= stop if d == 1 else h[i:j] + sp[i:j] >= stop)
        if len(hit):
            x, why = i + int(hit[0]), "SL"
            raw = o[x] if d == 1 else o[x] + sp[x]
            px = (min(raw, stop) if d == 1 else max(raw, stop)) if x > i else stop
        elif j < len(t):
            x, why = j, "TREN HABIS"
            px = o[x] if d == 1 else o[x] + sp[x]
        else:
            break                                   # posisi masih terbuka di akhir data: tidak dihitung
        px -= d * slip
        years = (t[x] - t[i]) / np.timedelta64(365, "D")
        r = (d * (px - entry) - swap_year * entry * years) / risk
        rows.append({"entry_time": t[i], "exit_time": t[x], "direction": "LONG" if d == 1 else "SHORT", "entry": entry,
                     "exit": px, "stop": stop, "risk": risk, "exit_reason": why, "R": r, "i": i, "x": x})
        free = x
        k += 1
    tr = pd.DataFrame(rows)
    for c in ("entry_time", "exit_time"):
        tr[c] = pd.to_datetime(tr[c], utc=True)
    return tr


def stats(tr, m5):
    """Saldo compounding; drawdown dihitung termasuk rugi mengambang di tengah posisi."""
    t = m5["time"].to_numpy("datetime64[ns]")
    lo, hi, sp = (m5[x].to_numpy(float) for x in ("low", "high", "spread_price"))
    a = np.searchsorted(t, tr.entry_time.to_numpy("datetime64[ns]"))
    b = np.searchsorted(t, tr.exit_time.to_numpy("datetime64[ns]"))
    eq = peak = 1.0
    dd = 0.0
    for i, x, e, rk, r, s in zip(a, b, tr.entry, tr.risk, tr.R, tr.direction):
        if x > i:                                   # candle keluar tidak ikut; hasil akhirnya dihitung lewat R
            good, bad = ((hi[i:x] - e), (lo[i:x] - e)) if s == "LONG" else ((e - lo[i:x] - sp[i:x]), (e - hi[i:x] - sp[i:x]))
            top = np.maximum.accumulate(np.r_[peak, eq * (1 + good / rk * RISK_PCT / 100)])
            low = eq * (1 + bad / rk * RISK_PCT / 100)
            dd = max(dd, float((1 - low / top[:-1]).max()))
            peak = max(peak, float(top[-1]))
        eq *= 1 + r * RISK_PCT / 100
        peak = max(peak, eq)
        dd = max(dd, 1 - eq / peak)
    R = tr.R.to_numpy(float)
    streak = mx = 0
    for v in R:
        streak = streak + 1 if v <= 0 else 0
        mx = max(mx, streak)
    return {"trades": len(R), "win_rate": float((R > 0).mean()), "exp_R": float(R.mean()), "return_pct": (eq - 1) * 100,
            "dd_pct": dd * 100, "rugi_beruntun": mx, "hari_tahan": float((tr.exit_time - tr.entry_time).dt.total_seconds().mean() / 86400)}


def main():
    df, _, events, end = load_dev()
    h4 = load_bars(ROOT / "data" / "raw" / "xauusdm_h4.csv")
    h4 = add_indicators(h4.loc[h4["time"] + H4 <= end].reset_index(drop=True), "h4")
    assert h4["time"].max() < end and df["time"].max() < end, "holdout bocor ke data"
    sig = {n: h4_signals(h4, *p) for n, p in VARIANTS.items()}
    if "--count" in sys.argv:
        for n, s in sig.items():
            tr = simulate(df, s, 0.10)
            print(n, "posisi:", tr.direction.value_counts().to_dict(), "| SL rata-rata USD per tahun:",
                  tr.groupby(tr.entry_time.dt.year).risk.mean().round(1).to_dict())
        return
    base = MODES["v3_reference"]
    both = replace(base, improve={**base.improve, "long_only": False})
    rows, ci, year = [], {}, []
    for label, slip, swap in (("normal 0.10", 0.10, 0.0), ("slippage 0.20", 0.20, 0.0), ("0.20 + swap 5%/th", 0.20, 0.05)):
        S = {n: simulate(df, s, slip, swap) for n, s in sig.items()}
        if swap == 0:
            for n, m in (("v3 BELI", base), ("v3 BELI+SELL", both)):
                c, _ = build_mode_candidates(df, m, slippage_usd=slip, events=events)
                S[n], _ = simulate_mode(df, c, m, slippage_usd=slip)
        for n, tr in S.items():
            parts = {p: tr[(tr.entry_time >= pd.Timestamp(a, tz="UTC")) & (tr.entry_time < pd.Timestamp(b, tz="UTC"))]
                     for p, (a, b) in PERIODS.items()}
            parts.update({"BUY": tr[tr.direction == "LONG"], "SELL": tr[tr.direction == "SHORT"]})
            rows += [{"varian": n, "biaya": label, "bagian": p, **stats(q.reset_index(drop=True), df)} for p, q in parts.items() if len(q)]
            if label.startswith("normal"):
                b = expectancy_bootstrap_ci(tr.R.to_numpy(float), repetitions=10000, confidence=0.99, seed=20261228)
                ci[n] = (float(b["ci_low_R"]), float(b["ci_high_R"]))
                year += [{"varian": n, "tahun": int(y), "R": float(g.R.sum())} for y, g in tr.groupby(tr.entry_time.dt.year)]
    t = pd.DataFrame(rows)

    def g(v, p, k, lab="normal 0.10"):
        return float(t[(t.varian == v) & (t.bagian == p) & (t.biaya == lab)][k].iloc[0])
    verdict = {}
    for n in VARIANTS:
        checks = {"1_min_100_trade": g(n, "2020-2024", "trades") >= 100,
                  "2_BUY_dan_SELL_untung": g(n, "BUY", "exp_R") > 0 and g(n, "SELL", "exp_R") > 0,
                  "3_untung_di_dua_periode": g(n, "2020-2022", "exp_R") > 0 and g(n, "2023-2024", "exp_R") > 0,
                  "4_batas_bawah_CI99_di_atas_0": ci[n][0] > 0,
                  "5_untung_saat_biaya_buruk": g(n, "2020-2024", "exp_R", "0.20 + swap 5%/th") > 0,
                  "6_drawdown_maks_15pct": g(n, "2020-2024", "dd_pct") <= 15}
        verdict[n] = {"checks": checks, "passed": all(checks.values())}
    t.to_csv(ROOT / "reports" / "v4_trend_h4.csv", index=False)
    (ROOT / "reports" / "v4_trend_h4_verdict.json").write_text(json.dumps(verdict, indent=2), encoding="utf-8")
    print(t.round(3).to_string(index=False))
    print("\nCI 99%:", {k: tuple(round(x, 3) for x in v) for k, v in ci.items()})
    print(pd.DataFrame(year).pivot(index="varian", columns="tahun", values="R").round(1).to_string())
    print("\nVERDICT:", json.dumps(verdict, indent=2), "\nHOLDOUT SEALED. Hanya development 2020-2024.")


if __name__ == "__main__":
    main()
