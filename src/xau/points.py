"""Poin sebab-akibat analis pasar dan analis makro, disusun langsung oleh kode (tanpa AI).

Contoh: "Yield 10Y: 4.84% → 5.02% (naik 0.18) → XAU 🔴 bear". Aturannya kecenderungan umum, bukan
kepastian, dan hanya informatif: tidak mengubah sinyal strategi beku.
"""
from __future__ import annotations

import pandas as pd

from .telebot import local

BULL, BEAR, MIXED = "🟢 bull", "🔴 bear", "🟡 campuran"
# seri FRED -> (nama, satuan); naik = menekan emas, kecuali ekspektasi inflasi (lihat _inflation_effect)
MACRO_NAME = {"DGS10": ("Yield 10Y", "%"), "DFII10": ("Real yield", "%"),
              "DTWEXBGS": ("Indeks dolar", ""), "T10YIE": ("Ekspektasi inflasi", "%")}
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


def _chg(macro: dict | None, sid: str) -> float | None:
    m = (macro or {}).get(sid)
    return m.get("chg_5obs") if isinstance(m, dict) and m.get("value") is not None else None


def _inflation_effect(chg: float, real_yield: float | None) -> str:
    """Inflasi naik mendukung emas (pelindung nilai) hanya bila suku bunga tidak naik lebih cepat (real yield)."""
    if chg > 0:
        if real_yield and real_yield > 0:
            return "🟢 sedikit mendukung XAU, tetapi kalah oleh real yield yang naik"
        if real_yield and real_yield < 0:
            return "🟢 mendukung XAU, karena real yield ikut turun"
        return "🟢 sedikit mendukung XAU sebagai pelindung nilai"
    if real_yield and real_yield < 0:
        return "🔴 sedikit menekan XAU, tetapi tertahan oleh real yield yang turun"
    return "🔴 sedikit menekan XAU, karena kebutuhan pelindung nilai berkurang"


def _macro_conclusion(real_yield: float | None, dollar: float | None) -> str | None:
    """Hanya real yield dan dolar: yield 10Y = real yield + ekspektasi inflasi, jadi menghitung semuanya
    berarti menghitung hal yang sama dua kali."""
    if real_yield is None and dollar is None:
        return None

    def word(v):
        return "belum ada datanya" if v is None else "naik" if v > 0 else "turun" if v < 0 else "tetap"
    a, b = word(real_yield), word(dollar)
    cause = f"real yield dan dolar sama-sama {a}" if a == b else f"real yield {a}, dolar {b}"
    signs = {(v > 0) - (v < 0) for v in (real_yield, dollar) if v is not None} - {0}
    if not signs:
        return f"{cause} → makro ⚪ netral"
    if len(signs) == 2:
        return f"{cause} → makro {MIXED}"
    return f"{cause} → makro condong {BEAR if signs == {1} else BULL}"


def macro_points(macro: dict | None, calendar: list | None) -> str:
    L = []
    real_yield, dollar = _chg(macro, "DFII10"), _chg(macro, "DTWEXBGS")
    for sid, (name, unit) in MACRO_NAME.items():
        chg = _chg(macro, sid)
        if chg is None:
            continue
        val = macro[sid]["value"]
        if chg == 0:
            L.append(f"• {name}: tetap {val:.2f}{unit} → XAU ⚪ netral")
            continue
        effect = _inflation_effect(chg, real_yield) if sid == "T10YIE" else f"XAU {BEAR if chg > 0 else BULL}"
        L.append(f"• {name}: {val - chg:.2f}{unit} → {val:.2f}{unit} ({'naik' if chg > 0 else 'turun'} {abs(chg):.2f}) → {effect}")
    if L:
        L.insert(0, "Dibanding 5 data harian sebelumnya:")
    else:
        L.append("• Data yield dan dolar tidak tersedia → arah makro tidak pasti")
    events = calendar or []
    for e in events[:6]:
        L.append(f"• {e['event']}: {local(pd.Timestamp(e['time_utc']))} → {RISK_BY_IMPACT.get(e['impact'], 'risiko gejolak rendah')}")
    if not any(e["impact"] == "tinggi" for e in events):
        L.append("• CPI/NFP/PCE/GDP/FOMC: tidak ada di jadwal 48 jam → risiko kejutan rendah")
    end = _macro_conclusion(real_yield, dollar)
    if end:
        L += ["", f"Kesimpulan: {end}"]
    return "\n".join(L)
