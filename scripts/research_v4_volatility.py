"""Riset v4: filter volatilitas untuk v3 — protokol di docs/v4-volatility-research.md (ditetapkan sebelum hasil).

Hanya data DEVELOPMENT 2020–2024. Holdout tetap disegel. Strategi beku tidak diubah.
    python .\\scripts\\research_v4_volatility.py
Laporan: reports/v4_volatility_variants.csv, reports/v4_volatility_annual.csv, reports/v4_volatility_verdict.json
"""
from __future__ import annotations

import json
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from xau.improve import add_h1_swing_context, news_times  # noqa: E402
from xau.metrics import expectancy_bootstrap_ci  # noqa: E402
from xau.modes import MODES, build_mode_candidates, simulate_mode  # noqa: E402

CACHE = ROOT / "data" / "processed" / "snr_signals_dev_cache.pkl"
MODE = "v3_reference"
YEARS = list(range(2020, 2025))
VARIANTS = {"A1.5": ("a", 1.5), "A2.0": ("a", 2.0), "A2.5": ("a", 2.5),
            "B1.5": ("b", 1.5), "B1.8": ("b", 1.8), "B2.2": ("b", 2.2), "AB": ("ab", None)}
SEL = ("2020", "2023")
VAL = ("2023", "2025")


def vol_features(df: pd.DataFrame) -> pd.DataFrame:
    """Fitur kausal per candle M5 (nilai tersedia saat candle itu tutup)."""
    day = df["time"].dt.normalize()
    rng = df.groupby(day)["high"].cummax() - df.groupby(day)["low"].cummin()
    out = pd.DataFrame(index=df.index)
    out["range_vs_atr_h4"] = rng / df["h4_atr14"]
    med = df["h1_atr14"].rolling(5760, min_periods=1000).median().shift(1)  # 20 hari x 288 candle M5
    out["atr_ratio"] = df["h1_atr14"] / med
    return out


def keep_mask(feat_at_sig: pd.DataFrame, variant: str) -> np.ndarray:
    kind, th = VARIANTS[variant]
    a = feat_at_sig["range_vs_atr_h4"].to_numpy(float)
    b = feat_at_sig["atr_ratio"].to_numpy(float)
    if kind == "a":
        bad = a >= th
    elif kind == "b":
        bad = b >= th
    else:
        bad = (a >= 2.0) | (b >= 1.8)
    return ~np.nan_to_num(bad, nan=False).astype(bool)


def stats(tr: pd.DataFrame, a: str, b: str) -> dict:
    p = tr[(tr.entry_time >= pd.Timestamp(a, tz="UTC")) & (tr.entry_time < pd.Timestamp(b, tz="UTC"))]
    r = p["R"].to_numpy(float)
    eq = np.cumsum(r) if len(r) else np.array([0.0])
    dd = float((np.maximum.accumulate(np.r_[0, eq]) - np.r_[0, eq]).max())
    ci = expectancy_bootstrap_ci(r, repetitions=5000, confidence=0.90, seed=20261226)
    lo, hi = ci["ci_low_R"], ci["ci_high_R"]
    return {"trades": len(r), "expectancy_R": float(r.mean()) if len(r) else np.nan, "net_R": float(r.sum()),
            "win_rate": float((r > 0).mean()) if len(r) else np.nan, "max_dd_R": dd, "ci90_lo": lo, "ci90_hi": hi}


def run(df, feat, events, slip, variant, dev_end):
    mode = MODES[MODE]
    cand, _ = build_mode_candidates(df, mode, slippage_usd=slip, events=events)
    if variant != "BASE":
        f = feat.iloc[cand["sig_idx"].to_numpy(int)].reset_index(drop=True)
        cand = cand.loc[keep_mask(f, variant)].reset_index(drop=True)
    tr, _ = simulate_mode(df, cand, mode, slippage_usd=slip)
    cutoff = dev_end - pd.Timedelta(minutes=5 * mode.max_hold_bars)
    return tr[(tr["entry_time"] < cutoff) & (tr["exit_time"] < dev_end)].reset_index(drop=True)


def main():
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    d, val = cfg["data"], cfg["validation"]
    dev_end = pd.Timestamp(val["development_end"], tz="UTC") + pd.Timedelta(days=1)
    df = pd.read_pickle(CACHE)
    df = df.loc[df["time"] < dev_end].reset_index(drop=True)
    assert df["time"].max() < pd.Timestamp(val["holdout_start"], tz="UTC"), "holdout bocor ke data"
    df = add_h1_swing_context(df, ROOT / d["raw_dir"], d["symbol_file"])
    df = df.loc[df["time"] < dev_end].reset_index(drop=True)
    events = news_times(ROOT / d["processed_dir"] / "cpi_release_calendar.csv", df["time"].min(), dev_end)
    feat = vol_features(df)

    rows, annual, trades = [], [], {}
    for slip in (0.10, 0.20):
        for v in ["BASE", *VARIANTS]:
            tr = run(df, feat, events, slip, v, dev_end)
            trades[(v, slip)] = tr
            for period, (a, b) in {"selection_2020_2022": SEL, "validation_2023_2024": VAL,
                                   "development_2020_2024": ("2020", "2025")}.items():
                rows.append({"variant": v, "slippage": slip, "period": period, **stats(tr, a, b)})
            if slip == 0.10:
                for y in YEARS:
                    annual.append({"variant": v, "year": y, **stats(tr, str(y), str(y + 1))})
            print(f"slip {slip:.2f} {v:5s}: {len(tr):4d} trade, exp {tr['R'].mean():+.3f}R, net {tr['R'].sum():+.1f}R")

    t = pd.DataFrame(rows)
    an = pd.DataFrame(annual)
    out = ROOT / "reports"
    t.to_csv(out / "v4_volatility_variants.csv", index=False)
    an.to_csv(out / "v4_volatility_annual.csv", index=False)

    # --- pemilihan (2020–2022 saja) ---
    def g(v, slip, period, k):
        return float(t[(t.variant == v) & (t.slippage == slip) & (t.period == period)][k].iloc[0])

    base_sel_n, base_sel_e = g("BASE", 0.10, "selection_2020_2022", "trades"), g("BASE", 0.10, "selection_2020_2022", "expectancy_R")
    eligible = [v for v in VARIANTS if g(v, 0.10, "selection_2020_2022", "trades") >= 0.6 * base_sel_n
                and g(v, 0.10, "selection_2020_2022", "expectancy_R") > base_sel_e]
    verdict = {"protocol": "docs/v4-volatility-research.md", "baseline_selection_expectancy": base_sel_e,
               "eligible_variants": eligible}
    if not eligible:
        verdict.update(chosen=None, passed=False, reason="tidak ada varian yang mengalahkan baseline di 2020-2022")
    else:
        ch = max(eligible, key=lambda v: g(v, 0.10, "selection_2020_2022", "expectancy_R"))
        P = "validation_2023_2024"
        c1 = g(ch, 0.10, P, "expectancy_R") - g("BASE", 0.10, P, "expectancy_R")
        c2 = g(ch, 0.10, P, "net_R") - g("BASE", 0.10, P, "net_R")
        c3 = g(ch, 0.20, P, "expectancy_R") - g("BASE", 0.20, P, "expectancy_R")
        yb = an[an.variant == "BASE"].set_index("year")["expectancy_R"]
        yc = an[an.variant == ch].set_index("year")["expectancy_R"]
        years_ok = int((yc >= yb).sum())
        checks = {"1_expectancy_gain_ge_0.05": c1 >= 0.05, "2_net_R_not_lower": c2 >= 0,
                  "3_better_at_slip_0.20": c3 > 0, "4_years_ok_ge_4of5": years_ok >= 4}
        verdict.update(chosen=ch, validation_expectancy_gain=c1, validation_net_R_diff=c2,
                       validation_gain_slip020=c3, years_ok=years_ok, checks=checks,
                       passed=all(checks.values()))
    (out / "v4_volatility_verdict.json").write_text(json.dumps(verdict, indent=2, default=float), encoding="utf-8")

    with pd.option_context("display.width", 200, "display.max_rows", 200, "display.float_format", "{:.3f}".format):
        print("\n" + t[t.slippage == 0.10].drop(columns="slippage").to_string(index=False))
        print("\nPer tahun (slip 0.10, expectancy R):")
        print(an.pivot(index="variant", columns="year", values="expectancy_R").to_string())
    print("\nVERDICT:", json.dumps(verdict, indent=2, default=float))
    print("\nHOLDOUT SEALED. Hanya development 2020-2024.")


if __name__ == "__main__":
    main()
