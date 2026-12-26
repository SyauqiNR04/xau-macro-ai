"""Uji faktor manajer risiko (mode bayangan) pada trade backtest DEVELOPMENT 2020–2024.

Tidak menyentuh holdout. Faktor dihitung kausal (hanya data yang tersedia sebelum sinyal):
  day_loss, streak, volatile, spread_wide, news_in_hold (CPI/NFP historis), macro_headwind (PIT FRED),
  weekend. Faktor live-only (open_position, fwd_drawdown) tidak bisa diuji di sini.
Hasil adalah DIAGNOSTIK: 7 faktor diuji sekaligus, jadi selisih kecil bisa kebetulan.
Faktor tidak berubah menjadi filter tanpa versi beku baru + forward test.

    python .\\scripts\\eval_risk_shadow.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from xau.improve import news_times  # noqa: E402
from xau.modes import MODES  # noqa: E402
from xau.risk import assess, crosses_weekend, loss_streak  # noqa: E402

RAW, PROC, REP = ROOT / "data" / "raw", ROOT / "data" / "processed", ROOT / "reports"
POINT = 0.001


def atr(df, n=14):
    pc = df["close"].shift()
    tr = pd.concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)
    return tr.rolling(n).mean()


def load_tf(name):
    d = pd.read_csv(RAW / f"xauusdm_{name}.csv")
    d["time"] = pd.to_datetime(d["time"], utc=True)
    return d


def build_context(trades: pd.DataFrame, hold_bars: int) -> pd.DataFrame:
    h1, h4, m5 = load_tf("h1"), load_tf("h4"), load_tf("m5")
    h1["atr"] = atr(h1)
    h1["atr_med"] = h1["atr"].rolling(480, min_periods=200).median().shift(1)
    h1["close_time"] = h1["time"] + pd.Timedelta(hours=1)
    h4["atr"] = atr(h4)
    h4["close_time"] = h4["time"] + pd.Timedelta(hours=4)
    m5["spread_med"] = m5["spread"].rolling(5760, min_periods=1000).median().shift(1)
    h1["day"] = h1["time"].dt.normalize()
    h1["day_high"] = h1.groupby("day")["high"].cummax()
    h1["day_low"] = h1.groupby("day")["low"].cummin()

    pit = pd.read_csv(PROC / "fred_pit_daily_features.csv", parse_dates=["date"])
    pit["date"] = pit["date"].dt.tz_localize("UTC")
    dol = pd.read_csv(PROC / "dollar_features.csv", parse_dates=["observation_date"])
    dol["avail"] = dol["observation_date"].dt.tz_localize("UTC") + pd.Timedelta(days=7)  # rilis H.10 tertunda

    st = pd.to_datetime(trades["signal_time"], utc=True)
    et = pd.to_datetime(trades["entry_time"], utc=True)
    xt = pd.to_datetime(trades["exit_time"], utc=True)
    ev = news_times(PROC / "cpi_release_calendar.csv", st.min() - pd.Timedelta(days=2), st.max() + pd.Timedelta(days=2))
    ev = pd.DatetimeIndex(ev)

    def asof(df, tcol, times, cols):
        naive = lambda x: pd.to_datetime(x, utc=True).dt.tz_localize(None).astype("datetime64[ns]")
        left = pd.DataFrame({"t": naive(pd.Series(times).reset_index(drop=True))}).reset_index()
        right = df[[tcol] + cols].sort_values(tcol).rename(columns={tcol: "t"})
        right["t"] = naive(right["t"])
        return pd.merge_asof(left.sort_values("t"), right, on="t", direction="backward",
                             allow_exact_matches=True).sort_values("index")[cols].reset_index(drop=True)

    a1 = asof(h1, "close_time", st, ["atr", "atr_med", "day_high", "day_low", "day"])
    a4 = asof(h4, "close_time", st, ["atr"])
    sp = asof(m5, "time", st, ["spread", "spread_med"])
    pt = asof(pit, "date", st - pd.Timedelta(days=1), ["change_5obs_DFII10"])
    dx = asof(dol, "avail", st, ["dollar_change_5obs_pct"])

    rows = []
    R = trades["R"].to_numpy(float)
    for i in range(len(trades)):
        done = (xt <= et.iloc[i]).to_numpy()
        same_day = done & (et.dt.normalize() == et.iloc[i].normalize()).to_numpy()
        hold_end = et.iloc[i] + pd.Timedelta(minutes=5 * hold_bars)
        same_session = a1.loc[i, "day"] == st.iloc[i].normalize()
        ctx = {"direction": trades["direction"].iloc[i],
               "day_R": float(R[same_day].sum()),
               "loss_streak": loss_streak(list(R[done])),
               "range_vs_atr_h4": float((a1.loc[i, "day_high"] - a1.loc[i, "day_low"]) / a4.loc[i, "atr"])
               if same_session and a4.loc[i, "atr"] > 0 else None,
               "atr_ratio": float(a1.loc[i, "atr"] / a1.loc[i, "atr_med"]) if a1.loc[i, "atr_med"] > 0 else None,
               "spread_ratio": float(sp.loc[i, "spread"] / sp.loc[i, "spread_med"]) if sp.loc[i, "spread_med"] > 0 else None,
               "events_in_hold": ["CPI/NFP"] if ((ev > et.iloc[i]) & (ev <= hold_end)).any() else [],
               "real_yield_chg5": None if pd.isna(pt.loc[i, "change_5obs_DFII10"]) else float(pt.loc[i, "change_5obs_DFII10"]),
               "dollar_chg5_pct": None if pd.isna(dx.loc[i, "dollar_change_5obs_pct"]) else float(dx.loc[i, "dollar_change_5obs_pct"]),
               "crosses_weekend": crosses_weekend(st.iloc[i], 5 * hold_bars)}
        a = assess(ctx)
        rows.append({"signal_time": st.iloc[i], "R": R[i], "verdict": a["verdict"],
                     "flags": ";".join(f["code"] for f in a["flags"]), **{k: v for k, v in ctx.items() if k != "events_in_hold"},
                     "news_in_hold": bool(ctx["events_in_hold"])})
    return pd.DataFrame(rows)


def boot_diff(a, b, n=4000, seed=7):
    """CI 90% selisih mean R (a - b)."""
    if len(a) < 5 or len(b) < 5:
        return (np.nan, np.nan)
    rng = np.random.default_rng(seed)
    d = [rng.choice(a, len(a)).mean() - rng.choice(b, len(b)).mean() for _ in range(n)]
    return tuple(np.percentile(d, [5, 95]))


def report(df: pd.DataFrame, label: str) -> pd.DataFrame:
    out = []
    base = df["R"].to_numpy()
    out.append({"group": "SEMUA", "n": len(df), "mean_R": base.mean(), "win": (base > 0).mean(), "diff_vs_rest": np.nan,
                "ci90_lo": np.nan, "ci90_hi": np.nan})
    for code in ["day_loss", "streak", "volatile", "spread_wide", "news_in_hold", "macro_headwind", "weekend"]:
        m = df["flags"].str.contains(code).to_numpy()
        lo, hi = boot_diff(base[m], base[~m])
        out.append({"group": f"faktor {code}", "n": int(m.sum()), "mean_R": base[m].mean() if m.any() else np.nan,
                    "win": (base[m] > 0).mean() if m.any() else np.nan,
                    "diff_vs_rest": base[m].mean() - base[~m].mean() if m.any() else np.nan, "ci90_lo": lo, "ci90_hi": hi})
    for v in ["SETUJU", "RAGU", "TOLAK"]:
        m = (df["verdict"] == v).to_numpy()
        lo, hi = boot_diff(base[m], base[~m])
        out.append({"group": f"verdict {v}", "n": int(m.sum()), "mean_R": base[m].mean() if m.any() else np.nan,
                    "win": (base[m] > 0).mean() if m.any() else np.nan,
                    "diff_vs_rest": base[m].mean() - base[~m].mean() if m.any() else np.nan, "ci90_lo": lo, "ci90_hi": hi})
    t = pd.DataFrame(out)
    t.insert(0, "strategy", label)
    return t


def main():
    tables = []
    for mode, f in [("v3_reference", "mtf_trades_v3_reference.csv"), ("intraday", "mtf_trades_intraday.csv")]:
        tr = pd.read_csv(REP / f)
        tr = tr[pd.to_datetime(tr["signal_time"], utc=True) < pd.Timestamp("2025-01-01", tz="UTC")].reset_index(drop=True)
        ctx = build_context(tr, MODES[mode].max_hold_bars)
        ctx.to_csv(REP / f"risk_shadow_dev_{mode}.csv", index=False)
        tables.append(report(ctx, mode))
    t = pd.concat(tables, ignore_index=True)
    t.to_csv(REP / "risk_shadow_dev_summary.csv", index=False)
    with pd.option_context("display.width", 160, "display.float_format", "{:.3f}".format):
        print(t.to_string(index=False))
    print("\nDiagnostik dev saja (slippage 0.10). Banyak faktor diuji: selisih tanpa CI yang jelas di bawah 0 dianggap kebetulan.")


if __name__ == "__main__":
    main()
