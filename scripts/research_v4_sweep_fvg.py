"""Riset v4: liquidity sweep dan FVG sebagai pengganti pemicu entry v3.

Protokol di docs/v4-sweep-fvg-research.md (ditetapkan sebelum hasil). Hanya data DEVELOPMENT 2020–2024.
Holdout tetap disegel. Strategi beku tidak diubah.
    python .\\scripts\\research_v4_sweep_fvg.py            (backtest)
    python .\\scripts\\research_v4_sweep_fvg.py --count    (hanya jumlah sinyal, tanpa hasil)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
from research_v4_circuit_breaker import PERIODS, account  # noqa: E402
from research_v4_volatility import CACHE  # noqa: E402
from xau.data import add_indicators, load_bars  # noqa: E402
from xau.improve import add_h1_swing_context, news_times  # noqa: E402
from xau.metrics import expectancy_bootstrap_ci  # noqa: E402
from xau.snr import confirmed_pivots  # noqa: E402
from xau.modes import MODES, build_mode_candidates, simulate_mode  # noqa: E402

RECLAIM_BARS = 3        # candle M5 untuk menutup kembali di atas low lama (termasuk candle penembus)
GAP_MIN_ATR = 0.25      # ukuran celah minimal, dalam ATR M15
GAP_BODY = 0.55         # badan candle pendorong / rentangnya (sama dengan candle momentum v3)
GAP_LIFE_BARS = 288     # umur celah: 24 jam candle M5
RISK_PCT = 1.0


def _with_signals(df, hits, kind):
    """hits: {indeks candle: (batas bawah, batas atas)}. Arah hanya BELI, saat H4 dan H1 naik."""
    out = df.copy()
    sig = np.zeros(len(df), int)
    lo, hi = np.full(len(df), np.nan), np.full(len(df), np.nan)
    for i, (a, b) in hits.items():
        sig[i], lo[i], hi[i] = 1, a, b
    sig[~(df["h4_bull"].to_numpy(bool) & df["h1_bull"].to_numpy(bool))] = 0
    out["signal"], out["zone_low"], out["zone_high"], out["zone_kind"] = sig, lo, hi, kind
    out["zone_score"] = out["zone_pivots"] = out["zone_timeframes"] = 1
    return out


def sweep_signals(df):
    """Low swing terakhir (M15 atau H1) ditembus untuk pertama kali, lalu candle M5 menutup kembali di atasnya."""
    hits = _sweep_hits(df, "m15_lo") if "m15_lo" in df else {}
    hits.update(_sweep_hits(df, "swing_lo"))   # bila bersamaan, low H1 yang dipakai
    return _with_signals(df, hits, "SWEEP")


def add_m15_low(df, m15):
    """Low swing M15 terakhir yang sudah terkonfirmasi saat candle M5 tutup."""
    p = confirmed_pivots(m15, "m15", 3, 3)
    p = p.loc[p["kind"] == "SUPPORT", ["confirmed_at", "pivot_time", "price"]].sort_values("confirmed_at")
    p = p.rename(columns={"pivot_time": "m15_lo_time", "price": "m15_lo"})
    return pd.merge_asof(df, p, left_on="signal_time", right_on="confirmed_at").drop(columns="confirmed_at")


def _sweep_hits(df, col):
    lv = df[col].to_numpy(float)
    tm = df[f"{col}_time"].to_numpy("datetime64[ns]")
    low, close = df["low"].to_numpy(float), df["close"].to_numpy(float)
    start = np.flatnonzero(np.r_[True, tm[1:] != tm[:-1]])
    hits = {}
    for a, b in zip(start, np.r_[start[1:], len(df)]):
        if not np.isfinite(lv[a]):
            continue
        br = np.flatnonzero(low[a:b] < lv[a])
        if not len(br):
            continue
        f = a + int(br[0])
        for i in range(f, min(f + RECLAIM_BARS, b)):
            if close[i] > lv[a]:
                hits[i] = (float(low[f:i + 1].min()), float(lv[a]))
                break
    return hits


def fvg_signals(df, m15):
    """Celah naik tiga candle M15; sinyal saat harga pertama kali kembali ke celah dan ditolak di M5."""
    h, l = m15["high"].to_numpy(float), m15["low"].to_numpy(float)
    o, c = m15["open"].to_numpy(float), m15["close"].to_numpy(float)
    atr = m15["m15_atr14"].to_numpy(float)
    k = np.arange(2, len(m15))
    bottom, top = h[k - 2], l[k]
    mid = k - 1
    push = (c[mid] > o[mid]) & ((c[mid] - o[mid]) >= GAP_BODY * np.maximum(h[mid] - l[mid], 1e-9))
    ok = np.isfinite(atr[k]) & (top - bottom >= GAP_MIN_ATR * atr[k]) & (top > bottom) & push
    ready = (m15["time"] + pd.Timedelta(minutes=15)).to_numpy("datetime64[ns]")[k]
    t = df["time"].to_numpy("datetime64[ns]")
    lo, cl, op = (df[x].to_numpy(float) for x in ("low", "close", "open"))
    wick, atr5 = df["lower_wick"].to_numpy(float), df["m5_atr14"].to_numpy(float)
    reject = (wick >= np.maximum(np.abs(cl - op) * 1.2, 0.15 * atr5)) | df["bull_momentum"].to_numpy(bool)
    hits = {}
    for j in np.flatnonzero(ok):             # urut waktu: bila bertabrakan, celah terbaru yang dipakai
        a = int(np.searchsorted(t, ready[j], side="left"))
        s = slice(a, min(a + GAP_LIFE_BARS, len(df)))
        dead = cl[s] < bottom[j]
        good = (lo[s] <= top[j]) & reject[s] & ~dead
        if not good.any():
            continue
        g = int(np.argmax(good))
        if not dead[:g].any():
            hits[a + g] = (float(bottom[j]), float(top[j]))
    return _with_signals(df, hits, "FVG")


def load_dev():
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    d, val = cfg["data"], cfg["validation"]
    end = pd.Timestamp(val["development_end"], tz="UTC") + pd.Timedelta(days=1)
    df = pd.read_pickle(CACHE)
    df = df.loc[df["time"] < end].reset_index(drop=True)
    df = add_h1_swing_context(df, ROOT / d["raw_dir"], d["symbol_file"]).reset_index(drop=True)
    m15 = load_bars(ROOT / d["raw_dir"] / f"{d['symbol_file']}_m15.csv")
    m15 = add_indicators(m15.loc[m15["time"] < end].reset_index(drop=True), "m15")
    for x in (df, m15):
        assert x["time"].max() < pd.Timestamp(val["holdout_start"], tz="UTC"), "holdout bocor ke data"
    events = news_times(ROOT / d["processed_dir"] / "cpi_release_calendar.csv", df["time"].min(), end)
    return df, m15, events, end


def main():
    df, m15, events, end = load_dev()
    mode = MODES["v3_reference"]
    data = {"v3": df, "sweep": sweep_signals(add_m15_low(df, m15)), "fvg": fvg_signals(df, m15)}
    if "--count" in sys.argv:
        for n, x in data.items():
            c, _ = build_mode_candidates(x, mode, slippage_usd=0.10, events=events)
            print(f"{n}: {int((x['signal'] == 1).sum())} sinyal BELI, {len(c)} kandidat setelah semua filter")
        return
    rows, year, ci = [], [], {}
    for slip in (0.10, 0.20):
        for n, x in data.items():
            c, _ = build_mode_candidates(x, mode, slippage_usd=slip, events=events)
            tr, _ = simulate_mode(x, c, mode, slippage_usd=slip)
            tr = tr[(tr.entry_time < end - pd.Timedelta(hours=4)) & (tr.exit_time < end)].reset_index(drop=True)
            for p, (a, b) in PERIODS.items():
                q = tr[(tr.entry_time >= pd.Timestamp(a, tz="UTC")) & (tr.entry_time < pd.Timestamp(b, tz="UTC"))]
                rows.append({"varian": n, "slippage": slip, "periode": p, **account(q, RISK_PCT)})
            if slip == 0.10:
                b = expectancy_bootstrap_ci(tr["R"].to_numpy(float), repetitions=5000, confidence=0.975, seed=20261228)
                ci[n] = (float(b["ci_low_R"]), float(b["ci_high_R"]))
                year += [{"varian": n, "tahun": int(y), "exp_R": float(g.R.mean())} for y, g in tr.groupby(tr.entry_time.dt.year)]
    t = pd.DataFrame(rows)

    def g(v, p, k, s=0.10):
        return float(t[(t.varian == v) & (t.periode == p) & (t.slippage == s)][k].iloc[0])
    verdict = {}
    for n in ("sweep", "fvg"):
        checks = {"1_min_100_trade": g(n, "2020-2024", "trades") >= 100,
                  "2_batas_bawah_CI_di_atas_0": ci[n][0] > 0,
                  "3_return_per_dd_di_atas_v3_dua_periode": all(g(n, p, "return_per_dd") > g("v3", p, "return_per_dd")
                                                              for p in ("2020-2022", "2023-2024")),
                  "4_untung_di_slippage_0.20": g(n, "2020-2024", "exp_R", 0.20) > 0}
        verdict[n] = {"checks": checks, "passed": all(checks.values())}
    t.to_csv(ROOT / "reports" / "v4_sweep_fvg.csv", index=False)
    (ROOT / "reports" / "v4_sweep_fvg_verdict.json").write_text(json.dumps(verdict, indent=2), encoding="utf-8")
    print(t.round(3).to_string(index=False))
    print("\nCI 97,5% (slippage 0,10):", {k: tuple(round(x, 3) for x in v) for k, v in ci.items()})
    print(pd.DataFrame(year).pivot(index="varian", columns="tahun", values="exp_R").round(3).to_string())
    print("\nVERDICT:", json.dumps(verdict, indent=2), "\nHOLDOUT SEALED. Hanya development 2020-2024.")


if __name__ == "__main__":
    main()
