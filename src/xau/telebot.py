"""Logika bot Telegram (tahap 1) yang bisa dites tanpa jaringan: format pesan, deteksi perubahan
status setup/trade, dan log forward test. Bot TIDAK membuka order; hanya memberi tahu.
"""
from __future__ import annotations

import csv
import html
import os
from pathlib import Path

import pandas as pd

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


def triggered_trade_key(ev: dict) -> str:
    """Key trade yang lahir dari setup TERPICU ('TRIGGERED pada candle <waktu>')."""
    return trade_key(ev["role"], {"entry_time_utc": ev["item"]["status"].split("candle ", 1)[-1]})


def failed_checks(setup: dict) -> list[str]:
    return [k for k, v in setup.get("checks", {}).items() if not v]


ROLE_NAME = {"primary": "Strategi utama (v3)", "secondary": "Strategi pembanding (intraday)"}
DIR_ID = {"LONG": "BELI", "SHORT": "JUAL"}
ZONE_ID = {"SUPPORT": "support (lantai harga)", "RESISTANCE": "resistance (atap harga)"}
TZ_NAME = os.getenv("BOT_TZ_LABEL", "WIB")
TZ = os.getenv("BOT_TZ", "Asia/Jakarta")
HARI = ["Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min"]


def local(ts, with_day: bool = True) -> str:
    """Waktu UTC -> jam lokal (default WIB), mis. 'Sen 28 Des 20:30 WIB'."""
    if ts in (None, "", "None"):
        return "-"
    try:
        t = pd.Timestamp(ts)
        t = (t.tz_localize("UTC") if t.tzinfo is None else t).tz_convert(TZ)
    except (ValueError, TypeError):
        return esc(ts)
    bulan = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"][t.month - 1]
    day = f"{HARI[t.weekday()]} {t.day} {bulan} " if with_day else ""
    return f"{day}{t:%H:%M} {TZ_NAME}"


def _label(result: dict, role: str) -> str:
    return ROLE_NAME.get(role, esc(result["strategies"][role].get("role_label", role)))


def _dur(m5_candles) -> str:
    m = 5 * int(m5_candles)
    return f"{m} menit" if m < 60 else (f"{m // 60} jam" if m % 60 == 0 else f"{m // 60} jam {m % 60} menit")


def _lot_line(risk_per_oz: float) -> str | None:
    """Contoh ukuran lot untuk aturan uji (risiko % saldo demo), hanya jika BOT_DEMO_BALANCE diisi di .env."""
    try:
        bal = float(os.getenv("BOT_DEMO_BALANCE", "") or 0)
        pct = float(os.getenv("BOT_RISK_PCT", "1") or 1)
        size = float(os.getenv("BOT_CONTRACT_OZ", "100") or 100)
    except ValueError:
        return None
    if bal <= 0 or not risk_per_oz:
        return None
    lot = bal * pct / 100 / (risk_per_oz * size)
    return f"📐 Lot uji ({pct:g}% dari saldo demo {bal:,.0f}): ±{lot:.2f} lot"


def fmt_setup(result: dict, role: str, setup: dict) -> str:
    kind = status_kind(setup["status"])
    o, z, d = setup["order"], setup["zone"], setup["direction"]
    act = DIR_ID.get(d, d)
    head = {"PENDING": f"🟡 <b>SINYAL {act} — tunggu harga</b>",
            "TRIGGERED": f"🟢 <b>ORDER {act} TERPICU — posisi berjalan</b>",
            "INVALIDATED": f"⚪ <b>SINYAL {act} BATAL</b>",
            "EXPIRED": f"⚪ <b>SINYAL {act} KEDALUWARSA</b>",
            "BLOCKED": f"🟠 <b>SINYAL {act} DIBLOKIR</b>"}.get(kind, f"• <b>{esc(kind)}</b>")
    lines = [head, f"{_label(result, role)} · XAUUSD"]
    if kind in ("PENDING", "TRIGGERED"):
        lines += ["",
                  "📌 <b>Yang dilakukan di MT5 demo</b>" if kind == "PENDING" else "📌 <b>Posisi</b>",
                  f"Pasang <b>{esc(o['type'])}</b> di <b>{o['trigger_price']}</b>" if kind == "PENDING"
                  else f"Entry sekitar <b>{o['entry_est']}</b>",
                  f"🛑 Stop loss: <b>{o['stop_loss']}</b>",
                  f"🎯 Take profit: <b>{o['take_profit']}</b>"]
        lot = _lot_line(o["risk_usd_per_oz"])
        if lot:
            lines.append(lot)
        lines += ["", "⏳ <b>Aturan</b>"]
        if kind == "PENDING":
            lines.append(f"• Batalkan order jika harga {'turun di bawah' if d == 'LONG' else 'naik di atas'} "
                         f"{o['cancel_if_price_crosses']}, atau belum kena dalam {_dur(o['valid_for_m5_candles'])}")
        close = f"; tutup paksa {o['force_close_utc'][0]:02d}:{o['force_close_utc'][1]:02d} UTC" if o.get("force_close_utc") else ""
        lines.append(f"• Tahan paling lama {_dur(o['max_hold_m5_candles'])}{close}")
        lines += ["", "ℹ️ <b>Rincian</b>",
                  f"• Alasan: harga di zona {ZONE_ID.get(z['kind'], esc(z['kind']))} {z['low']}–{z['high']}"
                  f" (disentuh {z['pivots']}x, terlihat di {z['timeframes']} timeframe)",
                  f"• Jarak ke stop loss: {o['risk_usd_per_oz']} USD per oz (= 1R)",
                  f"• Candle sinyal: {local(setup['signal_candle_utc'])}"]
    elif kind in ("INVALIDATED", "EXPIRED"):
        why = "harga menembus sisi lain zona" if kind == "INVALIDATED" else "order tidak kena dalam batas waktu"
        lines += [f"Alasan: {why}.", "👉 Hapus order yang masih terpasang di MT5 (jika ada)."]
    elif kind == "BLOCKED":
        lines += [f"Alasan: {esc(setup['status'].split(':', 1)[-1].strip())}", "👉 Jangan pasang order untuk sinyal ini."]
    lines.append(DISCLAIMER)
    return "\n".join(lines)


def fmt_viewer_signal(result: dict, role: str, setup: dict) -> str:
    """Notifikasi sinyal untuk akun lain: hanya isi sinyal, tanpa lot, saldo, jurnal, atau laporan eksekusi admin."""
    kind, o, d = status_kind(setup["status"]), setup["order"], setup["direction"]
    act = DIR_ID.get(d, d)
    foot = "<i>Sinyal uji strategi, bukan saran finansial. Memasang atau tidak sepenuhnya keputusan Anda.</i>"
    if kind != "PENDING":
        why = {"INVALIDATED": "harga menembus sisi lain zona", "EXPIRED": "harga entry tidak kena dalam batas waktu"}.get(
            kind, "diblokir aturan strategi")
        return "\n".join([f"⚪ <b>SINYAL {act} BATAL</b>", f"{_label(result, role)} · XAUUSD · entry {o['trigger_price']}",
                          f"• {why} → sinyal tidak berlaku lagi", "• Kalau Anda memasang order ini → hapus order yang belum terisi", foot])
    close = f"; tutup paksa {o['force_close_utc'][0]:02d}:{o['force_close_utc'][1]:02d} UTC" if o.get("force_close_utc") else ""
    return "\n".join([
        f"🔔 <b>SINYAL {act} XAUUSD</b>", f"{_label(result, role)} · candle {local(setup['signal_candle_utc'])}", "",
        f"• Entry: <b>{esc(o['type'])}</b> di <b>{o['trigger_price']}</b>",
        f"• 🛑 Stop loss: <b>{o['stop_loss']}</b>", f"• 🎯 Take profit: <b>{o['take_profit']}</b>",
        f"• Harga {'turun di bawah' if d == 'LONG' else 'naik di atas'} {o['cancel_if_price_crosses']} sebelum entry → sinyal batal",
        f"• Entry belum kena dalam {_dur(o['valid_for_m5_candles'])} → sinyal batal",
        f"• Strategi menahan posisi paling lama {_dur(o['max_hold_m5_candles'])}{close}", "", foot])


def fmt_viewer_event(result: dict, ev: dict, counted: bool = True) -> str:
    """Seluruh rangkaian sinyal untuk akun lain: baru, terpicu, batal, dan hasil."""
    role, it = ev["role"], ev["item"]
    act = DIR_ID.get(it["direction"], it["direction"])
    foot = "<i>Hitungan bot, bukan saran finansial. Hasil Anda bisa berbeda.</i>"
    if ev["type"] == "trade":
        r = it["R"] or 0
        why = {"SL": "kena stop loss", "TP": "kena take profit", "TIME": "batas waktu tahan habis",
               "EOD": "tutup paksa akhir sesi"}.get(it["exit_reason"], esc(it["exit_reason"]))
        extra = ["• Strategi sudah menutup posisi; posisi Anda sendiri, bila ada, tidak ikut ditutup bot"] \
            if it["exit_reason"] in ("TIME", "EOD") else []
        return "\n".join([f"{'✅' if r > 0 else '❌'} <b>HASIL SINYAL {act}: {r:+.2f}R</b>", f"{_label(result, role)} · XAUUSD",
                          f"• {it['entry']} → {it['exit']} → {why}", *extra, foot])
    if ev["kind"] != "TRIGGERED":
        return fmt_viewer_signal(result, role, it)
    o = it["order"]
    note = "• Hasil akhirnya akan dikabari" if counted else \
        "• Strategi tidak menghitung sinyal ini (masih memegang posisi lain atau batas harian tercapai) → tidak ada kabar hasil"
    return "\n".join([f"🟢 <b>SINYAL {act} TERPICU</b>", f"{_label(result, role)} · XAUUSD · entry {o['trigger_price']}",
                      f"• 🛑 SL {o['stop_loss']} · 🎯 TP {o['take_profit']}", note, foot])


def fmt_trade_closed(result: dict, role: str, t: dict) -> str:
    r = t["R"] or 0
    head = "✅ <b>SIMULASI: TRADE UNTUNG</b>" if r > 0 else "❌ <b>SIMULASI: TRADE RUGI</b>"
    why = {"SL": "kena stop loss", "TP": "kena take profit", "TIME": "batas waktu tahan habis",
           "EOD": "tutup paksa akhir sesi"}.get(t["exit_reason"], esc(t["exit_reason"]))
    return "\n".join([head, f"{_label(result, role)} · {DIR_ID.get(t['direction'], t['direction'])} XAUUSD",
                      f"Hasil: <b>{r:+.2f}R</b> ({why})",
                      f"Entry {t['entry']} ({local(t['entry_time_utc'], False)}) → keluar {t['exit']} ({local(t['exit_time_utc'], False)})",
                      "",
                      "👉 Kalau Anda ikut, catat harga keluar nyata: <code>/exit HARGA sl|tp|time ID</code>",
                      "<i>Ini hitungan bot dengan slippage asumsi; hasil nyata Anda bisa sedikit beda.</i>", DISCLAIMER])


def _trend(v: str) -> str:
    return "naik ▲" if v == "BULL" else "turun ▼"


def fmt_bias(result: dict) -> str:
    b = result["bias"]
    h4, h1, m15 = b["h4"]["ema50_vs_ema200"], b["h1"]["ema20_vs_ema50"], b["m15"]["ema20_vs_ema50"]
    lines = [f"🧭 <b>Arah pasar XAUUSD</b> · harga {b['close']}",
             f"<i>data sampai {local(result['last_closed_m5_open_utc'])}</i>", "",
             f"• Tren besar (H4): <b>{_trend(h4)}</b>",
             f"• Tren menengah (H1): <b>{_trend(h1)}</b>",
             f"• Tren pendek (M15): <b>{_trend(m15)}</b>", ""]
    if h4 == "BULL" and h1 == "BULL":
        lines.append("✅ Kesimpulan: tren H4 dan H1 naik — sinyal BELI <b>mungkin muncul</b>.")
    else:
        lines.append("⏸ Kesimpulan: strategi hanya BELI saat tren H4 dan H1 naik — "
                     "saat ini <b>kemungkinan besar tidak ada entry</b>.")
    zones = result.get("nearby_zones") or []
    if zones:
        lines += ["", "📍 Zona terdekat:"]
        for z in zones[:4]:
            lo, hi = z.get("low", z.get("zone_low")), z.get("high", z.get("zone_high"))
            k = z.get("kind", z.get("zone_kind", "?"))
            lines.append(f"• {ZONE_ID.get(k, esc(k))}: {lo}–{hi}")
    lines.append(f"\n<i>Rincian: H4 {'EMA50 di atas' if h4 == 'BULL' else 'EMA50 di bawah'} EMA200; "
                 f"H1 & M15 memakai EMA20 vs EMA50.</i>")
    return "\n".join(lines)


def fmt_news(result: dict) -> str:
    news = result.get("upcoming_news_48h_utc") or []
    lines = ["📰 <b>Jadwal berita penting (48 jam)</b>"]
    lines += [f"• CPI/NFP: {local(x)}" for x in news] or ["• Tidak ada CPI/NFP dalam 48 jam"]
    lines.append(f"• FOMC (The Fed) berikutnya: {local(result.get('next_fomc_utc'))}")
    lines.append("\n<i>Bot otomatis tidak memberi sinyal di sekitar jadwal ini. "
                 "Berita lain dibahas di /analisa.</i>")
    return "\n".join(lines)


def fmt_status(result: dict, scan_info: dict) -> str:
    lines = ["📋 <b>Status bot</b>",
             f"Scan terakhir: {local(scan_info.get('last_scan_utc'))}",
             f"Data terakhir: {local(result['last_closed_m5_open_utc'])}"]
    upd = str(scan_info.get("last_update") or "")
    lines.append("MT5: ✅ tersambung" if upd.startswith("OK") else f"MT5: ⚠️ {esc(upd or 'belum dicek')}")
    tick = scan_info.get("tick") or {}
    if tick.get("bid") is not None:
        lines.append(f"Harga terkini: <b>{tick['bid']:.3f}</b> (bid, {local(tick['time_utc'])})")
        try:
            if pd.Timestamp.now(tz="UTC") - pd.Timestamp(tick["time_utc"]) > pd.Timedelta(minutes=15):
                lines.append("🌙 Pasar sedang tutup — bot menunggu pasar buka.")
        except (ValueError, TypeError):
            pass
    for role, s in result["strategies"].items():
        t = s["today"]
        lim = f" dari maks {t['max_trades_day']}" if t["max_trades_day"] else ""
        lines += ["", f"<b>{_label(result, role)}</b>",
                  f"Hari ini: {t['trades']} trade{lim}, hasil {t['realized_R_closed']:+.2f}R"]
        if s.get("day_blocked"):
            lines.append(f"⛔ {esc(s['day_blocked'])}")
        for tr in s.get("trades_today", []):
            if tr["open"]:
                lines.append(f"🟢 Posisi {DIR_ID.get(tr['direction'], tr['direction'])} terbuka: entry {tr['entry']}, "
                             f"SL {tr['stop_loss']}, TP {tr['take_profit']} (saat ini {tr['unrealized_R']:+.2f}R)")
        active = [x for x in s["setups"] if status_kind(x["status"]) == "PENDING"]
        for x in active:
            lines.append(f"🟡 Menunggu: {x['order']['type']} di {x['order']['trigger_price']}")
        if not active and not any(tr["open"] for tr in s.get("trades_today", [])):
            lines.append("Tidak ada sinyal aktif.")
    for w in result.get("warnings", []):
        lines.append(f"\n⚠️ {esc(w)}")
    return "\n".join(lines)


def fmt_daily(result: dict) -> str:
    parts = ["☀️ <b>Ringkasan pagi</b>", "", fmt_bias(result), "", fmt_news(result)]
    for w in result.get("warnings", []):
        parts.append(f"⚠️ {esc(w)}")
    parts.append(DISCLAIMER)
    return "\n".join(parts)


HELP = ("🤖 <b>Bot sinyal XAUUSD — uji akun demo</b>\n"
        "Order dipasang manual di MT5 demo, atau otomatis bila eksekusi otomatis dinyalakan (/auto).\n"
        "\n<b>Cek pasar</b>\n"
        "/status — sinyal aktif dan posisi hari ini\n"
        "/bias — arah tren dan zona terdekat\n"
        "/news — jadwal berita penting\n"
        "/analisa — poin sebab-akibat pasar &amp; berita\n"
        "\n<b>Catat trade (penting!)</b>\n"
        "/fill HARGA ID — order Anda terisi di harga ini\n"
        "/exit HARGA sl|tp|time ID — posisi ditutup\n"
        "/skip ID — sinyal tidak diambil\n"
        "/jurnal — catatan terakhir · /rekap — hasil vs syarat lulus\n"
        "\n<b>Eksekusi otomatis (khusus demo)</b>\n"
        "/auto — status, saldo &amp; ukuran lot · /auto off — jeda · /auto on — lanjut · /stop — jeda\n"
        "/cek — cek kesiapan laptop, MT5, Algo Trading, 9router\n"
        "\n<b>Akun lain</b> (chat pribadi: notifikasi sinyal, /status /bias /news /analisa)\n"
        "/izinkan ID · /cabut ID · /pengguna — daftar akun\n"
        "\n<b>Evaluasi</b>\n"
        "/risiko — penilaian risiko vs hasil nyata\n"
        "/pelajaran — evaluasi trade terakhir\n"
        "/mingguan — rekap 7 hari (otomatis tiap Sabtu)\n"
        "/sell — rekap pantauan SELL (simulasi, tanpa order)\n"
        "/riset — ide strategi berikutnya · /riset daftar — backlog\n"
        "\n<i>R = kelipatan risiko. +1R = untung sebesar jarak stop loss; −1R = rugi sebesar itu.</i>")


HELP_PUBLIC = ("🤖 <b>Bot sinyal XAUUSD — uji akun demo</b>\n"
               "Akses terbatas: cek pasar, analisa, dan notifikasi sinyal.\n"
               "\n<b>Cek pasar</b>\n"
               "/status — sinyal aktif dan posisi hari ini\n"
               "/bias — arah tren dan zona terdekat\n"
               "/news — jadwal berita penting\n"
               "/analisa — poin sebab-akibat pasar &amp; berita\n"
               "\n🔔 Sinyal baru, terpicu, batal, dan hasilnya dikirim otomatis ke chat pribadi akun yang diizinkan. Bot tidak memasang order untuk Anda.\n"
               "👁 Pesan PANTAUAN SELL hanya simulasi untuk dipantau, bukan ajakan entry.\n"
               "\n<i>Hanya untuk belajar dan uji coba, bukan saran keuangan.</i>")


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


def sell_watch_result(result: dict) -> dict:
    """Bungkus hasil pantauan SELL agar bisa memakai diff_events dan log_events tanpa menyentuh strategi beku."""
    return {"frozen_id": result.get("frozen_id"), "strategies": {"sell_watch": result["sell_watch"]}}


def fmt_sell_watch(ev: dict, counted: bool = True, viewer: bool = False) -> str:
    """``counted=False``: setup terpicu saat simulasi lain masih berjalan, jadi tidak akan ada hasilnya.
    ``viewer=True``: untuk akun lain, tanpa perintah khusus admin."""
    foot = "<i>Simulasi, bukan ajakan entry: bot tidak memasang order SELL. Di uji 2020–2024, SELL belum lulus. Bukan saran finansial.</i>"
    it = ev["item"]
    if ev["type"] == "trade":
        r = it["R"] or 0
        why = {"SL": "kena stop loss", "TP": "kena take profit", "TIME": "batas waktu tahan habis"}.get(
            it["exit_reason"], esc(it["exit_reason"]))
        return "\n".join([f"👁 <b>SIMULASI · PANTAUAN SELL selesai: {r:+.2f}R</b>",
                          f"• {it['entry']} → {it['exit']} → {why}", *([] if viewer else ["• Rekap: /sell"]), foot])
    o = it["order"]
    if ev["kind"] == "TRIGGERED":
        if not counted:
            return "\n".join([f"👁 <b>SIMULASI · PANTAUAN SELL terpicu</b> · entry {o['trigger_price']}",
                              "• Simulasi SELL lain masih berjalan → sinyal ini tidak dihitung, tidak ada kabar hasilnya", foot])
        return "\n".join(["👁 <b>SIMULASI · PANTAUAN SELL terpicu</b>", f"• Harga menyentuh {o['trigger_price']} → simulasi berjalan",
                          f"• 🛑 SL {o['stop_loss']} · 🎯 TP {o['take_profit']}", foot])
    if ev["kind"] != "PENDING":
        why = {"INVALIDATED": "harga menembus sisi lain zona", "EXPIRED": "harga entry tidak kena dalam batas waktu"}.get(
            ev["kind"], "diblokir aturan")
        return "\n".join([f"👁 <b>SIMULASI · PANTAUAN SELL batal</b> · entry {o['trigger_price']}", f"• {why} → tidak dihitung", foot])
    return "\n".join([
        "👁 <b>SIMULASI · PANTAUAN SELL XAUUSD</b>", f"candle {local(it['signal_candle_utc'])}", "",
        "• Tren H4 dan H1 turun, harga ditolak di resistance → arah SELL",
        f"• Entry simulasi: {o['trigger_price']} · 🛑 SL {o['stop_loss']} · 🎯 TP {o['take_profit']}",
        f"• Harga naik di atas {o['cancel_if_price_crosses']} atau belum kena dalam {_dur(o['valid_for_m5_candles'])} → batal", "", foot])


def fmt_sell_recap(rows: list[dict]) -> str:
    """Rekap hasil simulasi SELL dari log pantauan."""
    R = [float(r["R"]) for r in rows if r.get("kind") == "trade" and r.get("R") not in ("", None)]
    L = ["👁 <b>Rekap pantauan SELL</b> (simulasi, tanpa order)"]
    if R:
        L += [f"• Trade selesai: {len(R)}", f"• Total: <b>{sum(R):+.2f}R</b> · rata-rata {sum(R) / len(R):+.3f}R",
              f"• Menang: {sum(x > 0 for x in R)} dari {len(R)}"]
    else:
        L.append("• Belum ada trade SELL yang selesai")
    L.append("\n<i>Hasil simulasi dengan slippage asumsi 0.10. Di bawah 30 trade → belum bisa disimpulkan.</i>")
    return "\n".join(L)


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
