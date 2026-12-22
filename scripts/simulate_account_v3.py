"""Simulasi akun "riil" dari trade backtest v2 vs v3 (development 2020-2024, slippage 0.10).

- Modal awal, risiko % ekuitas per trade, ukuran lot dibulatkan ke bawah 0.01 (kontrak 100 oz/lot),
  lot < 0.01 => trade dilewati (seperti di broker). P/L USD dihitung dari harga entry/exit backtest
  (sudah termasuk spread + slippage).
- Monte Carlo bootstrap urutan trade (5000 jalur) untuk sebaran ekuitas akhir & max drawdown.
- Menulis reports/snr_v3_simulation.html (dashboard + replay candle M5 per trade, tanpa dependensi luar)
  dan reports/snr_v3_account_summary.csv.

    python .\\scripts\\simulate_account_v3.py --capital 10000 --risk-pct 1.0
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
CACHE = ROOT / "data" / "processed" / "snr_signals_dev_cache.pkl"
CONTRACT = 100.0  # oz per lot
LOT_STEP, MAX_LOT = 0.01, 50.0


def account(tr, capital, risk_pct):
    eq, rows = capital, []
    for t in tr.itertuples(index=False):
        risk_px = abs(t.entry - t.stop)
        lots = np.floor(eq * risk_pct / 100 / (risk_px * CONTRACT) / LOT_STEP) * LOT_STEP
        lots = min(lots, MAX_LOT)
        if lots < LOT_STEP or eq <= 0:
            rows.append((t.exit_time, eq, 0.0, 0.0))
            continue
        d = 1 if t.direction == "LONG" else -1
        pnl = d * (t.exit - t.entry) * lots * CONTRACT
        eq += pnl
        rows.append((t.exit_time, eq, lots, pnl))
    out = pd.DataFrame(rows, columns=["time", "equity", "lots", "pnl_usd"])
    return out


def max_dd_pct(eq, capital):
    e = np.r_[capital, eq]
    peak = np.maximum.accumulate(e)
    return float(((e - peak) / peak).min() * 100)


def monte_carlo(r, risk_pct, n_paths=5000, seed=20261219):
    rng = np.random.default_rng(seed)
    if len(r) == 0:
        return {}
    sample = r[rng.integers(0, len(r), size=(n_paths, len(r)))]
    growth = np.cumprod(1 + sample * risk_pct / 100, axis=1)
    growth = np.maximum(growth, 0)
    peak = np.maximum.accumulate(np.c_[np.ones(n_paths), growth], axis=1)
    dd = ((np.c_[np.ones(n_paths), growth] - peak) / peak).min(axis=1) * 100
    final = (growth[:, -1] - 1) * 100
    q = lambda x: {f"p{p}": float(np.percentile(x, p)) for p in (5, 25, 50, 75, 95)}
    return {"return_pct": q(final), "max_dd_pct": q(dd), "p_loss": float((final < 0).mean()),
            "p_dd_gt_20": float((dd < -20).mean()), "p_dd_gt_30": float((dd < -30).mean())}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--capital", type=float, default=10_000)
    ap.add_argument("--risk-pct", type=float, default=1.0)
    ap.add_argument("--replay-trades", type=int, default=400, help="jumlah trade v3 terakhir untuk replay")
    args = ap.parse_args()
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    rp = ROOT / cfg["data"]["reports_dir"]
    choice = json.loads((rp / "snr_v3_choice.json").read_text(encoding="utf-8"))
    series, summ = {}, []
    trades = {}
    for name in ("v2_I_all_no_fib", "v3_selected"):
        tr = pd.read_csv(rp / f"snr_v3_trades_{name}.csv", parse_dates=["entry_time", "exit_time", "signal_time"])
        tr = tr.sort_values("entry_time").reset_index(drop=True)
        trades[name] = tr
        acc = account(tr, args.capital, args.risk_pct)
        r = tr["R"].to_numpy(float)
        mc = monte_carlo(r, args.risk_pct)
        years = (tr.exit_time.max() - tr.entry_time.min()).days / 365.25 if len(tr) else np.nan
        final = float(acc.equity.iloc[-1]) if len(acc) else args.capital
        cagr = ((final / args.capital) ** (1 / years) - 1) * 100 if years and final > 0 else np.nan
        monthly = acc.set_index(pd.to_datetime(acc.time, utc=True))["pnl_usd"].resample("ME").sum()
        summ.append({"strategy": name, "trades": len(tr), "skipped_min_lot": int((acc.lots == 0).sum()),
                     "final_equity_usd": final, "return_pct": (final / args.capital - 1) * 100,
                     "cagr_pct": cagr, "max_dd_pct": max_dd_pct(acc.equity.to_numpy(), args.capital),
                     "win_rate_pct": float((r > 0).mean() * 100), "expectancy_R": float(r.mean()),
                     "profit_factor": float(r[r > 0].sum() / -r[r < 0].sum()) if (r < 0).any() else np.inf,
                     "pct_months_positive": float((monthly > 0).mean() * 100),
                     "mc_median_return_pct": mc["return_pct"]["p50"], "mc_p5_return_pct": mc["return_pct"]["p5"],
                     "mc_p95_return_pct": mc["return_pct"]["p95"], "mc_median_dd_pct": mc["max_dd_pct"]["p50"],
                     "mc_p5_dd_pct": mc["max_dd_pct"]["p5"], "mc_p_loss": mc["p_loss"], "mc_p_dd_gt_20": mc["p_dd_gt_20"]})
        series[name] = {"t": acc.time.astype(str).str[:16].tolist(), "eq": acc.equity.round(2).tolist(),
                        "mc": mc}
    sm = pd.DataFrame(summ)
    sm.to_csv(rp / "snr_v3_account_summary.csv", index=False)
    with pd.option_context("display.width", 250):
        print(sm.round(3).T.to_string())

    # ---- replay candle untuk trade v3
    df = pd.read_pickle(CACHE)[["time", "open", "high", "low", "close", "zone_low", "zone_high"]]
    def naive_utc(x):  # samakan tz: cache & CSV trade bisa tz-aware (UTC)
        x = pd.Timestamp(x)
        return (x.tz_convert("UTC").tz_localize(None) if x.tzinfo else x).to_datetime64()

    tvals = pd.DatetimeIndex(pd.to_datetime(df["time"], utc=True)).tz_localize(None).to_numpy()
    tr = trades["v3_selected"].tail(args.replay_trades).reset_index(drop=True)
    acc3 = account(trades["v3_selected"], args.capital, args.risk_pct).tail(args.replay_trades).reset_index(drop=True)
    rep = []
    for k, t in tr.iterrows():
        si = int(np.searchsorted(tvals, naive_utc(t.signal_time)) - 1)  # candle sinyal: time = signal_time - 5m
        ei = int(np.searchsorted(tvals, naive_utc(t.exit_time)))
        a, b = max(si - 30, 0), min(ei + 8, len(df) - 1)
        w = df.iloc[a:b + 1]
        en = int(np.searchsorted(tvals, naive_utc(t.entry_time)))
        rep.append({"i": k, "dir": t.direction, "entry_time": str(t.entry_time)[:16], "exit_time": str(t.exit_time)[:16],
                    "entry": round(t.entry, 3), "exit": round(t.exit, 3), "stop": round(t.stop, 3),
                    "target": round(t.target, 3), "R": round(t.R, 3), "reason": t.exit_reason,
                    "zl": round(float(df.zone_low.iloc[si]), 3), "zh": round(float(df.zone_high.iloc[si]), 3),
                    "sig": si - a, "en": en - a, "ex": ei - a, "lots": round(float(acc3.lots.iloc[k]), 2),
                    "pnl": round(float(acc3.pnl_usd.iloc[k]), 2), "eq": round(float(acc3.equity.iloc[k]), 2),
                    "c": np.round(w[["open", "high", "low", "close"]].to_numpy(), 2).tolist(),
                    "ct": w["time"].astype(str).str[11:16].tolist()})
    annual = pd.read_csv(rp / "snr_v3_annual.csv")
    annual = annual[annual.slippage_usd == 0.10]
    v3sum = pd.read_csv(rp / "snr_v3_summary.csv")
    wf = pd.read_csv(rp / "snr_v3_walkforward.csv")
    payload = {"capital": args.capital, "risk_pct": args.risk_pct, "choice": choice,
               "summary": json.loads(sm.to_json(orient="records")), "series": series,
               "annual": json.loads(annual.to_json(orient="records")),
               "bt": json.loads(v3sum.to_json(orient="records")), "wf": json.loads(wf.to_json(orient="records")),
               "replay": rep}
    html = (ROOT / "scripts" / "simulation_template.html").read_text(encoding="utf-8")
    html = html.replace("/*__DATA__*/null", json.dumps(payload, default=float).replace("</", "<\\/"))
    (rp / "snr_v3_simulation.html").write_text(html, encoding="utf-8")
    print(f"\nDashboard: {rp / 'snr_v3_simulation.html'}")


if __name__ == "__main__":
    main()
