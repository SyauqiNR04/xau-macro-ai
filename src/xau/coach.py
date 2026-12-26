"""Tahap 2c: fakta untuk PELATIH MINGGUAN dan PENELITI. Semua angka dihitung di sini (deterministik);
LLM hanya merangkai kalimat dari fakta ini.

- Pelatih mingguan: rekap 7 hari (sinyal, disiplin pencatatan, hasil nyata vs simulasi bot, slippage,
  verdict manajer risiko, hipotesis dari penulis jurnal) dan progres terhadap kriteria forward test.
- Peneliti: mengubah hipotesis yang terkumpul menjadi rencana uji untuk v4 yang HANYA boleh diuji di data
  development (2020–2024). Strategi beku tidak berubah selama forward test; holdout tetap disegel.
"""
from __future__ import annotations

import csv
import json
import re
import threading
from pathlib import Path

import numpy as np
import pandas as pd

from .journal import summarize, verdict


def read_csv_rows(path: Path) -> list[dict]:
    path = Path(path)
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _t(x):
    try:
        t = pd.to_datetime(x, utc=True)
        return None if pd.isna(t) else t
    except (ValueError, TypeError):
        return None


def _in(ts, start, end) -> bool:
    t = _t(ts)
    return t is not None and start <= t < end


def _fmt(x, nd=2, sign=True, unit=""):
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return "belum ada"
    return (f"{x:+.{nd}f}" if sign else f"{x:.{nd}f}") + unit


HYP = re.compile(r"Hipotesis\s*:\s*(.+)", re.I)


def hypotheses(agent_records: list[dict], start=None, end=None) -> list[str]:
    out = []
    for r in agent_records:
        if r.get("type") != "postmortem" or not r.get("text"):
            continue
        if start is not None and not _in(r.get("logged_utc"), start, end):
            continue
        m = HYP.search(r["text"])
        if m:
            out.append(m.group(1).strip()[:300])
    return out


def weekly_facts(*, journal_rows, signal_rows, shadow_rows, agent_records, crit, now_utc, days=7) -> dict:
    end = pd.Timestamp(now_utc)
    end = end.tz_localize("UTC") if end.tzinfo is None else end
    start = end - pd.Timedelta(days=days)
    week = {"start_utc": str(start.floor("min")), "end_utc": str(end.floor("min")), "roles": {}}
    for role in ("primary", "secondary"):
        jr = [r for r in journal_rows if r["role"] == role]
        sig = [r for r in jr if _in(r.get("notified_utc"), start, end)]
        closed = [r for r in jr if r["status"] == "CLOSED" and _in(r.get("exit_time_utc"), start, end)]
        R = [float(r["R"]) for r in closed if r.get("R") not in ("", None)]
        slips = [float(r[k]) for r in jr for k in ("entry_slippage", "exit_slippage")
                 if r.get(k) not in ("", None) and _in(r.get("fill_time_utc"), start, end)]
        sim = [float(r["R"]) for r in signal_rows if r.get("role") == role and r.get("kind") == "trade"
               and r.get("R") not in ("", None) and _in(r.get("logged_at_utc"), start, end)]
        sh = [r for r in shadow_rows if r.get("role") == role and _in(r.get("logged_utc"), start, end)]
        cum = summarize(journal_rows, role)
        week["roles"][role] = {
            "signals": len(sig),
            "filled": sum(r["status"] in ("FILLED", "CLOSED") for r in sig),
            "skipped": sum(r["status"] == "SKIPPED" for r in sig),
            "not_triggered": sum(r["status"] == "NOT_TRIGGERED" for r in sig),
            "unrecorded": sum(r["status"] == "SIGNAL" for r in sig),
            "open_now": sum(r["status"] == "FILLED" for r in jr),
            "closed": len(R), "sum_R": float(sum(R)) if R else 0.0,
            "win_rate": float(np.mean([x > 0 for x in R])) if R else None,
            "median_slippage": float(np.median(slips)) if slips else None,
            "sim_closed": len(sim), "sim_sum_R": float(sum(sim)) if sim else 0.0,
            "risk_verdicts": {v: sum(r.get("verdict") == v for r in sh) for v in ("SETUJU", "RAGU", "TOLAK")},
            "cumulative": cum,
            "criteria": verdict(cum, crit, end) if role == "primary" else [],
        }
    week["hypotheses"] = hypotheses(agent_records, start, end)
    return week


def weekly_text(w: dict) -> str:
    L = [f"Periode: {w['start_utc']} sampai {w['end_utc']} (UTC)."]
    names = {"primary": "Strategi utama v3", "secondary": "Strategi pembanding intraday"}
    for role, r in w["roles"].items():
        c = r["cumulative"]
        L.append(f"{names[role]} minggu ini: {r['signals']} sinyal; {r['filled']} diambil, {r['skipped']} dilewati, "
                 f"{r['not_triggered']} tidak terpicu, {r['unrecorded']} belum dicatat; posisi terbuka sekarang {r['open_now']}.")
        L.append(f"{names[role]} hasil nyata minggu ini: {r['closed']} trade selesai, total {_fmt(r['sum_R'], unit='R')}, "
                 f"win rate {_fmt(None if r['win_rate'] is None else r['win_rate'] * 100, 0, False, '%')}, "
                 f"median slippage {_fmt(r['median_slippage'], 3, False)}. "
                 f"Simulasi bot minggu ini: {r['sim_closed']} trade, total {_fmt(r['sim_sum_R'], unit='R')}.")
        rv = r["risk_verdicts"]
        L.append(f"{names[role]} verdict manajer risiko minggu ini: SETUJU {rv['SETUJU']}, RAGU {rv['RAGU']}, TOLAK {rv['TOLAK']}.")
        L.append(f"{names[role]} kumulatif: {c['closed']} trade selesai, expectancy {_fmt(c['expectancy_R'], 3, unit='R')}, "
                 f"total {_fmt(c['total_R'], unit='R')}, max drawdown {_fmt(c['max_dd_R'], 2, False, 'R')}.")
    if w["roles"]["primary"]["criteria"]:
        L.append("Progres kriteria forward test strategi utama: " + "; ".join(
            re.sub(r"[^\w\s.,:/<>=≤+%-]", "", x).strip() for x in w["roles"]["primary"]["criteria"]) + ".")
    if w["hypotheses"]:
        L.append("Hipotesis dari penulis jurnal minggu ini: " + " | ".join(w["hypotheses"]))
    else:
        L.append("Belum ada hipotesis dari penulis jurnal minggu ini.")
    return "\n".join(L)


def weekly_html(w: dict, esc) -> str:
    """Ringkasan mingguan yang mudah dibaca (untuk Telegram)."""
    names = {"primary": "Strategi utama (v3)", "secondary": "Strategi pembanding (intraday)"}
    L = ["📅 <b>Rekap minggu ini</b>"]
    for role, r in w["roles"].items():
        c = r["cumulative"]
        L.append(f"\n<b>{names[role]}</b>")
        L.append(f"• Sinyal: {r['signals']} (diambil {r['filled']}, dilewati {r['skipped']}, tidak terpicu {r['not_triggered']})")
        if r["unrecorded"]:
            L.append(f"• ⚠️ {r['unrecorded']} sinyal <b>belum dicatat</b> — kirim /fill atau /skip")
        L.append(f"• Hasil nyata: {r['closed']} trade, {_fmt(r['sum_R'], unit='R')}"
                 + (f", menang {r['win_rate']:.0%}" if r["win_rate"] is not None else ""))
        L.append(f"• Hitungan bot: {r['sim_closed']} trade, {_fmt(r['sim_sum_R'], unit='R')}")
        if r["median_slippage"] is not None:
            L.append(f"• Slippage tengah: {r['median_slippage']:.3f} USD")
        rv = r["risk_verdicts"]
        if sum(rv.values()):
            L.append(f"• Cek risiko: 🟢 {rv['SETUJU']} · 🟡 {rv['RAGU']} · 🔴 {rv['TOLAK']}")
        L.append(f"• Sejak awal uji: {c['closed']} trade, {_fmt(c['total_R'], unit='R')}")
    if w["roles"]["primary"]["criteria"]:
        L.append("\n<b>Syarat lulus (strategi utama)</b>")
        L += [esc(x) for x in w["roles"]["primary"]["criteria"]]
    return "\n".join(L)


def research_facts(*, agent_records, dev_summary_rows, journal_rows, backlog) -> str:
    L = ["Aturan: strategi beku tidak boleh diubah selama forward test. Holdout 2025 ke atas disegel. "
         "Ide baru hanya boleh diuji di data development 2020-2024, lalu dibekukan sebagai versi baru dan "
         "diuji forward sendiri."]
    hyps = hypotheses(agent_records)[-15:]
    L.append("Hipotesis dari penulis jurnal (terbaru): " + (" | ".join(hyps) if hyps else "belum ada."))
    if dev_summary_rows:
        L.append("Diagnostik faktor risiko di data development (strategi, kelompok, jumlah trade, rata-rata R, "
                 "selisih dibanding sisanya, CI 90%):")
        for r in dev_summary_rows:
            if r["group"].startswith("faktor") and r["n"] not in ("0", ""):
                def f(k):
                    try:
                        v = float(r[k])
                        return "n/a" if np.isnan(v) else f"{v:+.3f}"
                    except (ValueError, TypeError):
                        return "n/a"
                L.append(f"- {r['strategy']} {r['group']}: n={r['n']}, mean {f('mean_R')}R, selisih {f('diff_vs_rest')}R, "
                         f"CI90 {f('ci90_lo')} s/d {f('ci90_hi')}")
    c = summarize(journal_rows, "primary")
    L.append(f"Forward test strategi utama sejauh ini: {c['closed']} trade selesai, expectancy "
             f"{_fmt(c['expectancy_R'], 3, unit='R')}. Sampel forward masih terlalu kecil untuk disimpulkan bila di bawah 30 trade.")
    if backlog:
        L.append("Ide yang sudah ada di backlog beserta statusnya (jangan diulang; ide berstatus ditolak sudah diuji "
                 "dan gagal): " + " | ".join(f"{b['title']} [{b.get('status', 'usulan')}]" for b in backlog[-10:]))
    return "\n".join(L)


_STOP = {"filter", "uji", "pada", "untuk", "dan", "di", "yang", "faktor", "v3", "reference", "intraday", "strategi"}


def _stems(title: str) -> set[str]:
    """Kata inti judul (5 huruf awal) agar 'volatile' dan 'volatilitas' dianggap sama."""
    words = re.findall(r"[a-z]+", title.lower().replace("_", " "))
    return {w[:5] for w in words if w not in _STOP and len(w) > 2}


def similar(a: str, b: str) -> bool:
    sa, sb = _stems(a), _stems(b)
    return bool(sa and sb) and len(sa & sb) / len(sa | sb) >= 0.6


class Backlog:
    """Backlog riset v4 (JSONL). Hanya catatan; tidak ada yang otomatis mengubah strategi."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()

    def read(self) -> list[dict]:
        if not self.path.exists():
            return []
        with self._lock, open(self.path, encoding="utf-8") as f:
            return [json.loads(x) for x in f if x.strip()]

    def set_status(self, match: str, status: str, note: str = "") -> int:
        """Ubah status entri yang judulnya mengandung `match` (tanpa beda huruf besar/kecil). Return jumlah entri."""
        items = self.read()
        n = 0
        for b in items:
            if match.lower() in b["title"].lower():
                b["status"] = status
                if note:
                    b["note"] = note
                n += 1
        if n:
            with self._lock, open(self.path, "w", encoding="utf-8") as f:
                for b in items:
                    f.write(json.dumps(b, ensure_ascii=False) + "\n")
        return n

    def add_from_text(self, text: str, logged_utc: str, model: str) -> list[dict]:
        """Ambil baris 'Ide: judul' dari tulisan peneliti dan simpan sebagai entri backlog berstatus 'usulan'."""
        known = [b["title"] for b in self.read()]
        new = []
        for m in re.finditer(r"\bIde\s*:\s*(.+?)(?=\.\s|\.$|\s+Ide\s*:|\n|$)", text, re.I):
            title = m.group(1).strip().rstrip(".")[:120]
            if any(title.lower() == k.lower() or similar(title, k) for k in known):
                continue
            known.append(title)
            new.append({"logged_utc": logged_utc, "title": title, "status": "usulan", "model": model})
        if new:
            with self._lock:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with open(self.path, "a", encoding="utf-8") as f:
                    for b in new:
                        f.write(json.dumps(b, ensure_ascii=False) + "\n")
        return new
