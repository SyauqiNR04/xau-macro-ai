"""Cek kesiapan perangkat untuk forward test, dengan langkah perbaikan berurutan untuk Telegram.

Urutan cek mengikuti urutan menyalakan: listrik laptop -> MT5 terbuka & login -> koneksi broker ->
Algo Trading (bila eksekusi otomatis aktif) -> 9router (bila tim AI aktif) -> data harga baru.
Fungsi pengumpul data (collect) dipisah dari logika (evaluate/format) agar mudah dites.
"""
from __future__ import annotations

import ctypes
import pandas as pd
import requests

# (kunci, judul, langkah perbaikan)
STEPS = {
    "power": ("Laptop tersambung ke charger",
              "Colokkan charger. Dengan baterai saja laptop tidur setelah 10 menit dan bot berhenti."),
    "mt5_open": ("MT5 terbuka",
                 "Buka aplikasi <b>MetaTrader 5 EXNESS</b> dari Start menu / desktop."),
    "mt5_login": ("MT5 login ke akun demo",
                  "Di MT5: File → Login to Trade Account, masuk ke akun <b>demo</b> Anda."),
    "mt5_demo": ("Akun yang login adalah akun demo",
                 "Akun yang login bukan demo. Ganti ke akun demo (eksekusi otomatis menolak akun real)."),
    "mt5_conn": ("MT5 tersambung ke server broker",
                 "Cek internet. Di pojok kanan bawah MT5 harus tampil kecepatan koneksi, bukan 'No connection'."),
    "algo": ("Tombol Algo Trading menyala",
             "Klik tombol <b>Algo Trading</b> di toolbar MT5 sampai hijau (atau Ctrl+E)."),
    "router": ("9router berjalan (tim AI)",
               "Buka PowerShell lalu ketik <code>9router</code> dan biarkan jendelanya terbuka."),
    "data": ("Data harga terbaru masuk",
             "Harga dari MT5 tidak bergerak padahal pasar buka. Cek koneksi MT5, lalu kirim /cek lagi."),
}


def power_on_ac() -> bool | None:
    """True bila tersambung charger, None bila tidak diketahui."""
    class S(ctypes.Structure):
        _fields_ = [("ACLineStatus", ctypes.c_byte), ("BatteryFlag", ctypes.c_byte),
                    ("BatteryLifePercent", ctypes.c_byte), ("SystemStatusFlag", ctypes.c_byte),
                    ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]
    try:
        s = S()
        if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(s)):
            return None
        return {0: False, 1: True}.get(s.ACLineStatus)
    except Exception:
        return None


def mt5_running() -> bool:
    import subprocess
    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq terminal64.exe", "/NH"], capture_output=True,
                             text=True, timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        return "terminal64.exe" in out.lower()
    except Exception:
        return True  # jangan memberi alarm palsu bila tasklist gagal


def mt5_status(terminal: str) -> dict:
    """Baca status MT5 tanpa membuka terminal baru (hanya bila prosesnya sudah jalan)."""
    st = {"open": mt5_running(), "login": None, "demo": None, "connected": None, "algo": None, "tick_time": None}
    if not st["open"]:
        return st
    try:
        import MetaTrader5 as mt5
        if not mt5.initialize(terminal, timeout=20000):
            return st
        try:
            a, t = mt5.account_info(), mt5.terminal_info()
            st["login"] = a is not None and bool(a.login)
            if a is not None:
                st["demo"] = a.trade_mode == mt5.ACCOUNT_TRADE_MODE_DEMO
            if t is not None:
                st["connected"] = bool(t.connected)
                st["algo"] = bool(t.trade_allowed)
            mt5.symbol_select("XAUUSDm", True)
            tk = mt5.symbol_info_tick("XAUUSDm")
            if tk is not None and tk.time:
                st["tick_time"] = pd.Timestamp(tk.time, unit="s", tz="UTC")
        finally:
            mt5.shutdown()
    except Exception:
        pass
    return st


def router_ok(base_url: str, api_key: str = "", timeout: float = 5) -> bool:
    try:
        h = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        r = requests.get(base_url.rstrip("/") + "/models", headers=h, timeout=timeout)
        return r.status_code < 500
    except requests.RequestException:
        return False


def market_open(now: pd.Timestamp) -> bool:
    """Perkiraan jam buka emas (UTC): Minggu 23:00 – Jumat 21:00, dengan jeda harian 21:00–22:00."""
    wd, h = now.weekday(), now.hour + now.minute / 60
    if wd == 5 or (wd == 6 and h < 23) or (wd == 4 and h >= 21):
        return False
    return not (21 <= h < 22)


def evaluate(*, power, mt5: dict, router: bool | None, now: pd.Timestamp, auto_on: bool, team_on: bool) -> list[tuple]:
    """Return daftar (kunci, ok) berurutan. ok None = tidak dicek / tidak diketahui."""
    res = [("power", power)]
    res.append(("mt5_open", mt5["open"]))
    if mt5["open"]:
        res.append(("mt5_login", mt5["login"]))
        if mt5["login"]:
            res.append(("mt5_demo", mt5["demo"]))
            res.append(("mt5_conn", mt5["connected"]))
            if auto_on:
                res.append(("algo", mt5["algo"]))
            if market_open(now) and mt5["connected"]:
                tt = mt5.get("tick_time")
                res.append(("data", tt is not None and (now - tt) <= pd.Timedelta(minutes=15)))
    if team_on:
        res.append(("router", router))
    return res


def problems(res: list[tuple]) -> list[str]:
    return [k for k, ok in res if ok is False]


def format_check(res: list[tuple], title: str = "🔌 <b>Cek kesiapan</b>") -> str:
    bad = problems(res)
    lines = [title]
    for k, ok in res:
        icon = "✅" if ok else ("❌" if ok is False else "❔")
        lines.append(f"{icon} {STEPS[k][0]}")
    if not bad:
        lines.append("\nSemua siap. Bot akan memantau dan memasang order sendiri.")
        return "\n".join(lines)
    lines.append("\n<b>Yang perlu dilakukan, berurutan:</b>")
    for i, k in enumerate(bad, 1):
        lines.append(f"{i}. {STEPS[k][1]}")
    lines.append("\nBot memeriksa lagi setiap 5 menit dan memberi tahu bila semua sudah siap. Cek manual: /cek")
    return "\n".join(lines)
