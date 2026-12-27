"""Riset v4: ikuti arah pasar (BELI + SELL) — protokol di docs/v4-follow-trend-research.md (ditetapkan sebelum hasil).

Hanya data DEVELOPMENT 2020–2024. Holdout tetap disegel. Strategi beku tidak diubah.
    python .\\scripts\\research_v4_follow_trend.py
Laporan: reports/v4_follow_trend.csv, reports/v4_follow_trend_verdict.json
"""
from __future__ import annotations

import json
import sys
from dataclasses import replace
from pathlib import Path

import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
from research_v4_volatility import CACHE, stats  # noqa: E402
from xau.improve import add_h1_swing_context, news_times  # noqa: E402
from xau.modes import MODES, build_mode_candidates, simulate_mode  # noqa: E402

PERIODS = {"2020-2022": ("2020", "2023"), "2023-2024": ("2023", "2025"), "2020-2024": ("2020", "2025"),
           **{str(y): (str(y), str(y + 1)) for y in range(2020, 2025)}}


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

    rows = []
    for name in ("v3_reference", "intraday"):
        base = MODES[name]
        both = replace(base, improve={**base.improve, "long_only": False})
        for slip in (0.10, 0.20):
            for variant, mode in (("hanya BELI", base), ("ikuti arah", both)):
                cand, _ = build_mode_candidates(df, mode, slippage_usd=slip, events=events)
                tr, _ = simulate_mode(df, cand, mode, slippage_usd=slip)
                cutoff = dev_end - pd.Timedelta(minutes=5 * mode.max_hold_bars)
                tr = tr[(tr["entry_time"] < cutoff) & (tr["exit_time"] < dev_end)].reset_index(drop=True)
                parts = {"semua": tr} if variant == "hanya BELI" else {
                    "semua": tr, "BELI": tr[tr.direction == "LONG"], "SELL": tr[tr.direction == "SHORT"]}
                for part, p in parts.items():
                    for period, (a, b) in PERIODS.items():
                        rows.append({"mode": name, "slippage": slip, "variant": variant, "arah": part, "period": period,
                                     **stats(p, a, b)})
    t = pd.DataFrame(rows)
    t.to_csv(ROOT / "reports" / "v4_follow_trend.csv", index=False)

    def g(variant, arah, period, k, slip=0.10):
        q = t[(t["mode"] == "v3_reference") & (t.slippage == slip) & (t.variant == variant) & (t.arah == arah) & (t.period == period)]
        return float(q[k].iloc[0])
    e = "expectancy_R"
    full = "2020-2024"
    years = sum(g("ikuti arah", "SELL", str(y), e) > 0 for y in range(2020, 2025))
    checks = {"1_sell_positive_both_periods": g("ikuti arah", "SELL", "2020-2022", e) > 0 and g("ikuti arah", "SELL", "2023-2024", e) > 0,
              "2_sell_positive_slip_0.20": g("ikuti arah", "SELL", full, e, 0.20) > 0,
              "3_sell_positive_years_ge_3of5": years >= 3,
              "4_net_R_and_drawdown": g("ikuti arah", "semua", full, "net_R") >= g("hanya BELI", "semua", full, "net_R")
              and g("ikuti arah", "semua", full, "max_dd_R") <= 1.25 * g("hanya BELI", "semua", full, "max_dd_R")}
    verdict = {"protocol": "docs/v4-follow-trend-research.md", "sell_positive_years": years, "checks": checks,
               "passed": all(checks.values())}
    (ROOT / "reports" / "v4_follow_trend_verdict.json").write_text(json.dumps(verdict, indent=2), encoding="utf-8")
    with pd.option_context("display.width", 200, "display.max_rows", 300, "display.float_format", "{:.3f}".format):
        print(t.to_string(index=False))
    print("\nVERDICT:", json.dumps(verdict, indent=2), "\nHOLDOUT SEALED. Hanya development 2020-2024.")


if __name__ == "__main__":
    main()
