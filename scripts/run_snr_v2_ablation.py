"""Ablation SnR v2 — DEVELOPMENT SAJA (holdout tetap terkunci).

Membandingkan baseline dengan tiap perbaikan (news/session, cost, fib, confirm, struct_sl)
pada 3 skenario slippage. Periode development dibagi dua agar pemilihan varian tidak
hanya bergantung pada satu rentang:
  - selection  : 2020-01-01 .. 2022-12-31  (dipakai memilih varian)
  - validation : 2023-01-01 .. 2024-12-31  (dipakai mengecek, bukan mengoptimasi)

Jalankan:
    python .\\scripts\\run_snr_v2_ablation.py            # bangun sinyal (lambat) lalu ablation
    python .\\scripts\\run_snr_v2_ablation.py --cache    # pakai cache sinyal bila ada
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from xau.snr import build_signals  # noqa: E402
from xau.metrics import summarize_trades, annual_report  # noqa: E402
from xau.improve import (VARIANTS, make_config, build_trades, simulate_trades,  # noqa: E402
                         add_h1_swing_context, news_times)

CACHE = ROOT / "data" / "processed" / "snr_signals_dev_cache.pkl"
SPLITS = {"selection_2020_2022": ("2020-01-01", "2023-01-01"),
          "validation_2023_2024": ("2023-01-01", "2025-01-01")}


def load_signals(cfg, use_cache):
    if use_cache and CACHE.exists():
        print(f"Memakai cache sinyal: {CACHE}")
        return pd.read_pickle(CACHE)
    s, ex, d, val = cfg["strategy"], cfg["execution"], cfg["data"], cfg["validation"]
    dev_end = pd.Timestamp(val["development_end"], tz="UTC") + pd.Timedelta(days=1)
    t0 = time.time()
    # end_time = akhir development => loop zona tidak pernah menyentuh holdout
    df = build_signals(ROOT / d["raw_dir"], d["symbol_file"], left=s["pivot_left"], right=s["pivot_right"],
                       max_age_days=s["max_pivot_age_days"], tolerance_atr=s["zone_tolerance_atr"],
                       min_pivots=s["min_zone_pivots"], max_width_atr=s["max_zone_width_atr"],
                       min_body_range_ratio=s["min_body_range_ratio"],
                       spread_points_multiplier=ex["spread_points_multiplier"], end_time=dev_end)
    print(f"build_signals selesai dalam {time.time() - t0:.0f} detik")
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    df.to_pickle(CACHE)
    return df


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", action="store_true", help="pakai cache sinyal development bila ada")
    ap.add_argument("--variants", nargs="*", default=list(VARIANTS))
    args = ap.parse_args()
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    s, ex, d, val = cfg["strategy"], cfg["execution"], cfg["data"], cfg["validation"]
    dev_end = pd.Timestamp(val["development_end"], tz="UTC") + pd.Timedelta(days=1)
    dev_cutoff = dev_end - pd.Timedelta(minutes=5 * s["max_hold_bars"])

    df = load_signals(cfg, args.cache)
    df = df.loc[df["time"] < dev_end].reset_index(drop=True)
    df = add_h1_swing_context(df, ROOT / d["raw_dir"], d["symbol_file"], s["pivot_left"], s["pivot_right"])
    events = news_times(ROOT / d["processed_dir"] / "cpi_release_calendar.csv", df["time"].min(), dev_end)

    rep = dict(repetitions=val["bootstrap_repetitions"], confidence=val["bootstrap_confidence"],
               seed=val["bootstrap_seed"])
    summary, annual, funnel = [], [], []
    for name in args.variants:
        for slip in ex["slippage_usd_scenarios"]:
            c = make_config(name, atr_stop_mult=s["atr_stop_mult"], target_r=s["target_r"],
                            max_hold_bars=s["max_hold_bars"])
            cand, reasons = build_trades(df, c, slippage_usd=float(slip), events=events)
            tr = simulate_trades(df, cand, slippage_usd=float(slip), max_hold_bars=c.max_hold_bars)
            tr["entry_time"] = pd.to_datetime(tr["entry_time"], utc=True)
            tr["exit_time"] = pd.to_datetime(tr["exit_time"], utc=True)
            tr = tr[(tr["entry_time"] < dev_cutoff) & (tr["exit_time"] < dev_end)]
            funnel.append({"variant": name, "slippage_usd": slip, "candidates": int((df["signal"] != 0).sum()),
                           **{f"removed_{k}": v for k, v in reasons.items()}, "trades": len(tr)})
            row = summarize_trades(tr, label=name, **rep)
            row.update(period="development_2020_2024", slippage_usd=slip)
            summary.append(row)
            for split, (a, b) in SPLITS.items():
                part = tr[(tr["entry_time"] >= pd.Timestamp(a, tz="UTC")) & (tr["entry_time"] < pd.Timestamp(b, tz="UTC"))]
                r = summarize_trades(part, label=name, **rep)
                r.update(period=split, slippage_usd=slip)
                summary.append(r)
            annual.append(annual_report(tr, years=range(2020, 2025)).assign(variant=name, slippage_usd=slip))
            if slip == 0.10:
                tr.to_csv(ROOT / d["reports_dir"] / f"snr_v2_trades_{name}.csv", index=False)
        print(f"selesai: {name}")

    out = ROOT / d["reports_dir"]
    sm = pd.DataFrame(summary)[["strategy", "period", "slippage_usd", "trades", "win_rate_pct", "expectancy_R",
                                "ci_low_R", "ci_high_R", "profit_factor", "net_R", "max_drawdown_R"]]
    sm.to_csv(out / "snr_v2_ablation_summary.csv", index=False)
    pd.concat(annual, ignore_index=True).to_csv(out / "snr_v2_ablation_annual.csv", index=False)
    pd.DataFrame(funnel).to_csv(out / "snr_v2_filter_funnel.csv", index=False)
    with pd.option_context("display.width", 200, "display.max_rows", 200):
        print(sm[sm.slippage_usd == 0.10].round(3).to_string(index=False))
    print("HOLDOUT SEALED: periode >= holdout_start tidak disimulasikan.")


if __name__ == "__main__":
    main()
