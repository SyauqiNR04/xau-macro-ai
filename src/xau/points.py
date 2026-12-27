"""Poin sebab-akibat analis pasar dan analis makro, disusun langsung oleh kode (tanpa AI).

Contoh: "Yield 10Y: 4.84% → 5.02% (naik 0.18) → XAU 🔴 bear". Aturannya kecenderungan umum, bukan
kepastian, dan hanya informatif: tidak mengubah sinyal strategi beku.
"""
from __future__ import annotations

import pandas as pd

from .telebot import local

BULL, BEAR, MIXED = "🟢 bull", "🔴 bear", "🟡 campuran"
# seri FRED -> (nama, satuan, efek ke emas bila naik, efek bila turun)
MACRO_EFFECT = {"DGS10": ("Yield 10Y", "%", BEAR, BULL),
                "DFII10": ("Real yield", "%", BEAR, BULL),
                "DTWEXBGS": ("Indeks dolar", "", BEAR, BULL),
                "T10YIE": ("Ekspektasi inflasi", "%", "🟢 sedikit bull", "🔴 sedikit bear")}
RISK_BY_IMPACT = {"tinggi": "risiko gejolak tinggi", "sedang": "risiko gejolak sedang"}
VOLATILE_X_ATR_H4 = 2.0  # sama dengan ambang faktor volatil manajer risiko


def _pos(v: str) -> str:
    return "di atas" if v == "BULL" else "di bawah"


def _tf_point(tf: str, cross: str, price: str) -> str:
    if cross == price:
        return f"• {tf}: EMA20 {_pos(cross)} EMA50 dan harga {_pos(price)} EMA20 → {BULL if cross == 'BULL' else BEAR}"
    return f"• {tf}: EMA20 {_pos(cross)} EMA50, tetapi harga {_pos(price)} EMA20 → {MIXED}"


def _day_point(market: dict, now: float, h4: str) -> str | None:
    start = market.get("open_24h")
    if start is None:
        return None
    chg = round(now - start, 2)
    if abs(chg) < 0.5 * (market.get("atr_h1") or 0) or chg == 0:
        effect = "harga cenderung mendatar"
    elif chg > 0:
        effect = "harga lanjut naik" if h4 == "BULL" else "harga memantul naik"
    else:
        effect = "harga terkoreksi turun" if h4 == "BULL" else "harga lanjut turun"
    return f"• 24 jam: {start:.2f} → {now:.2f} ({chg:+.2f} USD) → {effect}"


def _zone_point(z: dict, now: float) -> str:
    name = "Support" if z["kind"] == "SUPPORT" else "Resistance"
    if z["low"] <= now <= z["high"]:
        return f"• {name} {z['low']}–{z['high']} → harga sedang di dalam zona ini"
    below = z["high"] < now
    gap = now - z["high"] if below else z["low"] - now
    return (f"• {name} {z['low']}–{z['high']} → berada {gap:.2f} USD di {'bawah' if below else 'atas'} harga")


def market_points(market: dict, setup: dict | None = None) -> str:
    b = market["bias"]
    h4, h1 = b["h4"]["ema50_vs_ema200"], b["h1"]["ema20_vs_ema50"]
    now = float(market["live_bid"] if market.get("live_bid") is not None else market["price"])
    L = [f"Harga {now:.3f}" + (" (pasar tutup)" if market.get("market_closed") else ""),
         f"• H4: EMA50 {_pos(h4)} EMA200 → tren besar {BULL if h4 == 'BULL' else BEAR}",
         _tf_point("H1", h1, b["h1"]["close_vs_ema20"]),
         _tf_point("M15", b["m15"]["ema20_vs_ema50"], b["m15"]["close_vs_ema20"])]
    ratio = market.get("range_vs_atr_h4")
    if ratio is not None:
        vol = "tinggi" if ratio >= VOLATILE_X_ATR_H4 else "normal" if ratio >= 1 else "rendah sejauh ini"
        L.append(f"• Rentang harian {market['today_range_usd']} USD ({ratio}x ATR H4) → volatilitas {vol}")
    day = _day_point(market, now, h4)
    if day:
        L.append(day)
    zones = sorted(market.get("zones") or [], key=lambda z: max(z["low"] - now, now - z["high"], 0))
    L += [_zone_point(z, now) for z in zones[:2]]
    down = [tf for tf, v in (("H4", h4), ("H1", h1)) if v != "BULL"]
    if setup:
        end = ("tren H4 dan H1 naik → searah dengan sinyal BELI" if not down
               else f"tren {' dan '.join(down)} masih bear → belum searah dengan sinyal BELI")
    else:
        end = ("tren H4 dan H1 naik → sinyal BELI mungkin muncul" if not down
               else f"{' dan '.join(down)} masih bear → sinyal BELI kemungkinan belum muncul")
    return "\n".join(L + ["", f"Kesimpulan: {end}"])


def macro_points(macro: dict | None, calendar: list | None) -> str:
    L, up, down, n = [], 0, 0, 0
    for sid, (name, unit, if_up, if_down) in MACRO_EFFECT.items():
        m = (macro or {}).get(sid)
        if not isinstance(m, dict) or m.get("value") is None or m.get("chg_5obs") is None:
            continue
        n += 1
        chg, val = m["chg_5obs"], m["value"]
        if chg == 0:
            L.append(f"• {name}: tetap {val:.2f}{unit} → XAU ⚪ netral")
            continue
        effect = if_up if chg > 0 else if_down
        up, down = up + ("bull" in effect), down + ("bear" in effect)
        L.append(f"• {name}: {val - chg:.2f}{unit} → {val:.2f}{unit} ({'naik' if chg > 0 else 'turun'} {abs(chg):.2f}) → XAU {effect}")
    if L:
        L.insert(0, "Dibanding 5 data harian sebelumnya:")
    else:
        L.append("• Data yield dan dolar tidak tersedia → arah makro tidak pasti")
    events = calendar or []
    for e in events[:6]:
        L.append(f"• {e['event']}: {local(pd.Timestamp(e['time_utc']))} → {RISK_BY_IMPACT.get(e['impact'], 'risiko gejolak rendah')}")
    if not any(e["impact"] == "tinggi" for e in events):
        L.append("• CPI/NFP/PCE/GDP/FOMC: tidak ada di jadwal 48 jam → risiko kejutan rendah")
    if n:
        if down > up:
            end = f"{down} dari {n} faktor menekan emas → makro condong {BEAR}"
        elif up > down:
            end = f"{up} dari {n} faktor mendukung emas → makro condong {BULL}"
        else:
            end = f"faktor pendukung dan penekan seimbang → makro {MIXED}"
        L += ["", f"Kesimpulan: {end}"]
    return "\n".join(L)
