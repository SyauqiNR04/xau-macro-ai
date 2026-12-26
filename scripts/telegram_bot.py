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
from xau.mt5_feed import update_raw  # noqa: E402

STATE = ROOT / "reports" / "telegram_bot_state.json"
LOG = ROOT / "reports" / "forward_test_signals.csv"
JOURNAL = ROOT / "reports" / "forward_test_journal.csv"
LOCK = ROOT / "reports" / "telegram_bot.lock"


class Telegram:
    def __init__(self, token: str, dry_run: bool = False):
        self.base = f"https://api.telegram.org/bot{token}" if token else ""
        self.dry_run = dry_run

    def send(self, chat_id, text: str) -> None:
        if self.dry_run:
            print("\n--- [dry-run] pesan ---\n" + text)
            return
        for i in range(0, len(text), 4000):  # batas Telegram 4096 karakter
            r = requests.post(f"{self.base}/sendMessage", timeout=30,
                              data={"chat_id": chat_id, "text": text[i:i + 4000], "parse_mode": "HTML",
                                    "disable_web_page_preview": True})
            if not r.ok:
                print(f"Gagal kirim Telegram: {r.status_code} {r.text[:200]}")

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

    def scan(self) -> None:
        if not self.args.no_mt5:
            try:
                added = update_raw(ROOT / "data" / "raw")
                self.info["last_update"] = f"OK {added}"
            except Exception as e:  # MT5 tertutup / belum login: tetap pindai data yang ada
                self.info["last_update"] = f"GAGAL: {e}"
                self.warn_once(f"Update MT5 gagal: {e}. Pastikan MT5 terbuka dan sudah login.")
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
                text += (f"\n🆔 <b>#{r['id']}</b> — setelah entry di demo: <code>/fill HARGA {r['id']}</code>"
                         f" | tidak diambil: <code>/skip {r['id']}</code>")
            elif ev["type"] == "setup" and self.journal.by_key(ev["key"]):
                text += f"\n🆔 #{self.journal.by_key(ev['key'])['id']}"
            self.tg.send(self.chat_id, text)
        self.journal.save()
        for w in self.result.get("warnings", []):
            self.warn_once(w)
        today = str(t.date())
        if t.hour >= self.args.daily_hour_utc and self.state.get("daily_sent") != today:
            self.tg.send(self.chat_id, tb.fmt_daily(self.result))
            self.state["daily_sent"] = today
        tb.prune_seen(self.state)
        save_state(self.state)
        n_set = sum(len(s["setups"]) for s in self.result["strategies"].values())
        print(f"[{self.info['last_scan_utc']}] scan OK: M5 {self.result['last_closed_m5_open_utc']}, "
              f"{n_set} setup dipantau, {len(events)} event; update: {self.info['last_update']}")

    def warn_once(self, text: str) -> None:
        key = f"{now_utc().date()}|{text[:80]}"
        warned = self.state.setdefault("warned", [])
        if key in warned:
            return
        warned.append(key)
        del warned[:-50]
        self.tg.send(self.chat_id, f"⚠️ {tb.esc(text)}")

    def handle(self, upd: dict) -> None:
        msg = upd.get("message") or {}
        if str(msg.get("chat", {}).get("id")) != self.chat_id:
            return  # abaikan chat lain
        cmd = (msg.get("text") or "").split()[0].split("@")[0].lower() if msg.get("text") else ""
        if cmd in ("/start", "/help"):
            self.tg.send(self.chat_id, tb.HELP)
            return
        if cmd in ("/fill", "/exit", "/skip", "/jurnal", "/rekap"):
            self.tg.send(self.chat_id, self.journal_command(cmd, msg["text"].split()[1:]))
            return
        if cmd not in ("/status", "/bias", "/news"):
            return
        if self.result is None:
            self.tg.send(self.chat_id, "Belum ada hasil scan. Tunggu candle M5 berikutnya.")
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
                    return "Format: /fill HARGA [ID] [SPREAD]"
                id_ = args[1] if len(args) > 1 else None
                spread = float(args[2]) if len(args) > 2 else None
                r = self.journal.fill(float(args[0].replace(",", ".")), stamp, id_, spread)
                self.journal.save()
                return (f"✅ #{r['id']} {r['direction']} fill {r['fill_price']} (trigger {r['trigger_price']}, "
                        f"slippage entry {float(r['entry_slippage']):+.3f})\n"
                        f"SL {r['stop_loss']} | TP {r['take_profit']}\n"
                        f"Saat tutup: <code>/exit HARGA sl|tp|time|manual {r['id']}</code>")
            if cmd == "/exit":
                if not args:
                    return "Format: /exit HARGA [sl|tp|time|manual] [ID]"
                reason = args[1] if len(args) > 1 and not args[1].isdigit() else "manual"
                id_ = next((a for a in args[1:] if a.isdigit()), None)
                r = self.journal.exit(float(args[0].replace(",", ".")), stamp, reason, id_)
                self.journal.save()
                slip = f", slippage exit {float(r['exit_slippage']):+.3f}" if r["exit_slippage"] != "" else ""
                return f"{'✅' if float(r['R']) > 0 else '❌'} #{r['id']} ditutup {r['exit_reason']} @ {r['exit_price']}: <b>{float(r['R']):+.2f}R</b>{slip}"
            if cmd == "/skip":
                id_ = args[0] if args and args[0].isdigit() else None
                note = " ".join(args[1:] if id_ else args)
                r = self.journal.skip(stamp, id_, note)
                self.journal.save()
                return f"⏭ #{r['id']} dicatat tidak diambil."
            if cmd == "/jurnal":
                rows = self.journal.rows[-8:]
                if not rows:
                    return "Jurnal masih kosong. ID muncul di setiap notifikasi setup."
                lines = ["<b>Jurnal forward test (8 terakhir)</b>"]
                for r in rows:
                    extra = f" fill {r['fill_price']}" if r.get("fill_price") else ""
                    extra += f" → {r['exit_price']} {r['exit_reason']} {float(r['R']):+.2f}R" if r.get("R") else ""
                    lines.append(f"#{r['id']} {r['mode']} {r['direction']} {r['status']}{extra}")
                return "\n".join(lines)
            return self.rekap()
        except ValueError as e:
            return f"⚠️ {tb.esc(e)}"

    def rekap(self) -> str:
        crit = yaml.safe_load((ROOT / "frozen_strategies.yaml").read_text(encoding="utf-8"))["forward_test"]
        sim = pd.read_csv(LOG) if LOG.exists() else pd.DataFrame(columns=["role", "kind", "R", "logged_at_utc"])
        lines = ["<b>Rekap forward test (akun demo)</b>"]
        for role in ("primary", "secondary"):
            s = summarize(self.journal.rows, role)
            label = {"primary": "v3 (utama)", "secondary": "intraday (pembanding)"}[role]
            lines.append(f"\n<b>{label}</b>: {s['signals']} sinyal, {s['closed']} tutup, {s['open']} terbuka, "
                         f"{s['skipped']} dilewati")
            if s["closed"]:
                lines.append(f"Total {s['total_R']:+.2f}R, win rate {s['win_rate']:.0%}")
            ss = sim[(sim["role"] == role) & (sim["kind"] == "trade")]
            if s["first_fill_utc"] is not None:
                ss = ss[ss["logged_at_utc"] >= s["first_fill_utc"]]
            if len(ss):
                lines.append(f"Simulasi bot pada periode sama: {len(ss)} trade, {ss['R'].sum():+.2f}R")
            if role == "primary":
                lines += verdict(s, crit, now_utc())
        lines.append("\n<i>Kriteria ditetapkan sebelum forward test (frozen_strategies.yaml).</i>")
        return "\n".join(lines)

    def safe_scan(self) -> None:
        try:
            self.scan()
        except Exception as e:
            traceback.print_exc()
            self.warn_once(f"Scan gagal: {type(e).__name__}: {e}")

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


def main():
    for stream in (sys.stdout, sys.stderr):  # konsol Windows (cp1252) tidak bisa cetak emoji
        stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="satu kali scan lalu keluar")
    ap.add_argument("--dry-run", action="store_true", help="cetak pesan ke konsol, tidak kirim ke Telegram")
    ap.add_argument("--no-mt5", action="store_true", help="jangan update data dari MT5")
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
        global STATE, LOG
        STATE = STATE.with_name("telegram_bot_state.dryrun.json")
        LOG = LOG.with_name("forward_test_signals.dryrun.csv")
    if not args.once:
        acquire_single_instance()  # dua bot yang sama-sama getUpdates akan saling tabrak (HTTP 409)
    bot = Bot(args)
    bot.run()
    if args.dry_run and bot.result is not None:
        for f in (tb.fmt_status(bot.result, bot.info), tb.fmt_bias(bot.result), tb.fmt_news(bot.result)):
            bot.tg.send(None, f)


if __name__ == "__main__":
    main()
