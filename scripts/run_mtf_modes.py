"""Backtest DEVELOPMENT dua mode entry (scalping & intraday) di atas SnR v3. Holdout tetap terkunci.

Butuh cache sinyal dari run_snr_v2_ablation.py. Jalankan:
    python .\\scripts\\run_mtf_modes.py
Laporan: reports/mtf_modes_summary.csv, mtf_modes_annual.csv, mtf_modes_funnel.csv,
         mtf_modes_account.csv, mtf_trades_<mode>.csv
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from xau.metrics import summarize_trades, annual_report  # noqa: E402
from xau.improve import add_h1_swing_context, news_times  # noqa: E402
from xau.modes import MODES, build_mode_candidates, simulate_mode  # noqa: E402

CACHE = ROOT / "data" / "processed" / "snr_signals_dev_cache.pkl"
YEARS = list(range(2020, 2025))
PERIODS = {"development_2020_2024": ("2020", "2025"), "selection_2020_2022": ("2020", "2023"),
           "validation_2023_2024": ("2023", "2025")}


def account(r, risk_pct=1.0, capital=10_000.0):
    eq = capital * np.cumprod(1 + np.asarray(r, float) * risk_pct / 100)
    if not len(eq):
        return capital, 0.0
    peak = np.maximum.accumulate(np.r_[capital, eq])[1:]
    return float(eq[-1]), float(((eq - peak) / peak).min() * 100)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--modes", nargs="*", default=list(MODES))
    args = ap.parse_args()
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    ex, d, val = cfg["execution"], cfg["data"], cfg["validation"]
    dev_end = pd.Timestamp(val["development_end"], tz="UTC") + pd.Timedelta(days=1)
    if not CACHE.exists():
        sys.exit("Cache sinyal belum ada. Jalankan dulu: python .\\scripts\\run_snr_v2_ablation.py")
    df = pd.read_pickle(CACHE)
    df = df.loc[df["time"] < dev_end].reset_index(drop=True)
    assert df["time"].max() < pd.Timestamp(val["holdout_start"], tz="UTC"), "holdout bocor ke data"
    df = add_h1_swing_context(df, ROOT / d["raw_dir"], d["symbol_file"]).reset_index(drop=True)
    df = df.loc[df["time"] < dev_end].reset_index(drop=True)
    events = news_times(ROOT / d["processed_dir"] / "cpi_release_calendar.csv", df["time"].min(), dev_end)
    rep = dict(repetitions=val["bootstrap_repetitions"], confidence=val["bootstrap_confidence"],
               seed=val["bootstrap_seed"])
    out = ROOT / d["reports_dir"]

    summary, annual, funnel, acct = [], [], [], []
    for name in args.modes:
        mode = MODES[name]
        for slip in ex["slippage_usd_scenarios"]:
            slip = float(slip)
            cand, reasons = build_mode_candidates(df, mode, slippage_usd=slip, events=events)
            tr, skipped = simulate_mode(df, cand, mode, slippage_usd=slip)
            cutoff = dev_end - pd.Timedelta(minutes=5 * mode.max_hold_bars)
            tr = tr[(tr["entry_time"] < cutoff) & (tr["exit_time"] < dev_end)].reset_index(drop=True)
            for period, (a, b) in PERIODS.items():
                part = tr[(tr.entry_time >= pd.Timestamp(a, tz="UTC")) & (tr.entry_time < pd.Timestamp(b, tz="UTC"))]
                s = summarize_trades(part, label=name, **rep)
                s.update(period=period, slippage_usd=slip)
                summary.append(s)
            annual.append(annual_report(tr, years=YEARS).assign(strategy=name, slippage_usd=slip))
            funnel.append({"strategy": name, "slippage_usd": slip, **reasons, **skipped,
                           "candidates_after_filters": len(cand), "trades": len(tr)})
            final, dd = account(tr["R"])
            months = tr.set_index("entry_time")["R"].resample("ME").sum() if len(tr) else pd.Series(dtype=float)
            acct.append({"strategy": name, "slippage_usd": slip, "trades": len(tr),
                         "trades_per_month": len(tr) / 60, "return_pct_risk1": (final / 10_000 - 1) * 100,
                         "max_dd_pct_risk1": dd, "pct_months_positive": float((months > 0).mean() * 100),
                         "avg_hold_min": float((tr.exit_time - tr.entry_time).dt.total_seconds().mean() / 60)
                         if len(tr) else np.nan,
                         **{f"exit_{k}": int(v) for k, v in tr["exit_reason"].value_counts().items()}})
            if slip == 0.10:
                tr.to_csv(out / f"mtf_trades_{name}.csv", index=False)
            print(f"{name:13s} slip {slip:.2f}: {len(tr):4d} trade, exp {tr['R'].mean() if len(tr) else np.nan:+.3f}R")

    cols = ["strategy", "period", "slippage_usd", "trades", "win_rate_pct", "expectancy_R", "ci_low_R",
            "ci_high_R", "profit_factor", "net_R", "max_drawdown_R"]
    sm = pd.DataFrame(summary)[cols]
    sm.to_csv(out / "mtf_modes_summary.csv", index=False)
    pd.concat(annual, ignore_index=True).to_csv(out / "mtf_modes_annual.csv", index=False)
    pd.DataFrame(funnel).fillna(0).to_csv(out / "mtf_modes_funnel.csv", index=False)
    ac = pd.DataFrame(acct).fillna(0)
    ac.to_csv(out / "mtf_modes_account.csv", index=False)
    with pd.option_context("display.width", 250, "display.max_rows", 200):
        print("\n" + sm.round(3).to_string(index=False))
        print("\n" + ac.round(2).to_string(index=False))
    print("\nHOLDOUT SEALED: periode >= holdout_start tidak disimulasikan.")


if __name__ == "__main__":
    main()
