"""Pembaruan inkremental CSV data/raw dari MT5: hanya menambah candle yang SUDAH TUTUP.

Format kolom dan waktu sama dengan src/download_intraday_mt5.py (waktu bar MT5 dibaca sebagai UTC,
server Exness = UTC+0). Candle yang belum tutup tidak pernah ditulis, sehingga backtest dan live
melihat data yang sama.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

TERMINAL = r"C:\Program Files\MetaTrader 5 EXNESS\terminal64.exe"
TF_MINUTES = {"m5": 5, "m15": 15, "h1": 60, "h4": 240}


def _tail(path: Path) -> tuple[pd.Timestamp, int]:
    """(waktu baris terakhir, offset byte awal baris terakhir), tanpa memuat seluruh CSV."""
    with open(path, "rb") as f:
        f.seek(0, 2)
        size = f.tell()
        start = max(0, size - 4096)
        f.seek(start)
        chunk = f.read()
    body = chunk.rstrip(b"\r\n")
    cut = body.rfind(b"\n") + 1
    last_line = body[cut:].decode("utf-8")
    return pd.Timestamp(last_line.split(",")[0]).tz_convert("UTC"), start + cut


def last_time_in_csv(path: Path) -> pd.Timestamp:
    return _tail(path)[0]


def closed_new_bars(rates: pd.DataFrame, after: pd.Timestamp, tf_minutes: int, now: pd.Timestamp,
                    wall_now: pd.Timestamp | None = None, grace_min: float = 2.0) -> pd.DataFrame:
    """Pilih bar dengan waktu >= ``after`` yang sudah tutup.

    Bar dianggap tutup bila jam tick terakhir (``now``) sudah melewati akhir bar, ATAU jam dunia nyata
    (``wall_now``) sudah lewat akhir bar + ``grace_min`` menit. Syarat kedua perlu saat pasar tutup:
    tick terakhir berhenti di mis. 18:44:59, sehingga candle penutupan 18:40-18:45 tidak akan pernah
    'tutup' menurut jam tick padahal sudah final.

    Bar ``after`` (baris terakhir CSV) ikut diambil ulang: unduhan penuh bisa menyimpan candle
    yang masih berjalan, jadi baris itu diganti versi yang sudah tutup."""
    if rates.empty:
        return rates
    df = rates.copy()
    df["time"] = pd.to_datetime(df["time"], unit="s", utc=True)
    df = df.drop_duplicates(subset="time").sort_values("time")
    end = df["time"] + pd.Timedelta(minutes=tf_minutes)
    closed = end <= now
    if wall_now is not None:
        closed |= end <= wall_now - pd.Timedelta(minutes=grace_min)
    return df[(df["time"] >= after) & closed]


def update_raw(raw_dir: Path, symbol: str = "XAUUSDm", file_prefix: str = "xauusdm",
               terminal: str = TERMINAL) -> dict:
    """Tambahkan candle tertutup terbaru ke tiap CSV. Return {tf: jumlah_baris_baru}.

    Butuh terminal MT5 terbuka dan sudah login (login dilakukan sendiri oleh pengguna).
    """
    import MetaTrader5 as mt5

    tfs = {"m5": mt5.TIMEFRAME_M5, "m15": mt5.TIMEFRAME_M15, "h1": mt5.TIMEFRAME_H1, "h4": mt5.TIMEFRAME_H4}
    if not mt5.initialize(terminal, timeout=60000):
        raise RuntimeError(f"MT5 initialize gagal: {mt5.last_error()}")
    try:
        if not mt5.symbol_select(symbol, True):
            raise RuntimeError(f"Gagal memilih {symbol}: {mt5.last_error()}")
        tick = mt5.symbol_info_tick(symbol)
        if tick is None:
            raise RuntimeError(f"Tidak ada tick untuk {symbol}: {mt5.last_error()}")
        now = pd.Timestamp(tick.time, unit="s", tz="UTC")
        added = {}
        for name, tf in tfs.items():
            path = Path(raw_dir) / f"{file_prefix}_{name}.csv"
            last, last_offset = _tail(path)
            start = (last - pd.Timedelta(minutes=TF_MINUTES[name])).to_pydatetime()
            end = datetime.now(timezone.utc) + timedelta(days=1)
            rates = mt5.copy_rates_range(symbol, tf, start, end)
            if rates is None:
                raise RuntimeError(f"copy_rates_range {name} gagal: {mt5.last_error()}")
            new = closed_new_bars(pd.DataFrame(rates), last, TF_MINUTES[name], now,
                                  wall_now=pd.Timestamp.now(tz="UTC"))
            if len(new) and new["time"].iloc[0] == last:
                with open(path, "r+b") as f:  # ganti baris terakhir dengan versi yang sudah tutup
                    f.truncate(last_offset)
            if len(new):
                cols = pd.read_csv(path, nrows=0).columns
                new[list(cols)].to_csv(path, mode="a", header=False, index=False)
            added[name] = int((new["time"] > last).sum()) if len(new) else 0
        added["tick_time_utc"] = str(now)
        added["bid"], added["ask"] = float(tick.bid), float(tick.ask)
        return added
    finally:
        mt5.shutdown()
