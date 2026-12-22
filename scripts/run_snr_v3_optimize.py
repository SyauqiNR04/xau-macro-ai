"""Optimasi SnR v3 di atas aturan v2 (I_all_no_fib) — DEVELOPMENT SAJA, holdout tetap terkunci.

Protokol (ditulis sebelum melihat hasil grid):
  1. Grid parameter kecil di sekitar v2 (lihat GRID). Semua filter v2 tetap menyala.
  2. Pemilihan hanya memakai selection 2020-2022, slippage USD 0.10, objektif = expectancy R
     dengan syarat minimal MIN_TRADES_PER_YEAR trade/tahun (hindari varian yang menang karena sedikit trade).
  3. Validation 2023-2024 dilihat SEKALI untuk konfigurasi terpilih (tidak dipakai memilih).
  4. Walk-forward anchored (pilih ulang tiap tahun hanya dari tahun-tahun sebelumnya) untuk 2022, 2023,
     2024 => estimasi jujur performa *prosedur* optimasi, termasuk bias best-of-N.
  5. Konfigurasi terpilih diuji ulang pada slippage 0.05 / 0.10 / 0.20.

Jalankan (butuh cache sinyal dari run_snr_v2_ablation.py):
    python .\\scripts\\run_snr_v3_optimize.py
"""
from __future__ import annotations

import itertools
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from xau.metrics import summarize_trades, annual_report  # noqa: E402
from xau.improve import make_config, build_trades, simulate_trades, news_times  # noqa: E402

CACHE = ROOT / "data" / "processed" / "snr_signals_dev_cache.pkl"
SLIP_SELECT = 0.10
MIN_TRADES_PER_YEAR = 50
BASE = "I_all_no_fib"
GRID = {
    "target_r": [1.5, 2.0, 2.5, 3.0],
    "max_hold_bars": [48, 96],
    "confirm_bars": [2, 3, 5],
    "max_cost_to_risk": [0.10, 0.15, 0.20],
    "session": [(7, 17), (7, 12), (12, 17)],
    "long_only": [False, True],
    "fomc": [False, True],
}
V2 = dict(target_r=2.0, max_hold_bars=48, confirm_bars=3, max_cost_to_risk=0.15, session=(7, 17),
          long_only=False, fomc=False)
YEARS = list(range(2020, 2025))


def cfg_id(p):
    s = p["session"]
    return (f"tr{p['target_r']}_h{p['max_hold_bars']}_cb{p['confirm_bars']}_c{p['max_cost_to_risk']}"
            f"_s{s[0]}-{s[1]}_{'L' if p['long_only'] else 'LS'}_{'F' if p['fomc'] else 'nF'}")


def run(df, events, p, slip, dev_end, dev_cutoff):
    q = dict(p)
    s0, s1 = q.pop("session")
    c = make_config(BASE, session_start_utc=s0, session_end_utc=s1, **q)
    cand, reasons = build_trades(df, c, slippage_usd=slip, events=events)
    tr = simulate_trades(df, cand, slippage_usd=slip, max_hold_bars=c.max_hold_bars)
    tr["entry_time"] = pd.to_datetime(tr["entry_time"], utc=True)
    tr["exit_time"] = pd.to_datetime(tr["exit_time"], utc=True)
    cutoff = dev_end - pd.Timedelta(minutes=5 * c.max_hold_bars)
    tr = tr[(tr["entry_time"] < min(cutoff, dev_cutoff)) & (tr["exit_time"] < dev_end)].reset_index(drop=True)
    return tr, reasons


def year_stats(tr):
    y = tr["entry_time"].dt.year
    out = {}
    for yr in YEARS:
        r = tr.loc[y == yr, "R"].to_numpy(float)
        out[yr] = (len(r), float(r.sum()))
    return out


def pick(grid_df, years):
    """Pilih konfigurasi dengan expectancy tertinggi pada `years` (n >= MIN per tahun)."""
    n = sum(grid_df[f"n_{y}"] for y in years)
    s = sum(grid_df[f"sumR_{y}"] for y in years)
    exp = s / n.replace(0, np.nan)
    ok = n >= MIN_TRADES_PER_YEAR * len(years)
    exp = exp.where(ok)
    return exp.idxmax(), exp


def main():
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    s, ex, d, val = cfg["strategy"], cfg["execution"], cfg["data"], cfg["validation"]
    dev_end = pd.Timestamp(val["development_end"], tz="UTC") + pd.Timedelta(days=1)
    dev_cutoff = dev_end - pd.Timedelta(minutes=5 * s["max_hold_bars"])
    if not CACHE.exists():
        sys.exit("Cache sinyal belum ada. Jalankan dulu: python .\\scripts\\run_snr_v2_ablation.py")
    df = pd.read_pickle(CACHE)
    df = df.loc[df["time"] < dev_end].reset_index(drop=True)
    assert df["time"].max() < pd.Timestamp(val["holdout_start"], tz="UTC"), "holdout bocor ke data"
    events = news_times(ROOT / d["processed_dir"] / "cpi_release_calendar.csv", df["time"].min(), dev_end)
    rep = dict(repetitions=val["bootstrap_repetitions"], confidence=val["bootstrap_confidence"],
               seed=val["bootstrap_seed"])
    out = ROOT / d["reports_dir"]

    keys = list(GRID)
    combos = [dict(zip(keys, v)) for v in itertools.product(*GRID.values())]
    print(f"{len(combos)} konfigurasi x slippage {SLIP_SELECT}")
    rows, t0 = [], time.time()
    for i, p in enumerate(combos):
        tr, _ = run(df, events, p, SLIP_SELECT, dev_end, dev_cutoff)
        ys = year_stats(tr)
        row = {"config": cfg_id(p), **{k: (f"{v[0]}-{v[1]}" if k == "session" else v) for k, v in p.items()},
               "trades": len(tr), "expectancy_R": float(tr["R"].mean()) if len(tr) else np.nan}
        for yr, (n, sr) in ys.items():
            row[f"n_{yr}"], row[f"sumR_{yr}"] = n, sr
        rows.append(row)
        if (i + 1) % 50 == 0:
            print(f"  {i + 1}/{len(combos)}  ({time.time() - t0:.0f} dtk)")
    grid = pd.DataFrame(rows).set_index("config")
    sel_years, val_years = [2020, 2021, 2022], [2023, 2024]
    best, exp_sel = pick(grid, sel_years)
    _, exp_val = pick(grid, val_years)
    grid["exp_selection"], grid["exp_validation"] = exp_sel, exp_val
    grid["rank_selection"] = grid["exp_selection"].rank(ascending=False)
    grid.sort_values("exp_selection", ascending=False).to_csv(out / "snr_v3_grid.csv")
    v2_id = cfg_id(V2)
    print(f"\nTerpilih (selection 2020-2022): {best}")
    print(f"v2 di grid: {v2_id}  exp_sel={grid.loc[v2_id, 'exp_selection']:.3f}")

    # ---- walk-forward anchored: pilih dari tahun sebelumnya, uji 1 tahun berikutnya
    wf = []
    for test_year in [2022, 2023, 2024]:
        train = [y for y in YEARS if y < test_year]
        b, _ = pick(grid, train)
        for name, cid in (("v3_walkforward", b), ("v2_frozen", v2_id)):
            n, sr = grid.loc[cid, f"n_{test_year}"], grid.loc[cid, f"sumR_{test_year}"]
            wf.append({"test_year": test_year, "strategy": name, "config": cid, "trades": int(n),
                       "net_R": sr, "expectancy_R": sr / n if n else np.nan})
    wf = pd.DataFrame(wf)
    wf.to_csv(out / "snr_v3_walkforward.csv", index=False)
    agg = wf.groupby("strategy")[["trades", "net_R"]].sum()
    agg["expectancy_R"] = agg["net_R"] / agg["trades"]
    print("\nWalk-forward OOS 2022-2024 (slippage 0.10):")
    print(wf.round(3).to_string(index=False))
    print(agg.round(3).to_string())

    # ---- spearman selection vs validation (indikasi overfitting)
    both = grid[["exp_selection", "exp_validation"]].dropna()
    rho = float(both.rank().corr().iloc[0, 1]) if len(both) > 2 else np.nan
    pos_val = float((both["exp_validation"] > 0).mean()) if len(both) else np.nan

    # ---- detail konfigurasi terpilih vs v2 pada semua slippage
    params = {c: grid.loc[best, c] for c in GRID}
    params["session"] = tuple(int(x) for x in str(params["session"]).split("-"))
    params = {k: (v.item() if hasattr(v, "item") else v) for k, v in params.items()}
    summary, annual = [], []
    for name, p in (("v2_I_all_no_fib", V2), ("v3_selected", params)):
        for slip in ex["slippage_usd_scenarios"]:
            tr, reasons = run(df, events, p, float(slip), dev_end, dev_cutoff)
            for period, (a, b) in {"development_2020_2024": ("2020", "2025"),
                                   "selection_2020_2022": ("2020", "2023"),
                                   "validation_2023_2024": ("2023", "2025")}.items():
                part = tr[(tr.entry_time >= pd.Timestamp(a, tz="UTC")) & (tr.entry_time < pd.Timestamp(b, tz="UTC"))]
                r = summarize_trades(part, label=name, **rep)
                r.update(period=period, slippage_usd=slip)
                summary.append(r)
            annual.append(annual_report(tr, years=YEARS).assign(strategy=name, slippage_usd=slip))
            if slip == SLIP_SELECT:
                tr.to_csv(out / f"snr_v3_trades_{name}.csv", index=False)
    sm = pd.DataFrame(summary)[["strategy", "period", "slippage_usd", "trades", "win_rate_pct", "expectancy_R",
                                "ci_low_R", "ci_high_R", "profit_factor", "net_R", "max_drawdown_R"]]
    sm.to_csv(out / "snr_v3_summary.csv", index=False)
    pd.concat(annual, ignore_index=True).to_csv(out / "snr_v3_annual.csv", index=False)
    choice = {"selected_config": best, "params": {k: list(v) if isinstance(v, tuple) else v for k, v in params.items()},
              "v2_config": v2_id, "n_configs_tested": len(combos), "selection_years": sel_years,
              "validation_years": val_years, "min_trades_per_year": MIN_TRADES_PER_YEAR,
              "spearman_selection_vs_validation": rho, "share_configs_positive_validation": pos_val,
              "walkforward_oos": agg.reset_index().to_dict(orient="records"),
              "holdout": "SEALED (>= %s tidak disimulasikan)" % val["holdout_start"]}
    (out / "snr_v3_choice.json").write_text(json.dumps(choice, indent=2, default=float), encoding="utf-8")
    with pd.option_context("display.width", 220, "display.max_rows", 100):
        print("\n" + sm.round(3).to_string(index=False))
    print(f"\nSpearman rank selection vs validation: {rho:.3f}; konfigurasi validation>0: {pos_val:.1%}")
    print("HOLDOUT SEALED: periode >= holdout_start tidak disimulasikan.")


if __name__ == "__main__":
    main()
