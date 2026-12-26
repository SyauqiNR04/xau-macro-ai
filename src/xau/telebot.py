"""Logika bot Telegram (tahap 1) yang bisa dites tanpa jaringan: format pesan, deteksi perubahan
status setup/trade, dan log forward test. Bot TIDAK membuka order; hanya memberi tahu.
"""
from __future__ import annotations

import csv
import html
from pathlib import Path

DISCLAIMER = "<i>Uji DEMO. Bukan saran finansial.</i>"
LOG_COLUMNS = ["logged_at_utc", "frozen_id", "role", "mode", "kind", "key", "direction", "status",
               "trigger_price", "entry", "stop_loss", "take_profit", "risk_usd_per_oz", "cancel_if_price_crosses",
               "exit", "exit_reason", "R", "failed_checks"]

STATUS_ID = {"PENDING": "MENUNGGU TRIGGER", "TRIGGERED": "TERPICU (entry)", "INVALIDATED": "BATAL",
             "EXPIRED": "KEDALUWARSA", "BLOCKED": "DIBLOKIR", "FILTERED": "TERSARING"}


def esc(x) -> str:
    return html.escape(str(x), quote=False)


def status_kind(status: str) -> str:
    return status.split(":")[0].split(" ")[0]


def setup_key(role: str, setup: dict) -> str:
    return f"{role}|{setup['signal_candle_utc']}|{setup['direction']}"


def trade_key(role: str, trade: dict) -> str:
    return f"{role}|trade|{trade['entry_time_utc']}"


def failed_checks(setup: dict) -> list[str]:
    return [k for k, v in setup.get("checks", {}).items() if not v]


def _label(result: dict, role: str) -> str:
    s = result["strategies"][role]
    return f"{esc(s['mode'])} ({esc(s.get('role_label', role))})"


def fmt_setup(result: dict, role: str, setup: dict) -> str:
    kind = status_kind(setup["status"])
    o = setup["order"]
    icon = {"PENDING": "🟡", "TRIGGERED": "🟢", "INVALIDATED": "⚪", "EXPIRED": "⚪", "BLOCKED": "🟠"}.get(kind, "•")
    lines = [f"{icon} <b>{STATUS_ID.get(kind, kind)}</b> — {setup['direction']} XAUUSD",
             f"Strategi: {_label(result, role)}",
             f"Candle sinyal (UTC): {esc(setup['signal_candle_utc'])}",
             f"Zona {esc(setup['zone']['kind'])}: {setup['zone']['low']} – {setup['zone']['high']}"
             f" ({setup['zone']['pivots']} pivot, {setup['zone']['timeframes']} TF)"]
    if kind in ("PENDING", "TRIGGERED"):
        lines += [f"Order: <b>{esc(o['type'])}</b> @ {o['trigger_price']}",
                  f"Entry est: {o['entry_est']} | SL: <b>{o['stop_loss']}</b> | TP: <b>{o['take_profit']}</b>",
                  f"Risiko: {o['risk_usd_per_oz']} USD/oz",
                  f"Batalkan bila harga menembus {o['cancel_if_price_crosses']}; berlaku {o['valid_for_m5_candles']} candle M5",
                  f"Tahan maks {o['max_hold_m5_candles']} candle M5"
                  + (f"; tutup paksa {o['force_close_utc'][0]:02d}:{o['force_close_utc'][1]:02d} UTC" if o.get("force_close_utc") else "")]
    if kind == "BLOCKED":
        lines.append(esc(setup["status"]))
    lines.append(DISCLAIMER)
    return "\n".join(lines)


def fmt_trade_closed(result: dict, role: str, t: dict) -> str:
    icon = "✅" if (t["R"] or 0) > 0 else "❌"
    return "\n".join([f"{icon} <b>POSISI DITUTUP ({esc(t['exit_reason'])})</b> — {t['direction']} XAUUSD",
                      f"Strategi: {_label(result, role)}",
                      f"Entry {t['entry']} ({esc(t['entry_time_utc'])}) → exit {t['exit']} ({esc(t['exit_time_utc'])})",
                      f"Hasil simulasi: <b>{t['R']:+.2f}R</b> (slippage asumsi)",
                      "Catat harga fill nyata di akun demo untuk mengukur slippage.", DISCLAIMER])


def fmt_bias(result: dict) -> str:
    b = result["bias"]
    arrow = {"BULL": "▲", "BEAR": "▼"}
    lines = [f"<b>Bias XAUUSD</b> (candle M5 terakhir {esc(result['last_closed_m5_open_utc'])} UTC)",
             f"Harga: {b['close']}",
             f"H4: EMA50 vs EMA200 {arrow[b['h4']['ema50_vs_ema200']]} {b['h4']['ema50_vs_ema200']}, "
             f"close vs EMA50 {arrow[b['h4']['close_vs_ema50']]}",
             f"H1: EMA20 vs EMA50 {arrow[b['h1']['ema20_vs_ema50']]} {b['h1']['ema20_vs_ema50']}, "
             f"close vs EMA20 {arrow[b['h1']['close_vs_ema20']]}",
             f"M15: EMA20 vs EMA50 {arrow[b['m15']['ema20_vs_ema50']]} {b['m15']['ema20_vs_ema50']}, "
             f"close vs EMA20 {arrow[b['m15']['close_vs_ema20']]}"]
    if b["h4"]["ema50_vs_ema200"] == "BEAR" or b["h1"]["ema20_vs_ema50"] == "BEAR":
        lines.append("Strategi beku hanya LONG dengan tren H4 &amp; H1 naik: saat ini kemungkinan besar tidak ada entry.")
    zones = result.get("nearby_zones") or []
    if zones:
        lines.append("Zona terdekat:")
        for z in zones[:4]:
            lo, hi = z.get("low", z.get("zone_low")), z.get("high", z.get("zone_high"))
            lines.append(f"• {esc(z.get('kind', z.get('zone_kind', '?')))} {lo} – {hi}")
    return "\n".join(lines)


def fmt_news(result: dict) -> str:
    news = result.get("upcoming_news_48h_utc") or []
    lines = ["<b>News yang dipakai strategi (48 jam ke depan, UTC)</b>"]
    lines += [f"• {esc(x)}" for x in news] or ["• tidak ada CPI/NFP"]
    lines.append(f"FOMC berikutnya: {esc(result.get('next_fomc_utc'))}")
    lines.append("<i>Hanya CPI, NFP (estimasi) dan FOMC yang dipakai filter. News lain belum.</i>")
    return "\n".join(lines)


def fmt_status(result: dict, scan_info: dict) -> str:
    lines = [f"<b>Status bot</b> — frozen {esc(result['frozen_id'])}",
             f"Scan terakhir: {esc(scan_info.get('last_scan_utc'))}",
             f"Data M5 terakhir: {esc(result['last_closed_m5_open_utc'])} UTC",
             f"Update MT5: {esc(scan_info.get('last_update'))}"]
    for role, s in result["strategies"].items():
        t = s["today"]
        lim = f"/{t['max_trades_day']}" if t["max_trades_day"] else ""
        lines.append(f"\n<b>{_label(result, role)}</b>: trade hari ini {t['trades']}{lim}, R tertutup {t['realized_R_closed']:+.2f}")
        if s.get("day_blocked"):
            lines.append(f"⛔ {esc(s['day_blocked'])}")
        for tr in s.get("trades_today", []):
            if tr["open"]:
                lines.append(f"• TERBUKA {tr['direction']} entry {tr['entry']} SL {tr['stop_loss']} TP {tr['take_profit']}"
                             f" (sementara {tr['unrealized_R']:+.2f}R)")
        active = [x for x in s["setups"] if status_kind(x["status"]) == "PENDING"]
        for x in active:
            lines.append(f"• MENUNGGU {x['direction']} {x['order']['type']} @ {x['order']['trigger_price']}")
        if not active and not any(tr["open"] for tr in s.get("trades_today", [])):
            lines.append("• tidak ada setup aktif")
    for w in result.get("warnings", []):
        lines.append(f"⚠️ {esc(w)}")
    return "\n".join(lines)


def fmt_daily(result: dict) -> str:
    parts = ["☀️ <b>Ringkasan harian</b>", fmt_bias(result), "", fmt_news(result)]
    for w in result.get("warnings", []):
        parts.append(f"⚠️ {esc(w)}")
    parts.append(DISCLAIMER)
    return "\n".join(parts)


HELP = ("<b>Bot sinyal XAUUSD (strategi beku, uji demo)</b>\n"
        "/status — setup aktif, posisi, batas harian\n"
        "/bias — arah tren H4/H1/M15 dan zona terdekat\n"
        "/news — CPI/NFP/FOMC yang dipakai filter\n"        "/analisa — analisa tim AI sekarang (pasar + news/makro)\n"
        "/pelajaran — 5 evaluasi trade terakhir dari penulis jurnal\n"
        "/risiko — rekap manajer risiko (mode bayangan) vs hasil nyata\n"
        "/mingguan — rekap 7 hari + evaluasi pelatih (otomatis tiap Sabtu)\n"
        "/riset — usulan ide v4 dari peneliti; /riset daftar — lihat backlog\n"
        "\n<b>Jurnal demo</b>\n"
        "/fill HARGA [ID] [SPREAD] — catat fill nyata\n"
        "/exit HARGA [sl|tp|time|manual] [ID] — catat exit nyata\n"
        "/skip [ID] [alasan] — sinyal tidak diambil\n"
        "/jurnal — 8 catatan terakhir\n"
        "/rekap — hasil forward test vs kriteria lulus\n"
        "/help — bantuan\n"
        "Bot tidak membuka order. Entry dilakukan manual di akun demo.")


def diff_events(result: dict, state: dict) -> list[dict]:
    """Bandingkan hasil scan dengan status yang sudah diketahui. Return daftar event baru dan
    perbarui ``state['seen']`` (key -> status terakhir)."""
    seen = state.setdefault("seen", {})
    events = []
    for role, s in result["strategies"].items():
        for setup in s["setups"]:
            key, kind = setup_key(role, setup), status_kind(setup["status"])
            prev = seen.get(key)
            if prev == kind:
                continue
            seen[key] = kind
            notify = kind != "FILTERED" and not (prev is None and kind in ("EXPIRED", "INVALIDATED"))
            events.append({"type": "setup", "role": role, "key": key, "kind": kind, "item": setup, "notify": notify})
        for t in s.get("trades_today", []):
            if t["open"]:
                continue
            key = trade_key(role, t)
            if seen.get(key) == "CLOSED":
                continue
            seen[key] = "CLOSED"
            events.append({"type": "trade", "role": role, "key": key, "kind": "CLOSED", "item": t, "notify": True})
    return events


def format_event(result: dict, ev: dict) -> str:
    if ev["type"] == "trade":
        return fmt_trade_closed(result, ev["role"], ev["item"])
    return fmt_setup(result, ev["role"], ev["item"])


def log_events(path: Path, result: dict, events: list[dict], now_utc: str) -> None:
    path = Path(path)
    new = not path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=LOG_COLUMNS)
        if new:
            w.writeheader()
        for ev in events:
            s = result["strategies"][ev["role"]]
            it = ev["item"]
            row = {"logged_at_utc": now_utc, "frozen_id": result["frozen_id"], "role": ev["role"], "mode": s["mode"],
                   "kind": ev["type"], "key": ev["key"], "direction": it["direction"]}
            if ev["type"] == "setup":
                o = it["order"]
                row.update(status=it["status"], trigger_price=o["trigger_price"], entry=o["entry_est"],
                           stop_loss=o["stop_loss"], take_profit=o["take_profit"],
                           risk_usd_per_oz=o["risk_usd_per_oz"], cancel_if_price_crosses=o["cancel_if_price_crosses"],
                           failed_checks=";".join(failed_checks(it)))
            else:
                row.update(status="CLOSED", entry=it["entry"], stop_loss=it["stop_loss"], take_profit=it["take_profit"],
                           exit=it["exit"], exit_reason=it["exit_reason"], R=it["R"])
            w.writerow(row)


def prune_seen(state: dict, keep: int = 500) -> None:
    """Buang key terlama (urutan sisip dict) agar file state tidak tumbuh tanpa batas."""
    seen = state.get("seen", {})
    for k in list(seen)[: max(0, len(seen) - keep)]:
        seen.pop(k)
