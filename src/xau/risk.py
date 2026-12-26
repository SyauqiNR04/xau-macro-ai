"""Manajer risiko tahap 2b — MODE BAYANGAN (shadow).

Memberi penilaian SETUJU / RAGU / TOLAK untuk setiap sinyal dari faktor risiko deterministik.
Penilaian HANYA DICATAT; tidak memblokir sinyal dan tidak mengubah strategi beku. Setelah cukup
banyak trade, kita ukur apakah sinyal RAGU/TOLAK memang lebih buruk. Baru jika terbukti (dan lolos
backtest + versi beku baru) faktor ini boleh menjadi filter sungguhan.

Faktor dan ambang ditetapkan di sini SEBELUM melihat hasil forward test.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

import numpy as np

# ambang (dibekukan bersama kode ini)
TH = {"day_loss_soft": -1.0, "day_loss_hard": -2.0, "streak": 3, "range_vs_atr_h4": 2.0, "atr_ratio": 1.8,
      "spread_ratio": 2.0, "real_yield_chg5": 0.10, "dollar_chg5_pct": 0.5, "fwd_dd_hard": 10.0,
      "friday_cutoff_utc": 20}

FLAG_TEXT = {
    "day_loss": "strategi ini sudah rugi {v:+.2f}R hari ini",
    "streak": "sudah {v} kali kalah berturut-turut",
    "volatile": "pasar bergerak lebih liar dari biasanya ({v})",
    "spread_wide": "spread (biaya) {v:.1f}x lebih lebar dari biasanya",
    "news_in_hold": "ada berita besar saat posisi masih terbuka: {v}",
    "macro_headwind": "suku bunga riil dan dolar sama-sama naik ({v}) — biasanya menekan harga emas",
    "weekend": "posisi bisa masih terbuka saat pasar tutup Jumat malam",
    "open_position": "masih ada {v} posisi demo yang terbuka",
    "fwd_drawdown": "total penurunan selama uji sudah {v:.1f}R",
}


def assess(ctx: dict) -> dict:
    """ctx: faktor deterministik (kunci yang tidak ada = tidak diketahui, dilewati).
    Return {"verdict": SETUJU|RAGU|TOLAK, "flags": [{code, level, value, text}]}."""
    flags = []

    def add(code, level, value):
        flags.append({"code": code, "level": level, "value": value, "text": FLAG_TEXT[code].format(v=value)})

    d = ctx.get("day_R")
    if d is not None and d <= TH["day_loss_soft"]:
        add("day_loss", "hard" if d <= TH["day_loss_hard"] else "soft", d)
    s = ctx.get("loss_streak")
    if s is not None and s >= TH["streak"]:
        add("streak", "soft", int(s))
    rv, ar = ctx.get("range_vs_atr_h4"), ctx.get("atr_ratio")
    vol = []
    if rv is not None and rv >= TH["range_vs_atr_h4"]:
        vol.append(f"gerak hari ini {rv:.1f}x gerak normal 4 jam")
    if ar is not None and ar >= TH["atr_ratio"]:
        vol.append(f"gerak per jam {ar:.1f}x rata-rata 20 hari")
    if vol:
        add("volatile", "soft", ", ".join(vol))
    sr = ctx.get("spread_ratio")
    if sr is not None and sr >= TH["spread_ratio"]:
        add("spread_wide", "soft", sr)
    ev = ctx.get("events_in_hold") or []
    if ev:
        add("news_in_hold", "soft", ", ".join(ev))
    if ctx.get("direction") == "LONG":
        ry, dx = ctx.get("real_yield_chg5"), ctx.get("dollar_chg5_pct")
        if ry is not None and dx is not None and ry > TH["real_yield_chg5"] and dx > TH["dollar_chg5_pct"]:
            add("macro_headwind", "soft", f"suku bunga riil {ry:+.2f}, dolar {dx:+.2f}%")
    if ctx.get("crosses_weekend"):
        add("weekend", "soft", True)
    op = ctx.get("open_positions")
    if op:
        add("open_position", "soft", int(op))
    dd = ctx.get("fwd_drawdown_R")
    if dd is not None and dd >= TH["fwd_dd_hard"]:
        add("fwd_drawdown", "hard", dd)
    hard = any(f["level"] == "hard" for f in flags)
    soft = sum(f["level"] == "soft" for f in flags)
    verdict = "TOLAK" if hard or soft >= 2 else "RAGU" if soft == 1 else "SETUJU"
    return {"verdict": verdict, "flags": flags}


def loss_streak(results: list[float]) -> int:
    n = 0
    for r in reversed(results):
        if r < 0:
            n += 1
        else:
            break
    return n


def crosses_weekend(signal_utc, hold_minutes: int) -> bool:
    import pandas as pd
    t = pd.Timestamp(signal_utc)
    if t.weekday() != 4:
        return False
    return (t + pd.Timedelta(minutes=hold_minutes)).hour >= TH["friday_cutoff_utc"] or \
        (t + pd.Timedelta(minutes=hold_minutes)).weekday() != 4


ICON = {"SETUJU": "🟢", "RAGU": "🟡", "TOLAK": "🔴"}
LABEL = {"SETUJU": "AMAN", "RAGU": "HATI-HATI", "TOLAK": "BERISIKO"}


def format_assessment(a: dict, esc) -> str:
    v = a["verdict"]
    lines = [f"🛡 <b>Cek risiko: {ICON[v]} {LABEL[v]}</b>"]
    lines += [f"• {esc(f['text'])}{' (serius)' if f['level'] == 'hard' else ''}" for f in a["flags"]] or \
        ["• Tidak ada tanda risiko tambahan"]
    lines.append("<i>Catatan saja untuk evaluasi — sinyal tetap diambil sesuai aturan.</i>")
    return "\n".join(lines)


SHADOW_COLUMNS = ["logged_utc", "role", "mode", "signal_key", "journal_id", "signal_candle_utc", "direction",
                  "verdict", "flags", "context"]


def log_shadow(path: Path, row: dict) -> None:
    path = Path(path)
    new = not path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=SHADOW_COLUMNS)
        if new:
            w.writeheader()
        w.writerow({k: (json.dumps(v, default=str) if isinstance(v, (dict, list)) else v) for k, v in row.items()})


def group_stats(verdicts: list[str], R: list[float]) -> dict:
    """Statistik R per verdict: n, mean, win rate."""
    out = {}
    v, r = np.array(verdicts), np.array(R, float)
    for k in ("SETUJU", "RAGU", "TOLAK"):
        m = v == k
        out[k] = {"n": int(m.sum()), "mean_R": float(r[m].mean()) if m.any() else None,
                  "win_rate": float((r[m] > 0).mean()) if m.any() else None}
    return out


def live_context(*, setup: dict, role: str, result: dict, market: dict, macro: dict, calendar: list[dict],
                 journal_rows: list[dict], hold_minutes: int, raw_dir: Path, prefix: str = "xauusdm",
                 now_utc=None) -> dict:
    """Faktor risiko live, dihitung dengan definisi yang sama dengan scripts/eval_risk_shadow.py."""
    import pandas as pd
    now = pd.Timestamp(now_utc) if now_utc is not None else pd.Timestamp.now(tz="UTC")
    st = result["strategies"][role]
    trades = st.get("trades_today", [])
    ctx = {"direction": setup.get("direction"),
           "day_R": float(sum(t["R"] for t in trades if not t.get("open"))),
           "range_vs_atr_h4": market.get("range_vs_atr_h4")}
    # kalah beruntun: trade forward nyata dulu, kalau belum ada pakai simulasi bot hari ini
    real = [float(r["R"]) for r in journal_rows if r["role"] == role and r["status"] == "CLOSED"]
    ctx["loss_streak"] = loss_streak(real if real else [t["R"] for t in trades if not t.get("open")])
    try:
        h1 = pd.read_csv(Path(raw_dir) / f"{prefix}_h1.csv").tail(600)
        pc = h1["close"].shift()
        tr = pd.concat([h1["high"] - h1["low"], (h1["high"] - pc).abs(), (h1["low"] - pc).abs()], axis=1).max(axis=1)
        a = tr.rolling(14).mean()
        med = a.iloc[:-1].tail(480).median()
        ctx["atr_ratio"] = float(a.iloc[-1] / med) if med > 0 else None
        m5 = pd.read_csv(Path(raw_dir) / f"{prefix}_m5.csv").tail(5800)
        sm = m5["spread"].iloc[:-1].tail(5760).median()
        ctx["spread_ratio"] = float(m5["spread"].iloc[-1] / sm) if sm > 0 else None
    except Exception:
        pass
    entry = pd.Timestamp(setup.get("signal_candle_utc") or now)
    if entry.tzinfo is None:
        entry = entry.tz_localize("UTC")
    start, end = max(entry, now), max(entry, now) + pd.Timedelta(minutes=hold_minutes)
    ctx["events_in_hold"] = [e["event"] for e in calendar if e.get("impact") == "tinggi"
                             and start < pd.Timestamp(e["time_utc"]) <= end]
    ry, dx = (macro or {}).get("DFII10"), (macro or {}).get("DTWEXBGS")
    if isinstance(ry, dict):
        ctx["real_yield_chg5"] = ry.get("chg_5obs")
    if isinstance(dx, dict) and dx.get("value") and dx.get("chg_5obs") is not None:
        base = dx["value"] - dx["chg_5obs"]
        ctx["dollar_chg5_pct"] = round(dx["chg_5obs"] / base * 100, 3) if base else None
    ctx["crosses_weekend"] = crosses_weekend(start, hold_minutes)
    ctx["open_positions"] = sum(r["status"] == "FILLED" for r in journal_rows)
    eq, peak, dd = 0.0, 0.0, 0.0
    for r in real:
        eq += r
        peak = max(peak, eq)
        dd = max(dd, peak - eq)
    ctx["fwd_drawdown_R"] = dd
    return ctx


def shadow_report(shadow_rows: list[dict], journal_rows: list[dict]) -> dict:
    """Gabungkan penilaian bayangan dengan hasil trade nyata (per role)."""
    by_key = {r["signal_key"]: r for r in journal_rows}
    out = {}
    for role in ("primary", "secondary"):
        v, R, pending = [], [], 0
        rows = [s for s in shadow_rows if s["role"] == role]
        for s in rows:
            j = by_key.get(s["signal_key"])
            if j and j["status"] == "CLOSED" and j.get("R") not in (None, ""):
                v.append(s["verdict"])
                R.append(float(j["R"]))
            else:
                pending += 1
        out[role] = {"assessed": len(rows), "pending": pending, "groups": group_stats(v, R)}
    return out
