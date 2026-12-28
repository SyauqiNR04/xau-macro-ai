"""Bot Telegram tahap 1 untuk strategi BEKU — UJI DEMO. Tidak membuka order.

Setiap candle M5 tutup (+20 detik): perbarui CSV dari MT5 -> pindai (frozen_live_signal.run_scan)
-> kirim notifikasi setup baru / perubahan status / posisi tutup -> catat ke
reports/forward_test_signals.csv. Ringkasan harian dikirim sekali sehari (default 06:00 UTC).
Perintah: /status /bias /news /help (hanya dari TELEGRAM_CHAT_ID).

Setup (sekali):
  1. Buat bot lewat @BotFather, salin token ke file .env (tidak di-commit):
         TELEGRAM_BOT_TOKEN=...
  2. Kirim pesan apa saja ke bot Anda, lalu:  python .\\scripts\\telegram_bot.py --get-chat-id
     Salin angka chat id ke .env:  TELEGRAM_CHAT_ID=...
  3. Buka MT5 dan login sendiri, lalu jalankan:  python .\\scripts\\telegram_bot.py

Uji tanpa Telegram:  python .\\scripts\\telegram_bot.py --once --dry-run [--no-mt5]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import traceback
from pathlib import Path

import pandas as pd
import requests
import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
from frozen_live_signal import run_scan  # noqa: E402
from xau import telebot as tb  # noqa: E402
from xau.journal import Journal, summarize, verdict  # noqa: E402
from xau import macro_context as mc  # noqa: E402
from xau.analysts import AgentJournal, Team, code_answers, format_team, pretty  # noqa: E402
from xau.points import macro_points, market_points  # noqa: E402
from xau.improve import fomc_times  # noqa: E402
from concurrent.futures import ThreadPoolExecutor  # noqa: E402
from xau.mt5_feed import update_raw  # noqa: E402
from xau import risk  # noqa: E402
from xau import coach  # noqa: E402
from xau import executor as ex  # noqa: E402
from xau import health  # noqa: E402
from xau.mt5_feed import TERMINAL  # noqa: E402

STATE = ROOT / "reports" / "telegram_bot_state.json"
LOG = ROOT / "reports" / "forward_test_signals.csv"
JOURNAL = ROOT / "reports" / "forward_test_journal.csv"
SELL_LOG = ROOT / "reports" / "sell_watch_signals.csv"
LOCK = ROOT / "reports" / "telegram_bot.lock"
AGENT_JOURNAL = ROOT / "reports" / "agent_journal.jsonl"
MACRO_CACHE = ROOT / "reports" / "macro_cache.json"
RISK_SHADOW = ROOT / "reports" / "risk_shadow.csv"
BACKLOG = ROOT / "reports" / "research_backlog.jsonl"
RISK_DEV_SUMMARY = ROOT / "reports" / "risk_shadow_dev_summary.csv"
CPI_CAL = ROOT / "data" / "processed" / "cpi_release_calendar.csv"


class Telegram:
    def __init__(self, token: str, dry_run: bool = False):
        self.base = f"https://api.telegram.org/bot{token}" if token else ""
        self.dry_run = dry_run

    def send(self, chat_id, text: str, reply_to: int | None = None) -> int | None:
        """Kirim pesan (dipecah per 4000 karakter). Return message_id potongan pertama."""
        if self.dry_run:
            print("\n--- [dry-run] pesan" + (f" (balasan ke {reply_to})" if reply_to else "") + " ---\n" + text)
            return None
        first = None
        for i in range(0, len(text), 4000):  # batas Telegram 4096 karakter
            data = {"chat_id": chat_id, "text": text[i:i + 4000], "parse_mode": "HTML",
                    "disable_web_page_preview": True}
            if reply_to:
                data["reply_to_message_id"] = reply_to
                data["allow_sending_without_reply"] = True
            try:
                r = requests.post(f"{self.base}/sendMessage", timeout=30, data=data)
            except requests.RequestException as e:
                print("Gagal kirim Telegram: " + re.sub(r"bot\d+:[\w-]+", "bot<TOKEN>", str(e)))
                continue
            if not r.ok:
                print(f"Gagal kirim Telegram: {r.status_code} {r.text[:200]}")
            elif first is None:
                first = r.json().get("result", {}).get("message_id")
        return first

    def updates(self, offset: int | None, timeout: int) -> list[dict]:
        if self.dry_run:
            time.sleep(timeout)
            return []
        r = requests.get(f"{self.base}/getUpdates", timeout=timeout + 15,
                         params={"offset": offset, "timeout": timeout, "allowed_updates": json.dumps(["message"])})
        r.raise_for_status()
        return r.json().get("result", [])


def load_state() -> dict:
    if STATE.exists():
        return json.loads(STATE.read_text(encoding="utf-8"))
    return {}


def save_state(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
    tmp.replace(STATE)


def now_utc() -> pd.Timestamp:
    return pd.Timestamp.now(tz="UTC")


def next_scan_time(t: pd.Timestamp, delay_s: int) -> pd.Timestamp:
    return t.floor("5min") + pd.Timedelta(minutes=5) + pd.Timedelta(seconds=delay_s)


class Bot:
    def __init__(self, args):
        load_dotenv(ROOT / ".env")
        self.args = args
        self.chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
        token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
        if not args.dry_run and (not token or not self.chat_id):
            sys.exit("TELEGRAM_BOT_TOKEN dan TELEGRAM_CHAT_ID harus ada di .env (lihat docstring).")
        self.tg = Telegram(token, dry_run=args.dry_run)
        self.state = load_state()
        self.journal = Journal(JOURNAL)
        self.result = None
        self.info = {"last_scan_utc": None, "last_update": None}
        # tim analis AI (tahap 2a): informatif, berjalan di thread terpisah agar sinyal tidak tertunda
        self.team_on = os.getenv("LLM_ENABLED", "1") != "0" and not args.no_team
        self.team = Team() if self.team_on else None
        self.agent_journal = AgentJournal(AGENT_JOURNAL)
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="tim-analis")
        # notifikasi sinyal ke akun lain di thread sendiri: tidak menunggu AI dan tidak menunda order admin
        self.viewer_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="sinyal-akun-lain")
        self._cal_cache = (None, [])
        self.backlog = coach.Backlog(BACKLOG)
        # grup Telegram: admin = semua perintah; anggota lain hanya PUBLIC_CMDS
        self.admins = {x.strip() for x in os.getenv("TELEGRAM_ADMIN_IDS", "").split(",") if x.strip()}
        if not self.admins and self.chat_id and not self.chat_id.startswith("-"):
            self.admins = {self.chat_id}  # chat pribadi: pemilik chat = admin
        self._analisa_last = 0.0
        # akun lain lewat chat pribadi: hanya yang diizinkan admin (TELEGRAM_VIEWER_IDS atau /izinkan)
        self.env_viewers = {x.strip() for x in os.getenv("TELEGRAM_VIEWER_IDS", "").split(",") if x.strip()}
        # eksekusi otomatis (khusus akun demo): hanya bila pengguna sendiri mengisi AUTO_TRADE=1 di .env
        self.auto_on = os.getenv("AUTO_TRADE", "0").strip() == "1" and not args.no_mt5
        roles = tuple(r.strip() for r in os.getenv("AUTO_ROLES", "primary,secondary").split(",") if r.strip())
        self.auto_cfg = ex.AutoConfig(risk_pct=float(os.getenv("AUTO_RISK_PCT", "1")),
                                      max_risk_pct=float(os.getenv("AUTO_MAX_RISK_PCT", "2")),
                                      basis=os.getenv("AUTO_BASIS", "balance").strip().lower(),
                                      dry_run=args.dry_run or os.getenv("AUTO_DRY_RUN", "0").strip() == "1",
                                      roles=roles)

    # --- cek kesiapan perangkat -------------------------------------------------------------
    def health_result(self) -> list[tuple]:
        mt = health.mt5_status(TERMINAL) if not self.args.no_mt5 else {"open": None}
        router = None
        if self.team_on:
            router = health.router_ok(os.getenv("LLM_BASE_URL") or "http://localhost:20128/v1",
                                      os.getenv("LLM_API_KEY", "").strip())
        return health.evaluate(power=health.power_on_ac(), mt5=mt, router=router, now=now_utc(),
                               auto_on=self.auto_on, team_on=self.team_on)

    def health_watch(self) -> None:
        """Dipanggil tiap scan. Kirim cek saat bot menyala, saat ada yang berubah (bertahan 2 scan),
        dan sekali sebelum pasar buka tiap Senin (Minggu 22:00 UTC = Senin 05:00 WIB)."""
        res = self.health_result()
        bad = ",".join(health.problems(res))
        st = self.state.setdefault("health", {"bad": "", "pending": None})
        t = now_utc()
        week = f"{t.isocalendar().year}-W{t.isocalendar().week:02d}"
        if not getattr(self, "_health_started", False):
            self._health_started = True
            st.update(bad=bad, pending=None)
            self.tg.send(self.chat_id, health.format_check(res, "🔌 <b>Bot menyala — cek kesiapan</b>"))
            return
        if t.weekday() == 6 and t.hour >= 22 and st.get("preopen") != week:
            st["preopen"] = week
            self.tg.send(self.chat_id, health.format_check(res, "🌅 <b>Pasar segera buka — cek kesiapan</b>"))
            st.update(bad=bad, pending=None)
            return
        if bad == st.get("bad"):
            st["pending"] = None
            return
        if st.get("pending") != bad:  # tunggu 1 scan lagi agar gangguan sesaat tidak memicu pesan
            st["pending"] = bad
            return
        prev = st.get("bad")
        st.update(bad=bad, pending=None)
        if bad:
            self.tg.send(self.chat_id, health.format_check(res, "⚠️ <b>Ada yang belum siap</b>"))
        elif prev:
            self.tg.send(self.chat_id, health.format_check(res, "✅ <b>Semua siap lagi</b>"))

    def viewers(self) -> set:
        return self.env_viewers | set(self.state.get("viewers", {}))

    def notify_viewers(self, events: list[dict]) -> None:
        """Kirim seluruh rangkaian sinyal strategi (baru, terpicu, batal, hasil) ke akun yang diizinkan."""
        self._notify_accounts(events, self.result["strategies"], self.state.setdefault("viewer_signals", {}),
                              lambda ev, counted: tb.fmt_viewer_event(self.result, ev, counted))

    @staticmethod
    def counted(ev: dict, strategies: dict) -> bool:
        """False bila setup terpicu tetapi strategi tidak membuka trade (mis. masih memegang posisi lain)."""
        if ev["type"] != "setup" or ev["kind"] != "TRIGGERED":
            return True
        return tb.triggered_trade_key(ev) in {tb.trade_key(ev["role"], t)
                                              for t in strategies[ev["role"]].get("trades_today", [])}

    def _notify_accounts(self, events: list[dict], strategies: dict, sent: dict, fmt) -> None:
        """Sinyal baru dikirim ke semua akun yang diizinkan. Kabar lanjutan hanya untuk akun yang menerima sinyal
        awalnya dan izinnya masih berlaku. ``sent``: key -> daftar akun."""
        ids = sorted(u for u in self.viewers() if u.lstrip("-").isdigit() and u != self.chat_id)
        for ev in events:
            if not ev["notify"]:
                continue
            counted = self.counted(ev, strategies)
            if ev["type"] == "setup" and ev["kind"] == "PENDING":
                to = ids
                if to:
                    sent[ev["key"]] = to
            else:
                to = [u for u in sent.pop(ev["key"], []) if u in ids]
                if to and ev["type"] == "setup" and ev["kind"] == "TRIGGERED" and counted:
                    sent[tb.triggered_trade_key(ev)] = to      # hasilnya nanti dikirim ke akun yang sama
            text = fmt(ev, counted) if to else ""
            for uid in to:
                self.viewer_worker.submit(self.tg.send, uid, text)
        for k in list(sent)[:-100]:
            sent.pop(k)

    def sell_watch(self, stamp: str) -> None:
        """Pantauan SELL: kirim ke admin dan akun yang diizinkan, catat ke file sendiri.
        Event-nya tidak pernah diberikan ke eksekutor atau jurnal forward test."""
        w = (self.result or {}).get("sell_watch")
        if not w or w.get("error"):
            if w:
                print(f"Pantauan SELL gagal: {w['error']}")
            return
        st = self.state.setdefault("sell_watch", {})
        first = "seen" not in st
        res = tb.sell_watch_result(self.result)
        events = tb.diff_events(res, st)
        tb.log_events(SELL_LOG, res, events, stamp)
        tb.prune_seen(st)
        for ev in events:
            if ev["notify"] and (not first or ev["kind"] == "PENDING"):
                self.tg.send(self.chat_id, tb.fmt_sell_watch(ev, self.counted(ev, res["strategies"])))
        self._notify_accounts(events, res["strategies"], st.setdefault("viewers", {}),
                              lambda ev, counted: tb.fmt_sell_watch(ev, counted, viewer=True))

    # --- eksekusi otomatis ----------------------------------------------------------------
    def broker(self):
        return ex.Mt5Broker(TERMINAL, dry_run=self.auto_cfg.dry_run)

    def auto_sync(self, events: list[dict]) -> None:
        try:
            with self.broker() as b:
                msgs = ex.Executor(b, self.state, self.auto_cfg).sync(journal=self.journal, result=self.result,
                                                                      events=events, now=now_utc())
        except Exception as e:
            traceback.print_exc()
            self.warn_once(f"Eksekusi otomatis gagal dijalankan: {type(e).__name__}: {e}")
            return
        for m in msgs:
            print("[auto] " + re.sub(r"<[^>]+>", "", m).replace("\n", " | "))
            self.tg.send(self.chat_id, m)

    def auto_text(self, arg: str | None) -> str:
        st = self.state.setdefault("auto", {"orders": {}, "paused": False, "warned": []})
        if arg in ("on", "off"):
            st["paused"] = arg == "off"
            save_state(self.state)
            if not self.auto_on:
                return "ℹ️ Saklar tersimpan, tetapi eksekusi otomatis belum aktif: isi <code>AUTO_TRADE=1</code> di .env lalu nyalakan ulang bot."
            return ("⏸ <b>Eksekusi otomatis DIJEDA.</b> Sinyal baru tidak akan dipasang. Order/posisi yang sudah ada tetap "
                    "dijaga (SL/TP, batas waktu) dan dicatat.\nLanjutkan dengan <code>/auto on</code>."
                    if st["paused"] else "▶️ <b>Eksekusi otomatis LANJUT.</b> Sinyal baru akan dipasang otomatis.")
        c = self.auto_cfg
        lines = ["🤖 <b>Eksekusi otomatis</b>"]
        if not self.auto_on:
            lines.append("Status: <b>MATI</b> (isi <code>AUTO_TRADE=1</code> di .env untuk menyalakan; khusus akun demo).")
        else:
            lines.append("Status: " + ("<b>DIJEDA</b> (/auto on untuk lanjut)" if st.get("paused") else "<b>AKTIF</b>")
                         + (" · <i>mode simulasi, tidak mengirim order</i>" if c.dry_run else ""))
        lines.append(f"Strategi: {', '.join(tb.ROLE_NAME.get(r, r) for r in c.roles)}")
        lines.append(f"Ukuran lot: risiko {c.risk_pct:g}% dari {'ekuitas' if c.basis == 'equity' else 'saldo'} per trade "
                     f"(dihitung ulang tiap order → ikut naik/turun bersama saldo). Batas: lot minimum dipakai bila risikonya ≤ {c.max_risk_pct:g}%.")
        lines.append("SL &amp; TP: persis dari sinyal strategi beku (TP 1,5R).")
        try:
            with self.broker() as b:
                a, sy = b.account(), b.symbol()
            lines.append(f"\n💼 Akun {'DEMO' if a['demo'] else '<b>REAL — eksekusi DITOLAK</b>'}: saldo {a['balance']:,.2f} {a['currency']}, "
                         f"ekuitas {a['equity']:,.2f}")
            lines.append("Algo Trading MT5: " + ("menyala ✅" if a["trade_allowed"] else "<b>mati</b> — nyalakan tombol Algo Trading di MT5"))
            basis = a["equity"] if c.basis == "equity" else a["balance"]
            for sl in (3.0, 4.0, 6.0):
                z = ex.size_lot(basis, c.risk_pct, sl, sy["contract"], sy["vol_min"], sy["vol_step"], sy["vol_max"], c.max_risk_pct)
                lines.append(f"• SL {sl:g} USD/oz → " + (f"{z['lot']} lot, risiko {z['risk_usd']} USD ({z['risk_pct']}%)"
                                                       if not z["skip"] else f"dilewati: {z['skip']}"))
        except Exception as e:
            lines.append(f"\n⚠️ Tidak bisa membaca akun MT5: {tb.esc(str(e))}")
        act = [(k, o) for k, o in st.get("orders", {}).items() if o.get("status") in ("pending", "open")]
        lines.append("\n<b>Order/posisi aktif</b>: " + ("tidak ada" if not act else ""))
        for k, o in act:
            lines.append(f"• #{k} {tb.ROLE_NAME.get(o['role'], o['role'])}: {'menunggu terpicu' if o['status'] == 'pending' else 'posisi terbuka'}, "
                         f"{o['volume']} lot, risiko {o['risk_usd']} USD")
        lines.append("\n/auto off — jeda · /auto on — lanjut")
        return "\n".join(lines)

    # --- tim analis ---------------------------------------------------------------------
    def calendar(self, hours: float = 48) -> list[dict]:
        t = now_utc()
        stamp, cal = self._cal_cache
        if stamp is None or t - stamp > pd.Timedelta(hours=1):
            cal = mc.release_calendar(t, 72, CPI_CAL, fomc_times())
            self._cal_cache = (t, cal)
        end = t + pd.Timedelta(hours=hours)
        return [e for e in cal if pd.Timestamp(e["time_utc"]) <= end and pd.Timestamp(e["time_utc"]) > t]

    def team_facts(self, setup: dict | None = None) -> tuple[str, str, list[dict]]:
        """Fakta teks (untuk jurnal AI) dan poin sebab-akibat pasar & makro yang disusun kode."""
        market = mc.market_facts(ROOT / "data" / "raw", "xauusdm", self.result)
        tick = self.info.get("tick") or {}
        if tick.get("bid") is not None:
            market["live_bid"], market["live_time_utc"] = round(tick["bid"], 3), tick["time_utc"]
            market["market_closed"] = now_utc() - pd.Timestamp(tick["time_utc"]) > pd.Timedelta(minutes=15)
        macro = mc.fred_macro(MACRO_CACHE, str(now_utc().date()))
        cal = self.calendar(48)
        return (mc.facts_text(market=market, setup=setup),
                mc.facts_text(macro=macro, calendar=cal, setup=setup),
                code_answers(market_points(market, setup), macro_points(macro, cal)))

    def submit(self, fn, *a) -> None:
        def run():
            try:
                fn(*a)
            except Exception as e:  # jangan sampai worker mati diam-diam
                traceback.print_exc()
                print(f"Tim analis gagal: {type(e).__name__}: {e}")
        self.worker.submit(run)

    def team_signal(self, ev: dict, journal_id: str | None, reply_to: int | None) -> None:
        if not self.team_on or self.agent_journal.snapshot_for(ev["role"], key=ev["key"]):
            return
        fm, fn, ans = self.team_facts(ev["item"])
        snap = {"type": "snapshot", "role": ev["role"], "signal_key": ev["key"], "journal_id": journal_id,
                "signal_candle_utc": ev["item"]["signal_candle_utc"], "direction": ev["item"]["direction"],
                "logged_utc": str(now_utc().floor("s")), "facts_market": fm, "facts_news": fn}

        def job():
            snap["analysis"] = {a["role"]: a["text"] for a in ans}
            self.agent_journal.append(snap)
            title = f"Analisa tim untuk sinyal #{journal_id}" if journal_id else "Analisa tim untuk sinyal"
            self.tg.send(self.chat_id, format_team(title, ans, tb.esc), reply_to=reply_to)
        self.submit(job)

    def team_daily(self, title: str, reply_to: int | None = None, chat: str | None = None) -> None:
        chat = chat or self.chat_id
        if not self.team_on:
            if title.startswith("Analisa sesuai"):
                self.tg.send(chat, "Tim analis dimatikan (LLM_ENABLED=0 atau --no-team).")
            return
        ans = self.team_facts()[2]
        self.submit(lambda: self.tg.send(chat, format_team(title, ans, tb.esc), reply_to=reply_to))

    def team_postmortem(self, role: str, outcome: str, key: str | None, entry_utc: str | None, label: str) -> None:
        if not self.team_on:
            return
        snap = self.agent_journal.snapshot_for(role, key=key, before_utc=entry_utc)
        ctx = (snap["facts_market"] + "\n" + snap["facts_news"]) if snap else "Konteks saat sinyal tidak tersimpan."
        facts = f"{ctx}\nHASIL ({label}): {outcome}"

        def job():
            a = self.team.postmortem(facts)
            self.agent_journal.append({"type": "postmortem", "role": role, "signal_key": key or (snap or {}).get("signal_key"),
                                       "label": label, "logged_utc": str(now_utc().floor("s")), "outcome": outcome,
                                       "text": a["text"], "model": a["model"], "error": a["error"]})
            self.tg.send(self.chat_id, format_team(f"Evaluasi trade ({label})", [a], tb.esc))
        self.submit(job)

    # --- manajer risiko (tahap 2b, mode bayangan) ---------------------------------------
    def risk_assess(self, ev: dict, journal_id: str | None, stamp: str) -> str:
        """Nilai sinyal, catat ke reports/risk_shadow.csv, kembalikan teks untuk pesan. Tidak memblokir apa pun."""
        try:
            item = ev["item"]
            market = mc.market_facts(ROOT / "data" / "raw", "xauusdm", self.result)
            macro = mc.fred_macro(MACRO_CACHE, str(now_utc().date()))
            ctx = risk.live_context(setup=item, role=ev["role"], result=self.result, market=market,
                                    macro=macro if isinstance(macro, dict) else {}, calendar=self.calendar(48),
                                    journal_rows=self.journal.rows, raw_dir=ROOT / "data" / "raw",
                                    hold_minutes=5 * int(item.get("max_hold_m5_candles") or 48))
            a = risk.assess(ctx)
            risk.log_shadow(RISK_SHADOW, {"logged_utc": stamp, "role": ev["role"],
                                          "mode": self.result["strategies"][ev["role"]]["mode"],
                                          "signal_key": ev["key"], "journal_id": journal_id,
                                          "signal_candle_utc": item.get("signal_candle_utc"),
                                          "direction": item.get("direction"), "verdict": a["verdict"],
                                          "flags": [f["code"] for f in a["flags"]], "context": ctx})
            return "\n\n" + risk.format_assessment(a, tb.esc)
        except Exception as e:  # penilaian risiko tidak boleh mengganggu sinyal
            traceback.print_exc()
            return f"\n\n🛡 Penilaian risiko tidak tersedia ({tb.esc(type(e).__name__)})"

    def risk_text(self) -> str:
        import csv as _csv
        rows = list(_csv.DictReader(open(RISK_SHADOW, encoding="utf-8"))) if RISK_SHADOW.exists() else []
        rep_ = risk.shadow_report(rows, self.journal.rows)
        lines = ["🛡 <b>Penilaian risiko vs hasil nyata</b>",
                 "Apakah sinyal yang dinilai berisiko memang lebih sering rugi?"]
        for role, r in rep_.items():
            lines.append(f"\n<b>{tb.ROLE_NAME.get(role, role)}</b>: {r['assessed']} dinilai, {r['pending']} belum selesai")
            for k, g in r["groups"].items():
                if g["n"]:
                    lines.append(f"• {risk.ICON[k]} {risk.LABEL[k]}: {g['n']} trade, rata-rata {g['mean_R']:+.2f}R, "
                                 f"menang {g['win_rate']:.0%}")
        lines.append("\n<i>Perlu puluhan trade per kelompok sebelum bisa disimpulkan. Selama uji, semua sinyal tetap diambil.</i>")
        return "\n".join(lines)

    # --- pelatih mingguan & peneliti (tahap 2c) -----------------------------------------
    def weekly_facts(self) -> dict:
        crit = yaml.safe_load((ROOT / "frozen_strategies.yaml").read_text(encoding="utf-8"))["forward_test"]
        return coach.weekly_facts(journal_rows=self.journal.rows, signal_rows=coach.read_csv_rows(LOG),
                                  shadow_rows=coach.read_csv_rows(RISK_SHADOW), agent_records=self.agent_journal.read(),
                                  crit=crit, now_utc=now_utc())

    def team_weekly(self, reply_to: int | None = None, with_research: bool = True) -> None:
        w = self.weekly_facts()
        facts, summary = coach.weekly_text(w), coach.weekly_html(w, tb.esc)
        if not self.team_on:
            self.tg.send(self.chat_id, summary, reply_to=reply_to)
            return

        def job():
            a = self.team.weekly(facts)
            self.agent_journal.append({"type": "weekly", "logged_utc": str(now_utc().floor("s")), "facts": facts,
                                       "text": a["text"], "model": a["model"], "error": a["error"]})
            msg = self.tg.send(self.chat_id, summary + "\n\n" + format_team("Catatan pelatih", [a], tb.esc),
                               reply_to=reply_to)
            if with_research:
                self._research_job(msg)
        self.submit(job)

    def _research_job(self, reply_to: int | None) -> None:
        facts = coach.research_facts(agent_records=self.agent_journal.read(),
                                     dev_summary_rows=coach.read_csv_rows(RISK_DEV_SUMMARY),
                                     journal_rows=self.journal.rows, backlog=self.backlog.read())
        a = self.team.research(facts)
        stamp = str(now_utc().floor("s"))
        new = self.backlog.add_from_text(a["text"], stamp, a["model"]) if a["text"] else []
        self.agent_journal.append({"type": "research", "logged_utc": stamp, "facts": facts, "text": a["text"],
                                   "model": a["model"], "error": a["error"], "new_ideas": [b["title"] for b in new]})
        extra = (f"\n\n📥 {len(new)} ide baru disimpan. Lihat dengan /riset daftar. "
                 "<i>Ide hanya diuji di data lama; strategi yang sedang diuji tidak berubah.</i>") if new else ""
        self.tg.send(self.chat_id, format_team("Ide dari peneliti", [a], tb.esc) + extra, reply_to=reply_to)

    def team_research(self, reply_to: int | None = None) -> None:
        if not self.team_on:
            self.tg.send(self.chat_id, "Tim analis dimatikan (LLM_ENABLED=0 atau --no-team).")
            return
        self.submit(self._research_job, reply_to)

    def backlog_text(self) -> str:
        items = self.backlog.read()
        if not items:
            return "🔬 Belum ada ide riset. Peneliti menulis ide setiap Sabtu atau lewat /riset."
        icon = {"usulan": "💡", "ditolak": "❌", "tidak layak": "🚫", "kandidat v4": "⭐"}
        lines = ["🔬 <b>Daftar ide riset</b>"]
        lines += [f"{icon.get(b['status'], '•')} {tb.esc(b['title'])} — <i>{tb.esc(b['status'])}</i>"
                  for b in items[-15:]]
        lines.append("\n💡 usulan · ⭐ lolos uji · ❌ gagal uji · 🚫 tidak layak diuji")
        return "\n".join(lines)

    def scan(self) -> None:
        if not self.args.no_mt5:
            try:
                added = update_raw(ROOT / "data" / "raw")
                self.info["last_update"] = f"OK {added}"
                self.info["tick"] = {"time_utc": added.get("tick_time_utc"), "bid": added.get("bid"),
                                     "ask": added.get("ask")}
            except Exception as e:  # MT5 tertutup / belum login: tetap pindai data yang ada
                self.info["last_update"] = f"GAGAL: {e}"
                self.warn_once(f"Data dari MT5 tidak bisa diambil ({e}). Pastikan MT5 terbuka dan sudah login ke akun demo.")
        self.result = run_scan(self.args.slippage, self.args.lookback_hours)
        t = now_utc()
        self.info["last_scan_utc"] = str(t.floor("s"))
        first_run = "seen" not in self.state
        events = tb.diff_events(self.result, self.state)
        tb.log_events(LOG, self.result, events, str(t.floor("s")))
        if first_run and not self.args.dry_run:
            # jangan banjiri chat dengan setup lama saat bot pertama kali menyala
            events = [e for e in events if e["kind"] == "PENDING"]
        stamp = str(t.floor("s"))
        for ev in events:
            if ev["type"] == "setup" and ev["kind"] in ("EXPIRED", "INVALIDATED"):
                self.journal.mark_not_triggered(ev["key"], ev["kind"])
            if not ev["notify"]:
                continue
            text = tb.format_event(self.result, ev)
            if ev["type"] == "setup" and ev["kind"] in ("PENDING", "TRIGGERED"):
                mode = self.result["strategies"][ev["role"]]["mode"]
                r = self.journal.register_signal(ev["key"], ev["role"], mode, ev["item"], stamp)
                if self.auto_on and ev["role"] in self.auto_cfg.roles and not self.state.get("auto", {}).get("paused"):
                    text += (f"\n\n🆔 <b>Sinyal #{r['id']}</b>\n"
                             f"🤖 Order dipasang otomatis oleh bot; terisi/tutup dicatat sendiri dari MT5.")
                else:
                    text += (f"\n\n🆔 <b>Sinyal #{r['id']}</b>\n"
                             f"Sudah terisi? kirim <code>/fill HARGA {r['id']}</code>\n"
                             f"Tidak diambil? kirim <code>/skip {r['id']}</code>")
                if not self.journal_has_risk(ev["key"]):
                    text += self.risk_assess(ev, r["id"], stamp)
            elif ev["type"] == "setup" and self.journal.by_key(ev["key"]):
                text += f"\n🆔 Sinyal #{self.journal.by_key(ev['key'])['id']}"
            msg_id = self.tg.send(self.chat_id, text)
            if ev["type"] == "setup" and ev["kind"] in ("PENDING", "TRIGGERED"):
                self.team_signal(ev, self.journal.by_key(ev["key"])["id"], msg_id)
            elif ev["type"] == "trade":
                t_ = ev["item"]
                self.team_postmortem(ev["role"], f"{t_['direction']} entry {t_['entry']} exit {t_['exit']} "
                                     f"({t_['exit_reason']}), {t_['R']:+.2f}R", None, t_["entry_time_utc"], "simulasi bot")
        if self.auto_on:
            self.auto_sync(events)
        self.journal.save()
        try:
            self.notify_viewers(events)
        except Exception as e:  # notifikasi akun lain tidak boleh mengganggu bot admin
            traceback.print_exc()
            print(f"Notifikasi akun lain gagal: {type(e).__name__}: {e}")
        try:
            self.sell_watch(stamp)
        except Exception as e:  # pantauan SELL tidak boleh mengganggu sinyal utama
            traceback.print_exc()
            print(f"Pantauan SELL gagal: {type(e).__name__}: {e}")
        for w in self.result.get("warnings", []):
            self.warn_once(w)
        today = str(t.date())
        if t.hour >= self.args.daily_hour_utc and self.state.get("daily_sent") != today:
            msg_id = self.tg.send(self.chat_id, tb.fmt_daily(self.result))
            self.state["daily_sent"] = today
            self.team_daily("Analisa tim harian", reply_to=msg_id)
        week = f"{t.isocalendar().year}-W{t.isocalendar().week:02d}"
        if t.weekday() == 5 and t.hour >= self.args.daily_hour_utc and self.state.get("weekly_sent") != week:
            # Sabtu: pasar tutup, rekap minggu yang baru selesai lalu usulan peneliti
            self.state["weekly_sent"] = week
            self.team_weekly()
        tb.prune_seen(self.state)
        save_state(self.state)
        n_set = sum(len(s["setups"]) for s in self.result["strategies"].values())
        print(f"[{self.info['last_scan_utc']}] scan OK: M5 {self.result['last_closed_m5_open_utc']}, "
              f"{n_set} setup dipantau, {len(events)} event; update: {self.info['last_update']}")

    def journal_has_risk(self, key: str) -> bool:
        if not RISK_SHADOW.exists():
            return False
        import csv as _csv
        with open(RISK_SHADOW, encoding="utf-8") as f:
            return any(r["signal_key"] == key for r in _csv.DictReader(f))

    def warn_once(self, text: str) -> None:
        key = f"{now_utc().date()}|{text[:80]}"
        warned = self.state.setdefault("warned", [])
        if key in warned:
            return
        warned.append(key)
        del warned[:-50]
        self.tg.send(self.chat_id, f"⚠️ {tb.esc(text)}")

    PUBLIC_CMDS = ("/start", "/help", "/status", "/bias", "/news", "/analisa")
    ANALISA_COOLDOWN_S = 600  # anggota non-admin: /analisa paling sering 1x per 10 menit (cegah spam)

    def note_unknown_chat(self, msg: dict) -> None:
        """Catat ID chat yang belum dikenal ke log (untuk mengisi TELEGRAM_CHAT_ID dengan ID grup)."""
        chat = msg.get("chat", {})
        cid = str(chat.get("id"))
        seen = self.state.setdefault("unknown_chats", [])
        if cid in seen:
            return
        seen.append(cid)
        del seen[:-20]
        print(f"[grup] pesan dari chat yang belum terdaftar: id={cid} tipe={chat.get('type')} "
              f"nama={chat.get('title') or chat.get('username')!r}. Isi TELEGRAM_CHAT_ID dengan id ini untuk memakainya.")

    def handle_viewer(self, msg: dict) -> None:
        """Chat pribadi akun lain. Balasan hanya ke chat orang itu sendiri; perintah terbatas."""
        uid = str((msg.get("from") or {}).get("id"))
        cid = str(msg["chat"]["id"])
        text = msg.get("text") or ""
        cmd = text.split()[0].split("@")[0].lower() if text else ""
        allowed = uid in self.viewers() or "*" in self.env_viewers
        if not allowed:
            asked = self.state.setdefault("access_asked", [])
            if uid in asked:
                return
            asked.append(uid)
            del asked[:-50]
            u = msg.get("from") or {}
            name = " ".join(x for x in (u.get("first_name"), u.get("last_name")) if x) or "?"
            uname = f" (@{u['username']})" if u.get("username") else ""
            self.tg.send(cid, "🔒 Akun Anda belum diizinkan memakai bot ini. Permintaan akses sudah diteruskan ke admin.")
            self.tg.send(self.chat_id, f"👤 <b>Permintaan akses</b> dari {tb.esc(name)}{tb.esc(uname)}, ID <code>{uid}</code>.\n"
                                       f"Izinkan: <code>/izinkan {uid}</code> · abaikan bila tidak kenal.")
            save_state(self.state)
            return
        if not cmd.startswith("/"):
            self.tg.send(cid, "Kirim /help untuk melihat perintah yang bisa dipakai.")
            return
        if cmd in ("/start", "/help"):
            self.tg.send(cid, tb.HELP_PUBLIC)
            return
        if cmd not in self.PUBLIC_CMDS:
            self.tg.send(cid, "🔒 Perintah ini khusus admin. Kirim /help untuk melihat perintah yang bisa dipakai.")
            return
        if self.result is None:
            self.tg.send(cid, "Bot baru menyala, data belum siap. Coba lagi dalam 5 menit.")
            return
        if cmd == "/analisa":
            wait = self.ANALISA_COOLDOWN_S - (time.time() - self._analisa_last)
            if wait > 0:
                self.tg.send(cid, f"⏳ /analisa baru saja dipakai. Coba lagi dalam {int(wait // 60) + 1} menit.")
                return
            self._analisa_last = time.time()
            msg_id = self.tg.send(cid, "🧠 Menyusun analisa pasar dan makro...")
            self.team_daily("Analisa sesuai permintaan", reply_to=msg_id, chat=cid)
            return
        self.tg.send(cid, {"/status": lambda: tb.fmt_status(self.result, self.info),
                           "/bias": lambda: tb.fmt_bias(self.result),
                           "/news": lambda: tb.fmt_news(self.result)}[cmd]())

    def users_command(self, cmd: str, args: list[str]) -> str:
        v = self.state.setdefault("viewers", {})
        if cmd == "/pengguna":
            ids = sorted(self.viewers())
            if not ids:
                return "👥 Belum ada akun lain yang diizinkan. Akun lain yang mengirim pesan ke bot akan muncul sebagai permintaan akses."
            return "👥 <b>Akun yang diizinkan</b> (notifikasi sinyal, /status /bias /news /analisa)\n" + "\n".join(
                f"• <code>{i}</code>" + (" (dari .env)" if i in self.env_viewers else "") for i in ids) + \
                "\n\nCabut: <code>/cabut ID</code>"
        if not args or not args[0].lstrip("-").isdigit():
            return f"Cara pakai: <code>{cmd} ID</code> (angka ID ada di pesan permintaan akses)."
        uid = args[0]
        if cmd == "/izinkan":
            v[uid] = str(now_utc().floor("s"))
            save_state(self.state)
            self.tg.send(uid, "✅ Akses Anda sudah diizinkan. Sinyal baru akan dikirim ke chat ini. "
                              "Kirim /help untuk melihat perintah.")
            return f"✅ ID <code>{uid}</code> diizinkan (notifikasi sinyal, /status /bias /news /analisa)."
        v.pop(uid, None)
        asked = self.state.setdefault("access_asked", [])
        if uid in asked:
            asked.remove(uid)
        save_state(self.state)
        note = " Catatan: ID ini juga ada di TELEGRAM_VIEWER_IDS (.env), hapus di sana juga." if uid in self.env_viewers else ""
        return f"🚫 Akses ID <code>{uid}</code> dicabut.{note}"

    def handle(self, upd: dict) -> None:
        msg = upd.get("message") or {}
        if msg.get("migrate_to_chat_id"):
            print(f"[grup] grup berubah menjadi supergroup, ID baru: {msg['migrate_to_chat_id']} "
                  f"(perbarui TELEGRAM_CHAT_ID)")
        chat = msg.get("chat", {})
        if str(chat.get("id")) != self.chat_id:
            if chat.get("type") == "private":
                self.handle_viewer(msg)
            else:
                self.note_unknown_chat(msg)
            return  # chat lain tidak pernah melihat isi chat admin
        cmd = (msg.get("text") or "").split()[0].split("@")[0].lower() if msg.get("text") else ""
        if not cmd.startswith("/"):
            return
        is_admin = str((msg.get("from") or {}).get("id")) in self.admins
        if not is_admin:
            if cmd in ("/start", "/help"):
                self.tg.send(self.chat_id, tb.HELP_PUBLIC)
                return
            if cmd not in self.PUBLIC_CMDS:
                self.tg.send(self.chat_id, "🔒 Perintah ini khusus admin. Kirim /help untuk melihat perintah yang bisa dipakai.",
                             reply_to=msg.get("message_id"))
                return
            if cmd == "/analisa":
                wait = self.ANALISA_COOLDOWN_S - (time.time() - self._analisa_last)
                if wait > 0:
                    self.tg.send(self.chat_id, f"⏳ /analisa baru saja dipakai. Coba lagi dalam {int(wait // 60) + 1} menit.",
                                 reply_to=msg.get("message_id"))
                    return
        if cmd == "/analisa":
            self._analisa_last = time.time()
        if cmd in ("/start", "/help"):
            self.tg.send(self.chat_id, tb.HELP)
            return
        if cmd == "/mingguan":
            msg_id = self.tg.send(self.chat_id, "🏋 Menyusun rekap 7 hari terakhir, tunggu sebentar...")
            self.team_weekly(reply_to=msg_id, with_research=False)
            return
        if cmd == "/riset":
            args_ = (msg.get("text") or "").split()[1:]
            if args_ and args_[0].lower() == "daftar":
                self.tg.send(self.chat_id, self.backlog_text())
                return
            msg_id = self.tg.send(self.chat_id, "🔬 Peneliti sedang mencari ide, tunggu sebentar (10–60 detik)...")
            self.team_research(reply_to=msg_id)
            return
        if cmd == "/cek":
            self.tg.send(self.chat_id, health.format_check(self.health_result()))
            return
        if cmd in ("/izinkan", "/cabut", "/pengguna"):
            self.tg.send(self.chat_id, self.users_command(cmd, (msg.get("text") or "").split()[1:]))
            return
        if cmd in ("/auto", "/stop"):
            a = (msg.get("text") or "").split()[1:]
            arg = "off" if cmd == "/stop" else (a[0].lower() if a else None)
            self.tg.send(self.chat_id, self.auto_text(arg))
            return
        if cmd == "/risiko":
            self.tg.send(self.chat_id, self.risk_text())
            return
        if cmd == "/sell":
            self.tg.send(self.chat_id, tb.fmt_sell_recap(coach.read_csv_rows(SELL_LOG)))
            return
        if cmd == "/pelajaran":
            self.tg.send(self.chat_id, self.lessons_text())
            return
        if cmd == "/analisa":
            if self.result is None:
                self.tg.send(self.chat_id, "Bot baru menyala, data belum siap. Coba lagi dalam 5 menit.")
                return
            msg_id = self.tg.send(self.chat_id, "🧠 Menyusun analisa pasar dan makro...")
            self.team_daily("Analisa sesuai permintaan", reply_to=msg_id)
            return
        if cmd in ("/fill", "/exit", "/skip", "/jurnal", "/rekap"):
            self.tg.send(self.chat_id, self.journal_command(cmd, msg["text"].split()[1:]))
            return
        if cmd not in ("/status", "/bias", "/news"):
            return
        if self.result is None:
            self.tg.send(self.chat_id, "Bot baru menyala, data belum siap. Coba lagi dalam 5 menit.")
            return
        text = {"/status": lambda: tb.fmt_status(self.result, self.info),
                "/bias": lambda: tb.fmt_bias(self.result),
                "/news": lambda: tb.fmt_news(self.result)}[cmd]()
        self.tg.send(self.chat_id, text)

    def journal_command(self, cmd: str, args: list[str]) -> str:
        stamp = str(now_utc().floor("s"))
        try:
            if cmd == "/fill":
                if not args:
                    return "Cara pakai: <code>/fill HARGA ID</code>\nContoh: <code>/fill 2650.45 3</code>"
                id_ = args[1] if len(args) > 1 else None
                spread = float(args[2]) if len(args) > 2 else None
                r = self.journal.fill(float(args[0].replace(",", ".")), stamp, id_, spread)
                self.journal.save()
                slip = float(r["entry_slippage"])
                return (f"✅ <b>Sinyal #{r['id']} tercatat terisi</b> di {r['fill_price']}\n"
                        f"Harga order {r['trigger_price']} → selisih (slippage) {slip:+.3f} USD"
                        f" {'(lebih buruk dari order)' if slip > 0 else '(sama/lebih baik)'}\n"
                        f"🛑 SL {r['stop_loss']} · 🎯 TP {r['take_profit']}\n\n"
                        f"Saat posisi tutup kirim: <code>/exit HARGA sl {r['id']}</code> "
                        f"(ganti sl dengan tp / time / manual sesuai penyebab)")
            if cmd == "/exit":
                if not args:
                    return "Cara pakai: <code>/exit HARGA sl|tp|time|manual ID</code>\nContoh: <code>/exit 2658.70 tp 3</code>"
                reason = args[1] if len(args) > 1 and not args[1].isdigit() else "manual"
                id_ = next((a for a in args[1:] if a.isdigit()), None)
                r = self.journal.exit(float(args[0].replace(",", ".")), stamp, reason, id_)
                self.journal.save()
                self.team_postmortem(r["role"], f"{r['direction']} fill {r['fill_price']} exit {r['exit_price']} "
                                     f"({r['exit_reason']}), {float(r['R']):+.2f}R, slippage entry {r['entry_slippage']}",
                                     r["signal_key"], r.get("fill_time_utc"), f"akun demo #{r['id']}")
                slip = f" · slippage keluar {float(r['exit_slippage']):+.3f} USD" if r["exit_slippage"] != "" else ""
                R_ = float(r["R"])
                why = {"sl": "stop loss", "tp": "take profit", "time": "batas waktu", "manual": "ditutup manual"}.get(
                    r["exit_reason"], r["exit_reason"])
                return (f"{'✅ <b>UNTUNG</b>' if R_ > 0 else '❌ <b>RUGI</b>'} — sinyal #{r['id']} ditutup di {r['exit_price']} ({why})\n"
                        f"Hasil: <b>{R_:+.2f}R</b>{slip}\n"
                        f"<i>Penulis jurnal AI akan mengirim evaluasi singkat. Lihat total di /rekap.</i>")
            if cmd == "/skip":
                id_ = args[0] if args and args[0].isdigit() else None
                note = " ".join(args[1:] if id_ else args)
                r = self.journal.skip(stamp, id_, note)
                self.journal.save()
                return f"⏭ Sinyal #{r['id']} dicatat <b>tidak diambil</b>." + (f" Alasan: {tb.esc(note)}" if note else "")
            if cmd == "/jurnal":
                rows = self.journal.rows[-8:]
                if not rows:
                    return "Jurnal masih kosong. Nomor sinyal (#ID) muncul di setiap pesan sinyal."
                st = {"SIGNAL": "⏳ belum dicatat", "FILLED": "🟢 terbuka", "CLOSED": "✔️ selesai",
                      "SKIPPED": "⏭ dilewati", "NOT_TRIGGERED": "⚪ tidak terpicu"}
                lines = ["📒 <b>Jurnal (8 terakhir)</b>"]
                for r in rows:
                    extra = f" · isi {r['fill_price']}" if r.get("fill_price") else ""
                    extra += f" → {r['exit_price']} = <b>{float(r['R']):+.2f}R</b>" if r.get("R") else ""
                    who = "utama" if r["role"] == "primary" else "pembanding"
                    lines.append(f"#{r['id']} {who} {tb.DIR_ID.get(r['direction'], r['direction'])} — "
                                 f"{st.get(r['status'], r['status'])}{extra}")
                return "\n".join(lines)
            return self.rekap()
        except ValueError as e:
            return f"⚠️ {tb.esc(e)}"

    def lessons_text(self) -> str:
        les = self.agent_journal.lessons(5)
        if not les:
            return "Belum ada evaluasi trade. Evaluasi ditulis otomatis setiap trade tutup."
        lines = ["📓 <b>Pelajaran dari 5 trade terakhir</b>"]
        for r in les:
            lines.append(f"\n<b>{tb.esc(r['label'])}</b> · {tb.local(r['logged_utc'])}\n<i>{tb.esc(r['outcome'])}</i>\n"
                         f"{pretty(r['text'] or 'Evaluasi tidak tersedia.', tb.esc)}")
        lines.append("\n<i>Pelajaran ini bahan riset; aturan trading tidak berubah selama uji.</i>")
        return "\n".join(lines)

    def rekap(self) -> str:
        crit = yaml.safe_load((ROOT / "frozen_strategies.yaml").read_text(encoding="utf-8"))["forward_test"]
        sim = pd.read_csv(LOG) if LOG.exists() else pd.DataFrame(columns=["role", "kind", "R", "logged_at_utc"])
        lines = ["📊 <b>Rekap forward test (akun demo)</b>"]
        for role in ("primary", "secondary"):
            s = summarize(self.journal.rows, role)
            label = tb.ROLE_NAME[role]
            lines.append(f"\n<b>{label}</b>\n{s['signals']} sinyal · {s['closed']} selesai · {s['open']} terbuka · "
                         f"{s['skipped']} dilewati")
            if s["closed"]:
                lines.append(f"Hasil: <b>{s['total_R']:+.2f}R</b> · menang {s['win_rate']:.0%} · "
                             f"rata-rata {s['expectancy_R']:+.3f}R per trade")
            ss = sim[(sim["role"] == role) & (sim["kind"] == "trade")]
            if s["first_fill_utc"] is not None:
                ss = ss[ss["logged_at_utc"] >= s["first_fill_utc"]]
            if len(ss):
                lines.append(f"Hitungan bot (pembanding): {len(ss)} trade, {ss['R'].sum():+.2f}R")
            if role == "primary":
                lines.append("\n<b>Syarat lulus uji</b>")
                lines += verdict(s, crit, now_utc())
        lines.append("\n<i>Syarat ditetapkan sebelum uji dimulai dan tidak diubah.</i>")
        return "\n".join(lines)

    def safe_scan(self) -> None:
        try:
            self.scan()
        except Exception as e:
            traceback.print_exc()
            self.warn_once(f"Scan gagal: {type(e).__name__}: {e}")
        try:
            self.health_watch()
            save_state(self.state)
        except Exception as e:
            traceback.print_exc()
            print(f"cek kesiapan gagal: {type(e).__name__}: {e}")

    def run(self) -> None:
        self.safe_scan()
        if self.args.once:
            return
        due = next_scan_time(now_utc(), self.args.delay_s)
        print(f"Bot berjalan. Scan berikutnya {due}. Ctrl+C untuk berhenti.")
        while True:
            wait = int(max(1, min(25, (due - now_utc()).total_seconds())))
            try:
                for upd in self.tg.updates(self.state.get("offset"), wait):
                    self.state["offset"] = upd["update_id"] + 1
                    self.handle(upd)
                save_state(self.state)
            except requests.RequestException as e:
                print("getUpdates gagal: " + re.sub(r"bot\d+:[\w-]+", "bot<TOKEN>", str(e)) + "; coba lagi")
                time.sleep(5)
            if now_utc() >= due:
                self.safe_scan()
                due = next_scan_time(now_utc(), self.args.delay_s)


_lock_handle = None


def acquire_single_instance() -> None:
    """Kunci file selama proses hidup; keluar bila bot lain sudah berjalan."""
    import msvcrt
    global _lock_handle
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    _lock_handle = open(LOCK, "a+")
    try:
        msvcrt.locking(_lock_handle.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        sys.exit("Bot lain sudah berjalan (reports/telegram_bot.lock terkunci).")


def get_chat_id() -> None:
    load_dotenv(ROOT / ".env")
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        sys.exit("Isi TELEGRAM_BOT_TOKEN di .env dulu.")
    for u in Telegram(token).updates(None, 1):
        chat = (u.get("message") or {}).get("chat", {})
        if chat:
            print(f"chat id: {chat.get('id')}  ({chat.get('type')}, {chat.get('username') or chat.get('title')})")
    print("Bila kosong: kirim pesan ke bot Anda dulu, lalu jalankan lagi.")


_ctrl_handler = None


def guard_console_signals() -> None:
    """Dijalankan dari run_bot.ps1 (XAU_IGNORE_CTRL_C=1): abaikan Ctrl+C/Ctrl+Break dari luar, dan catat ke log
    bila Windows menutup konsol, logoff, atau shutdown, supaya penyebab bot berhenti terlihat."""
    if os.getenv("XAU_IGNORE_CTRL_C") != "1" or os.name != "nt":
        return
    import ctypes
    import signal
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    names = {0: "Ctrl+C", 1: "Ctrl+Break", 2: "jendela konsol ditutup", 5: "logoff", 6: "shutdown Windows"}
    HANDLER = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)

    def handler(kind):
        try:
            print(f"[{now_utc().floor('s')}] sinyal dari Windows: {names.get(kind, kind)}"
                  + (" — diabaikan" if kind in (0, 1) else " — bot berhenti"), flush=True)
        except Exception:
            pass
        return 1 if kind in (0, 1) else 0

    global _ctrl_handler
    _ctrl_handler = HANDLER(handler)  # simpan referensi agar tidak dibuang garbage collector
    ctypes.windll.kernel32.SetConsoleCtrlHandler(_ctrl_handler, True)


def main():
    for stream in (sys.stdout, sys.stderr):  # konsol Windows (cp1252) tidak bisa cetak emoji
        stream.reconfigure(encoding="utf-8", errors="replace")
    guard_console_signals()
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="satu kali scan lalu keluar")
    ap.add_argument("--dry-run", action="store_true", help="cetak pesan ke konsol, tidak kirim ke Telegram")
    ap.add_argument("--no-mt5", action="store_true", help="jangan update data dari MT5")
    ap.add_argument("--no-team", action="store_true", help="matikan tim analis AI")
    ap.add_argument("--team-test", action="store_true", help="kirim satu analisa tim sekarang lalu keluar")
    ap.add_argument("--weekly-test", action="store_true", help="kirim rekap mingguan + usulan peneliti lalu keluar")
    ap.add_argument("--get-chat-id", action="store_true")
    ap.add_argument("--slippage", type=float, default=0.10)
    ap.add_argument("--lookback-hours", type=float, default=24.0)
    ap.add_argument("--daily-hour-utc", type=int, default=6)
    ap.add_argument("--delay-s", type=int, default=20, help="jeda setelah candle M5 tutup")
    args = ap.parse_args()
    if args.get_chat_id:
        get_chat_id()
        return
    if args.dry_run:
        global STATE, LOG, SELL_LOG, AGENT_JOURNAL, BACKLOG, RISK_SHADOW
        STATE = STATE.with_name("telegram_bot_state.dryrun.json")
        LOG = LOG.with_name("forward_test_signals.dryrun.csv")
        SELL_LOG = SELL_LOG.with_name("sell_watch_signals.dryrun.csv")
        AGENT_JOURNAL = AGENT_JOURNAL.with_name("agent_journal.dryrun.jsonl")
        BACKLOG = BACKLOG.with_name("research_backlog.dryrun.jsonl")
        RISK_SHADOW = RISK_SHADOW.with_name("risk_shadow.dryrun.csv")
    if not args.once:
        acquire_single_instance()  # dua bot yang sama-sama getUpdates akan saling tabrak (HTTP 409)
    bot = Bot(args)
    if args.weekly_test:
        t = now_utc()
        bot.state["weekly_sent"] = f"{t.isocalendar().year}-W{t.isocalendar().week:02d}"  # cegah kirim ganda
        bot.safe_scan()
        bot.team_weekly()
        bot.worker.shutdown(wait=True)
        return
    if args.team_test:
        bot.safe_scan()
        bot.team_daily("Uji tim analis")
        bot.worker.shutdown(wait=True)
        return
    bot.run()
    bot.worker.shutdown(wait=True)
    if args.dry_run and bot.result is not None:
        for f in (tb.fmt_status(bot.result, bot.info), tb.fmt_bias(bot.result), tb.fmt_news(bot.result)):
            bot.tg.send(None, f)


if __name__ == "__main__":
    main()
