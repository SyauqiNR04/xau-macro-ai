"""Jurnal forward test: fill dan exit NYATA dari akun demo, dicatat lewat Telegram.

Setiap setup yang dikirim bot (MENUNGGU / TERPICU) mendapat ID. Pengguna mencatat:
  /fill <harga> [id] [spread]   harga fill nyata di akun demo
  /exit <harga> [sl|tp|time|manual] [id]
  /skip [id] [alasan]           sinyal tidak diambil
Slippage per sisi dihitung terhadap harga yang direncanakan (positif = lebih buruk dari rencana):
  entry: LONG fill - trigger, SHORT trigger - fill
  exit SL/TP: LONG level - exit, SHORT exit - level; exit time/manual tidak dihitung slippage-nya.
R nyata = (exit - fill) * arah / risiko rencana (risk_usd_per_oz dari sinyal, sama dengan backtest).
"""
from __future__ import annotations

import csv
from pathlib import Path

import numpy as np

COLUMNS = ["id", "status", "role", "mode", "signal_key", "direction", "signal_candle_utc", "notified_utc",
           "trigger_price", "stop_loss", "take_profit", "risk_usd_per_oz",
           "fill_price", "fill_time_utc", "spread_at_fill", "entry_slippage",
           "exit_price", "exit_time_utc", "exit_reason", "exit_slippage", "R", "note"]
OPEN_SIGNAL = ("SIGNAL",)           # belum diisi pengguna
CLOSABLE = ("FILLED",)


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


class Journal:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.rows: list[dict] = []
        if self.path.exists():
            with open(self.path, newline="", encoding="utf-8") as f:
                self.rows = list(csv.DictReader(f))

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        with open(tmp, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=COLUMNS)
            w.writeheader()
            for r in self.rows:
                w.writerow({k: r.get(k, "") for k in COLUMNS})
        tmp.replace(self.path)

    # --- dari bot ---------------------------------------------------------------------------
    def by_key(self, key: str) -> dict | None:
        return next((r for r in self.rows if r["signal_key"] == key), None)

    def get(self, id_) -> dict | None:
        return next((r for r in self.rows if r["id"] == str(id_)), None)

    def register_signal(self, key: str, role: str, mode: str, setup: dict, now_utc: str) -> dict:
        """Buat (atau perbarui harga) baris jurnal untuk setup yang dikirim. Return baris."""
        o = setup["order"]
        r = self.by_key(key)
        if r is None:
            r = {"id": str(max([int(x["id"]) for x in self.rows], default=0) + 1), "status": "SIGNAL",
                 "role": role, "mode": mode, "signal_key": key, "direction": setup["direction"],
                 "signal_candle_utc": setup["signal_candle_utc"], "notified_utc": now_utc}
            self.rows.append(r)
        if r["status"] == "SIGNAL":  # harga TERPICU dari simulasi menggantikan estimasi
            r.update(trigger_price=o["trigger_price"], stop_loss=o["stop_loss"], take_profit=o["take_profit"],
                     risk_usd_per_oz=o["risk_usd_per_oz"])
        return r

    def mark_not_triggered(self, key: str, kind: str) -> None:
        r = self.by_key(key)
        if r is not None and r["status"] == "SIGNAL":
            r["status"] = "NOT_TRIGGERED"
            r["note"] = kind

    # --- dari pengguna ----------------------------------------------------------------------
    def _pick(self, id_, statuses) -> dict:
        if id_ is not None:
            r = self.get(id_)
            if r is None:
                raise ValueError(f"ID #{id_} tidak ada di jurnal")
            if r["status"] not in statuses:
                raise ValueError(f"ID #{id_} berstatus {r['status']}, tidak bisa diubah dengan perintah ini")
            return r
        cand = [r for r in self.rows if r["status"] in statuses]
        if not cand:
            raise ValueError("tidak ada sinyal yang cocok; sebutkan ID-nya")
        if len(cand) > 1:
            raise ValueError("lebih dari satu sinyal terbuka: sebutkan ID, mis. /fill 3585.6 " + cand[-1]["id"])
        return cand[0]

    def fill(self, price: float, now_utc: str, id_=None, spread=None) -> dict:
        # tanpa ID hanya sinyal terbuka; dengan ID boleh juga yang menurut bot batal (broker bisa berbeda)
        r = self._pick(id_, OPEN_SIGNAL if id_ is None else OPEN_SIGNAL + ("NOT_TRIGGERED",))
        d = 1 if r["direction"] == "LONG" else -1
        r.update(status="FILLED", fill_price=price, fill_time_utc=now_utc,
                 spread_at_fill="" if spread is None else spread,
                 entry_slippage=round((price - float(r["trigger_price"])) * d, 3))
        return r

    def exit(self, price: float, now_utc: str, reason: str = "manual", id_=None) -> dict:
        reason = reason.lower()
        if reason not in ("sl", "tp", "time", "manual"):
            raise ValueError("alasan exit harus sl, tp, time atau manual")
        r = self._pick(id_, CLOSABLE)
        d = 1 if r["direction"] == "LONG" else -1
        level = {"sl": r["stop_loss"], "tp": r["take_profit"]}.get(reason)
        slip = round((float(level) - price) * d, 3) if level not in (None, "") else ""
        R = (price - float(r["fill_price"])) * d / float(r["risk_usd_per_oz"])
        r.update(status="CLOSED", exit_price=price, exit_time_utc=now_utc, exit_reason=reason.upper(),
                 exit_slippage=slip, R=round(R, 3))
        return r

    def skip(self, now_utc: str, id_=None, note: str = "") -> dict:
        r = self._pick(id_, OPEN_SIGNAL)
        r.update(status="SKIPPED", note=note or f"dilewati {now_utc}")
        return r


def summarize(rows: list[dict], role: str = "primary") -> dict:
    """Statistik forward test untuk satu strategi dari baris jurnal."""
    closed = [r for r in rows if r["role"] == role and r["status"] == "CLOSED"]
    R = np.array([float(r["R"]) for r in closed]) if closed else np.array([])
    slips = [float(r[k]) for r in rows if r["role"] == role for k in ("entry_slippage", "exit_slippage")
             if _num(r.get(k)) is not None]
    eq = np.cumsum(R) if len(R) else np.array([0.0])
    dd = float((np.maximum.accumulate(np.concatenate([[0.0], eq])) - np.concatenate([[0.0], eq])).max())
    starts = [r["fill_time_utc"] for r in rows if r["role"] == role and r.get("fill_time_utc")]
    return {"role": role, "closed": len(closed),
            "open": sum(r["role"] == role and r["status"] == "FILLED" for r in rows),
            "signals": sum(r["role"] == role for r in rows),
            "skipped": sum(r["role"] == role and r["status"] == "SKIPPED" for r in rows),
            "expectancy_R": float(R.mean()) if len(R) else None, "total_R": float(R.sum()),
            "win_rate": float((R > 0).mean()) if len(R) else None, "max_dd_R": dd,
            "median_slippage": float(np.median(slips)) if slips else None, "n_slippage": len(slips),
            "first_fill_utc": min(starts) if starts else None}


def verdict(s: dict, crit: dict, now_utc=None) -> list[str]:
    """Bandingkan dengan frozen_strategies.yaml -> forward_test. Return daftar baris status."""
    import pandas as pd
    out = []
    if s["max_dd_R"] > 15:
        out.append("⛔ BERHENTI: penurunan (drawdown) lebih dari 15R")
    if s["n_slippage"] and s["closed"] >= 30 and s["median_slippage"] > 0.20:
        out.append("⛔ BERHENTI: slippage rata-rata di atas 0.20 setelah 30 trade")
    need = crit.get("min_trades_primary", 60)
    out.append(f"{'✅' if s['closed'] >= need else '⏳'} Jumlah trade selesai: {s['closed']} dari {need}")
    weeks_need = crit.get("min_duration_weeks", 12)
    if s["first_fill_utc"] and now_utc is not None:
        weeks = (pd.to_datetime(now_utc, utc=True) - pd.to_datetime(s["first_fill_utc"], utc=True)).days / 7
        out.append(f"{'✅' if weeks >= weeks_need else '⏳'} Lama uji: {weeks:.1f} dari {weeks_need} minggu")
    if s["expectancy_R"] is not None:
        out.append(f"{'✅' if s['expectancy_R'] > 0 else '❌'} Rata-rata per trade: {s['expectancy_R']:+.3f}R (harus di atas 0)")
    if s["median_slippage"] is not None:
        out.append(f"{'✅' if s['median_slippage'] <= 0.10 else '❌'} Slippage tengah: {s['median_slippage']:.3f} USD "
                   f"(maks 0.10, dari {s['n_slippage']} catatan)")
    out.append(f"{'✅' if s['max_dd_R'] <= 15 else '❌'} Penurunan terdalam: {s['max_dd_R']:.2f}R (maks 15R)")
    return out
