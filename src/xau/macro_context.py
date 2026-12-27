"""Fakta deterministik untuk tim analis: kondisi pasar dari CSV MT5, data makro FRED, dan kalender rilis.

Semua angka dihitung di sini; model AI hanya merangkai kalimat dari fakta ini.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pandas as pd
import requests

FRED = "https://api.stlouisfed.org/fred"
MACRO_SERIES = {"DGS10": "yield Treasury 10Y (%)", "DFII10": "real yield 10Y / TIPS (%)",
                "T10YIE": "breakeven inflasi 10Y (%)", "DTWEXBGS": "indeks dolar AS luas (broad)"}
# id rilis FRED -> (nama, jam ET, dampak ke emas)
RELEASES = {10: ("CPI (inflasi)", "08:30", "tinggi"), 50: ("NFP / Employment Situation", "08:30", "tinggi"),
            54: ("PCE / Personal Income", "08:30", "tinggi"), 53: ("GDP", "08:30", "tinggi"),
            46: ("PPI", "08:30", "sedang"), 9: ("Retail Sales", "08:30", "sedang"),
            192: ("JOLTS", "10:00", "sedang"), 11: ("Employment Cost Index", "08:30", "sedang"),
            180: ("Initial Jobless Claims", "08:30", "rendah-sedang"), 13: ("Industrial Production", "09:15", "rendah")}


def _fred_key() -> str:
    return os.getenv("FRED_API_KEY", "").strip()


def fred_macro(cache: Path, today: str) -> dict:
    """Nilai terakhir dan perubahan 5 observasi untuk seri makro. Di-cache sekali per hari."""
    cache = Path(cache)
    if cache.exists():
        c = json.loads(cache.read_text(encoding="utf-8"))
        if c.get("day") == today:
            return c["data"]
    data = {}
    key = _fred_key()
    if not key:
        return {"error": "FRED_API_KEY kosong"}
    for sid, label in MACRO_SERIES.items():
        try:
            obs = requests.get(f"{FRED}/series/observations", timeout=30, params={
                "api_key": key, "file_type": "json", "series_id": sid, "sort_order": "desc", "limit": 10}).json()["observations"]
            vals = [(o["date"], float(o["value"])) for o in obs if o["value"] not in (".", "")]
            if len(vals) >= 2:
                last_d, last_v = vals[0]
                prev_v = vals[min(5, len(vals) - 1)][1]
                data[sid] = {"label": label, "date": last_d, "value": round(last_v, 3), "chg_5obs": round(last_v - prev_v, 3)}
        except Exception as e:  # jaringan/FRED bermasalah: lewati seri ini
            data[sid] = {"label": label, "error": type(e).__name__}
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps({"day": today, "data": data}, indent=1), encoding="utf-8")
    return data


def _et_to_utc(day: str, hhmm: str) -> pd.Timestamp:
    return pd.Timestamp(f"{day} {hhmm}").tz_localize("America/New_York").tz_convert("UTC")


def release_calendar(now: pd.Timestamp, hours: float, cpi_calendar: Path, fomc: pd.DatetimeIndex) -> list[dict]:
    """Rilis penting dalam ``hours`` ke depan (UTC). Sumber: kalender CPI lokal, FOMC, FRED (yang sudah
    dijadwalkan) dan aturan klaim mingguan (Kamis 08:30 ET). NFP dari FRED bila tersedia."""
    end = now + pd.Timedelta(hours=hours)
    out = {}

    def add(t, name, impact, source):
        if now < t <= end:
            out[(t, name)] = {"time_utc": str(t), "event": name, "impact": impact, "source": source}

    if Path(cpi_calendar).exists():
        cpi = pd.read_csv(cpi_calendar, encoding="utf-8-sig", usecols=["release_datetime_utc"])
        for t in pd.to_datetime(cpi.iloc[:, 0], utc=True):
            add(t, "CPI (inflasi)", "tinggi", "kalender CPI BLS")
    for t in fomc:
        add(t, "Keputusan FOMC", "tinggi", "kalender Fed")
    key = _fred_key()
    if key:
        try:
            r = requests.get(f"{FRED}/releases/dates", timeout=30, params={
                "api_key": key, "file_type": "json", "realtime_start": str(now.date()),
                "realtime_end": str(end.date()), "include_release_dates_with_no_data": "true",
                "limit": 1000, "sort_order": "asc"}).json()
            for d in r.get("release_dates", []):
                if d["release_id"] in RELEASES:
                    name, hhmm, impact = RELEASES[d["release_id"]]
                    add(_et_to_utc(d["date"], hhmm), name, impact, "FRED")
        except Exception:
            pass
    day = now.normalize()
    while day <= end:  # klaim mingguan: Kamis (bila FRED belum mencantumkan)
        if day.weekday() == 3 and not any(k[1] == "Initial Jobless Claims" and k[0].date() == day.date() for k in out):
            add(_et_to_utc(str(day.date()), "08:30"), "Initial Jobless Claims (perkiraan jadwal)", "rendah-sedang", "aturan mingguan")
        day += pd.Timedelta(days=1)
    return [out[k] for k in sorted(out)]


def _atr(df: pd.DataFrame, n: int = 14) -> float:
    pc = df["close"].shift()
    tr = pd.concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)
    return float(tr.tail(n).mean())


def market_facts(raw_dir: Path, prefix: str, result: dict) -> dict:
    """Ringkasan pasar dari candle tertutup: perubahan 24 jam, rentang hari ini, ATR, jarak ke zona."""
    h1 = pd.read_csv(Path(raw_dir) / f"{prefix}_h1.csv", usecols=["time", "open", "high", "low", "close"]).tail(400)
    h1["time"] = pd.to_datetime(h1["time"], utc=True)
    h4 = pd.read_csv(Path(raw_dir) / f"{prefix}_h4.csv", usecols=["time", "open", "high", "low", "close"]).tail(200)
    price = float(result["bias"]["close"])
    last = h1["time"].iloc[-1]
    day = h1[h1["time"].dt.normalize() == last.normalize()]
    d24 = h1[h1["time"] > last - pd.Timedelta(hours=24)]
    atr_h1, atr_h4 = _atr(h1), _atr(h4)
    zones = []
    for z in (result.get("nearby_zones") or [])[:5]:
        mid = (z["low"] + z["high"]) / 2
        zones.append({"kind": z["kind"], "low": z["low"], "high": z["high"],
                      "distance_usd": round(mid - price, 2), "distance_atr_h1": round((mid - price) / atr_h1, 2) if atr_h1 else None})
    return {"price": price, "last_m5_utc": result["last_closed_m5_open_utc"],
            "bias": result["bias"], "atr_h1": round(atr_h1, 2), "atr_h4": round(atr_h4, 2),
            "open_24h": round(float(d24["open"].iloc[0]), 3) if len(d24) else None,
            "change_24h_usd": round(price - float(d24["open"].iloc[0]), 2) if len(d24) else None,
            "high_24h": round(float(d24["high"].max()), 3) if len(d24) else None,
            "low_24h": round(float(d24["low"].min()), 3) if len(d24) else None,
            "today_range_usd": round(float(day["high"].max() - day["low"].min()), 2) if len(day) else None,
            "range_vs_atr_h4": round(float(day["high"].max() - day["low"].min()) / atr_h4, 2) if len(day) and atr_h4 else None,
            "zones": zones}


def facts_text(market: dict | None = None, macro: dict | None = None, calendar: list | None = None,
               setup: dict | None = None) -> str:
    """Fakta dalam teks sederhana untuk prompt (dan untuk verifikasi angka)."""
    L = []
    if market:
        b = market["bias"]
        if market.get("live_bid") is not None:
            L.append(f"Harga terkini XAUUSD (bid MT5) {market['live_bid']} pada {market['live_time_utc']} UTC.")
            if market.get("market_closed"):
                L.append("Pasar sedang TUTUP; harga terkini adalah harga penutupan terakhir.")
        L += [f"Harga penutupan candle M5 terakhir {market['price']} (candle {market['last_m5_utc']} UTC).",
              f"Tren H4: EMA50 vs EMA200 {b['h4']['ema50_vs_ema200']}, harga vs EMA50 {b['h4']['close_vs_ema50']}.",
              f"Tren H1: EMA20 vs EMA50 {b['h1']['ema20_vs_ema50']}, harga vs EMA20 {b['h1']['close_vs_ema20']}.",
              f"Tren M15: EMA20 vs EMA50 {b['m15']['ema20_vs_ema50']}, harga vs EMA20 {b['m15']['close_vs_ema20']}.",
              f"ATR14 H1 {market['atr_h1']} USD, ATR14 H4 {market['atr_h4']} USD.",
              f"Perubahan 24 jam {market['change_24h_usd']} USD; high 24 jam {market['high_24h']}, low 24 jam {market['low_24h']}.",
              f"Rentang hari ini {market['today_range_usd']} USD ({market['range_vs_atr_h4']} x ATR H4)."]
        for z in market["zones"]:
            L.append(f"Zona {z['kind']} {z['low']}-{z['high']}, jarak tengah zona {z['distance_usd']} USD "
                     f"({z['distance_atr_h1']} x ATR H1) dari harga.")
    if macro:
        for sid, m in macro.items():
            if isinstance(m, dict) and "value" in m:
                L.append(f"{m['label']}: dari {round(m['value'] - m['chg_5obs'], 3)} menjadi {m['value']} (data {m['date']}), "
                         f"perubahan 5 observasi {m['chg_5obs']:+}.")
    if calendar is not None:
        if calendar:
            for e in calendar:
                L.append(f"Jadwal rilis: {e['event']} pada {e['time_utc']} (dampak {e['impact']}, sumber {e['source']}).")
        else:
            L.append("Tidak ada rilis penting yang diketahui dalam periode ini.")
    if setup:
        o = setup["order"]
        L.append(f"Setup strategi: {setup['direction']} {o['type']} trigger {o['trigger_price']}, SL {o['stop_loss']}, "
                 f"TP {o['take_profit']}, risiko {o['risk_usd_per_oz']} USD/oz; zona {setup['zone']['kind']} "
                 f"{setup['zone']['low']}-{setup['zone']['high']}.")
    return "\n".join(L)


def nan_safe(x):
    return None if isinstance(x, float) and np.isnan(x) else x
