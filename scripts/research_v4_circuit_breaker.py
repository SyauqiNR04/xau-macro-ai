"""Riset v4: batas harian di atas v3 — protokol di docs/v4-circuit-breaker-research.md (ditetapkan sebelum hasil).

Hanya data DEVELOPMENT 2020–2024. Holdout tetap disegel. Strategi beku tidak diubah.
    python .\\scripts\\research_v4_circuit_breaker.py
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
from research_v4_volatility import CACHE  # noqa: E402
from xau.improve import news_times  # noqa: E402
from xau.modes import MODES, build_mode_candidates, simulate_mode  # noqa: E402

BULLETS, LOSS_R, PROFIT_R, DAY_RISK = 3, 3.0, 3.0, 2.5
RISK = DAY_RISK / BULLETS
PERIODS = {"2020-2022": ("2020", "2023"), "2023-2024": ("2023", "2025"), "2020-2024": ("2020", "2025")}


def circuit_breaker(tr: pd.DataFrame) -> pd.DataFrame:
    """Buang entry setelah batas hari itu tersentuh. Hasil trade dihitung ke hari entry-nya. Tidak mengintip masa
    depan karena posisi hanya satu sekaligus: trade sebelumnya sudah selesai saat entry berikutnya (diperiksa)."""
    assert (tr.entry_time.iloc[1:].to_numpy() >= tr.exit_time.iloc[:-1].to_numpy()).all(), "ada posisi tumpang tindih"
    keep, day, n, r = [], None, 0, 0.0
    for t in tr.itertuples():
        d = t.entry_time.normalize()
        if d != day:
            day, n, r = d, 0, 0.0
        ok = n < BULLETS and r > -LOSS_R and r < PROFIT_R
        keep.append(ok)
        if ok:
            n, r = n + 1, r + t.R
    return tr[np.array(keep, bool)].reset_index(drop=True)


def account(tr: pd.DataFrame, risk_pct: float) -> dict:
    f = 1 + tr["R"].to_numpy(float) * risk_pct / 100
    eq = np.r_[1.0, np.cumprod(f)]
    dd = float((1 - eq / np.maximum.accumulate(eq)).max() * 100)
    day = (pd.Series(f).groupby(tr.entry_time.dt.normalize().to_numpy()).prod() - 1) * 100
    ret = float((eq[-1] - 1) * 100)
    return {"trades": len(tr), "win_rate": float((tr.R > 0).mean()), "exp_R": float(tr.R.mean()), "return_pct": ret,
            "max_dd_pct": dd, "return_per_dd": ret / dd if dd else np.nan, "worst_day_pct": float(day.min())}


def main():
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    d, val = cfg["data"], cfg["validation"]
    end = pd.Timestamp(val["development_end"], tz="UTC") + pd.Timedelta(days=1)
    df = pd.read_pickle(CACHE)
    df = df.loc[df["time"] < end].reset_index(drop=True)
    assert df["time"].max() < pd.Timestamp(val["holdout_start"], tz="UTC"), "holdout bocor ke data"
    events = news_times(ROOT / d["processed_dir"] / "cpi_release_calendar.csv", df["time"].min(), end)
    mode, rows, cut = MODES["v3_reference"], [], {}
    for slip in (0.10, 0.20):
        cand, _ = build_mode_candidates(df, mode, slippage_usd=slip, events=events)
        base, _ = simulate_mode(df, cand, mode, slippage_usd=slip)
        base = base[(base.entry_time < end - pd.Timedelta(hours=4)) & (base.exit_time < end)].reset_index(drop=True)
        v4 = circuit_breaker(base)
        night = base[base.entry_time.dt.normalize() != base.exit_time.dt.normalize()]
        print(f"slippage {slip}: {len(night)} trade menginap", [f"{a} -> {b}" for a, b in zip(night.entry_time, night.exit_time)])
        dropped = base[~base.entry_time.isin(v4.entry_time)]
        cut[slip] = {"dibuang": len(dropped), "rata2_R_dibuang": float(dropped.R.mean()) if len(dropped) else None}
        for name, tr, risk in (("v3 risiko 1%", base, 1.0), ("v3 risiko sama", base, RISK), ("v4 batas harian", v4, RISK)):
            for p, (a, b) in PERIODS.items():
                q = tr[(tr.entry_time >= pd.Timestamp(a, tz="UTC")) & (tr.entry_time < pd.Timestamp(b, tz="UTC"))]
                rows.append({"varian": name, "slippage": slip, "periode": p, **account(q, risk)})
    t = pd.DataFrame(rows)

    def g(v, p, k, s=0.10):
        return float(t[(t.varian == v) & (t.periode == p) & (t.slippage == s)][k].iloc[0])
    A, B, k = "v4 batas harian", "v3 risiko sama", "return_per_dd"
    checks = {"1_lebih_baik_dua_periode": all(g(A, p, k) > g(B, p, k) for p in ("2020-2022", "2023-2024")),
              "2_lebih_baik_slip_0.20": g(A, "2020-2024", k, 0.20) > g(B, "2020-2024", k, 0.20),
              "3_return_tidak_turun_10pct": g(A, "2020-2024", "return_pct") >= 0.9 * g(B, "2020-2024", "return_pct")}
    verdict = {"checks": checks, "passed": all(checks.values()), "trade_dibuang": cut}
    t.to_csv(ROOT / "reports" / "v4_circuit_breaker.csv", index=False)
    (ROOT / "reports" / "v4_circuit_breaker_verdict.json").write_text(json.dumps(verdict, indent=2), encoding="utf-8")
    print(t.round(3).to_string(index=False))
    print("\nVERDICT:", json.dumps(verdict, indent=2), "\nHOLDOUT SEALED. Hanya development 2020-2024.")


if __name__ == "__main__":
    main()
