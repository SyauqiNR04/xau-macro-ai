"""Tes tim analis AI tahap 2a tanpa jaringan: klien LLM, penyaring angka, fakta, jurnal tim."""
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from xau import macro_context as mc  # noqa: E402
from xau.analysts import AgentJournal, Team, code_answers, format_team, pretty, tidy_points  # noqa: E402
from xau.coach import Backlog, hypotheses  # noqa: E402
from xau.points import macro_points, market_points  # noqa: E402
from xau.llm import LLM, LLMError, clean, drop_unverified_sentences, parse_response, unknown_numbers  # noqa: E402
from xau.telebot import esc  # noqa: E402

FACTS = "Harga XAUUSD 3587.519. ATR14 H1 6.2 USD. Zona RESISTANCE 3587.968-3590.463. yield 10Y 5.02."


def test_parse_json_and_sse():
    body = json.dumps({"model": "m1", "choices": [{"message": {"content": "halo"}}]})
    assert parse_response(body) == ("halo", "m1")
    sse = ('data: {"model":"g","choices":[{"delta":{"role":"assistant"}}]}\n\n'
           'data: {"model":"g","choices":[{"delta":{"content":"ha"}}]}\n\n'
           'data: {"model":"g","choices":[{"delta":{"content":"lo"}}]}\n\ndata: [DONE]\n')
    assert parse_response(sse) == ("halo", "g")
    assert parse_response(json.dumps({"choices": [{"message": {"content": None}}]}))[0] == ""


def test_clean_strips_think_and_markdown():
    assert clean("<think>rahasia</think>## Judul\n**Tebal** teks") == "Judul\nTebal teks"


def test_unknown_numbers_and_sentence_filter():
    assert unknown_numbers("Harga 3587.52 dekat resistance 3590.46.", FACTS) == []   # pembulatan ok
    assert unknown_numbers("Target berikutnya 3650.", FACTS) == ["3650"]
    assert unknown_numbers("Dalam 2 jam atau tahun 2027, 3 kali.", FACTS) == []      # kecil & tahun diabaikan
    assert unknown_numbers("Harga 3.587,52 dan 3,587.5 serta 3.587.", FACTS) == []    # format ribuan ID/EN
    assert unknown_numbers("Level 3.650,0 penting.", FACTS) == ["3.650,0"]
    text, dropped = drop_unverified_sentences("Harga 3587.5 di resistance. Bisa naik ke 3700! ATR 6.2.", FACTS)
    assert dropped == 1 and "3700" not in text and "3587.5" in text


class FakeLLM:
    def __init__(self, replies):
        self.replies, self.calls = list(replies), []

    def chat(self, system, user, **kw):
        self.calls.append((system, user))
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r, "fake-model"


def test_team_roles_filter_and_errors():
    llm = FakeLLM(["- Harga 3587.5 dekat resistance -> naik tertahan\n- Target 3700\nHipotesis: volatil → rugi",
                   LLMError("tidak terjangkau")])
    team = Team(llm)
    ans = [team.postmortem(FACTS), team.weekly(FACTS)]
    assert ans[0]["dropped"] == 1
    assert ans[0]["text"] == "• Harga 3587.5 dekat resistance → naik tertahan\n\nHipotesis: volatil → rugi"
    assert ans[1]["role"] == "pelatih" and ans[1]["error"] == "tidak terjangkau"
    sys_prompt, user = llm.calls[0]
    assert "Jangan memberi saran beli/jual" in sys_prompt and "hanya LONG" in sys_prompt and "sebab → akibat" in sys_prompt
    assert user.startswith("FAKTA:\n" + FACTS)
    msg = format_team("Uji <x>", ans, esc)
    assert "Uji &lt;x&gt;" in msg and "tidak tersedia" in msg and "1 kalimat" in msg
    assert "<b>Hipotesis:</b>" in msg and "Penjelasan AI" in msg


def test_tidy_points_fallback_paragraph_and_labels():
    assert tidy_points("Volatil tinggi. Harga berbalik. Hipotesis: a → b") == "• Volatil tinggi.\n• Harga berbalik.\n\nHipotesis: a → b"
    assert tidy_points("* satu\n1. dua\n• Ide: tiga") == "• satu\n• dua\n\nIde: tiga"
    assert tidy_points("• slippage -0.10 → baik") == "• slippage -0.10 → baik"
    assert tidy_points("") == ""


def test_pretty_escapes_html():
    assert pretty("Kesimpulan: a < b", esc) == "<b>Kesimpulan:</b> a &lt; b"


def test_research_points_still_feed_backlog(tmp_path):
    text = tidy_points("Ide: Batasi entry akhir pekan\n- Dugaan: lewat Jumat -> gap\n- Cara uji: data 2020-2024\n- Bukti: lemah\n"
                       "Ide: Jarak stop minimum\n- Dugaan: stop sempit -> kena noise")
    new = Backlog(tmp_path / "b.jsonl").add_from_text(text, "t", "m")
    assert [b["title"] for b in new] == ["Batasi entry akhir pekan", "Jarak stop minimum"]


def test_hypothesis_still_found():
    text = tidy_points("- a -> b\n- Hipotesis: volatil -> rugi (perlu diuji)")
    assert hypotheses([{"type": "postmortem", "text": text}]) == ["volatil → rugi (perlu diuji)"]


MARKET = {"price": 3636.788, "atr_h1": 10.96, "atr_h4": 25.99, "open_24h": 3606.428, "change_24h_usd": 30.36,
          "today_range_usd": 56.18, "range_vs_atr_h4": 2.16, "zones": [], "market_closed": True,
          "bias": {"h4": {"ema50_vs_ema200": "BEAR", "close_vs_ema50": "BEAR"},
                   "h1": {"ema20_vs_ema50": "BULL", "close_vs_ema20": "BEAR"},
                   "m15": {"ema20_vs_ema50": "BEAR", "close_vs_ema20": "BULL"}, "close": 3636.788}}
MACRO = {"DGS10": {"value": 5.02, "chg_5obs": 0.18}, "DFII10": {"value": 2.86, "chg_5obs": 0.09},
         "T10YIE": {"value": 2.17, "chg_5obs": 0.04}, "DTWEXBGS": {"value": 125.88, "chg_5obs": 0.72}}


def test_market_points():
    t = market_points(MARKET)
    assert "Harga 3636.788 (pasar tutup)" in t
    assert "• H4: EMA50 di bawah EMA200 → tren besar 🔴 bear" in t
    assert "• H1: EMA20 di atas EMA50, tetapi harga di bawah EMA20 → 🟡 campuran" in t
    assert "• 24 jam: 3606.43 → 3636.79 (+30.36 USD) → harga memantul naik" in t
    assert "volatilitas tinggi" in t and "H4 masih bear → sinyal BELI kemungkinan belum muncul" in t
    up = {k: {kk: "BULL" for kk in v} for k, v in MARKET["bias"].items() if k != "close"}
    m = {**MARKET, "bias": up, "live_bid": 3600.0, "zones": [{"kind": "SUPPORT", "low": 3590.0, "high": 3595.0},
                                                               {"kind": "RESISTANCE", "low": 3599.0, "high": 3601.0}]}
    t = market_points(m, setup={"direction": "LONG"})
    assert "searah dengan sinyal BELI" in t and "3606.43 → 3600.00 (-6.43 USD) → harga terkoreksi turun" in t
    assert "Support 3590.0–3595.0 → berada 5.00 USD di bawah harga" in t and "di dalam zona ini" in t


def test_macro_points_cause_and_effect():
    t = macro_points(MACRO, [])
    assert "• Yield 10Y: 4.84% → 5.02% (naik 0.18) → XAU 🔴 bear" in t
    assert "• Indeks dolar: 125.16 → 125.88 (naik 0.72) → XAU 🔴 bear" in t
    assert "• Ekspektasi inflasi: 2.13% → 2.17% (naik 0.04) → 🟢 sedikit mendukung XAU, tetapi kalah oleh real yield yang naik" in t
    assert "Kesimpulan: real yield dan dolar sama-sama naik → makro condong 🔴 bear" in t and "tidak ada di jadwal 48 jam" in t
    down = macro_points({"DGS10": {"value": 4.0, "chg_5obs": -0.1}, "DFII10": {"value": 2.0, "chg_5obs": 0.0},
                         "DTWEXBGS": {"error": "Timeout"}},
                        [{"event": "CPI (inflasi)", "time_utc": "2027-01-13 13:30:00+00:00", "impact": "tinggi"}])
    assert "4.10% → 4.00% (turun 0.10) → XAU 🟢 bull" in down and "tetap 2.00%" in down
    assert "CPI (inflasi): Rab 13 Jan 20:30 WIB → risiko gejolak tinggi" in down and "tidak ada di jadwal" not in down
    assert "arah makro tidak pasti" in macro_points({"error": "FRED_API_KEY kosong"}, [])


def test_macro_conclusion_uses_real_yield_and_dollar():
    def end(ry, dx, infl=0.05):
        m = {k: {"value": 2.0, "chg_5obs": v} for k, v in (("DFII10", ry), ("DTWEXBGS", dx), ("T10YIE", infl)) if v is not None}
        m["DGS10"] = {"value": 5.0, "chg_5obs": 0.5}      # yield nominal tidak ikut menentukan kesimpulan
        return macro_points(m, [])
    assert "sama-sama turun → makro condong 🟢 bull" in end(-0.1, -0.5)
    assert "mendukung XAU, karena real yield ikut turun" in end(-0.1, -0.5)
    assert "real yield naik, dolar turun → makro 🟡 campuran" in end(0.1, -0.5)
    assert "real yield tetap, dolar naik → makro condong 🔴 bear" in end(0.0, 0.5)
    assert "sama-sama tetap → makro ⚪ netral" in end(0.0, 0.0)
    assert "real yield naik, dolar belum ada datanya → makro condong 🔴 bear" in end(0.1, None)
    assert "Kesimpulan" not in end(None, None)
    assert "tertahan oleh real yield yang turun" in end(-0.1, 0.5, infl=-0.05)
    assert "kebutuhan pelindung nilai berkurang" in end(0.1, 0.5, infl=-0.05)


def test_code_answers_not_labeled_as_ai():
    msg = format_team("Analisa", code_answers(market_points(MARKET), macro_points(MACRO, [])), esc)
    assert "bukan AI" in msg and "Model:" not in msg and msg.count("<b>Kesimpulan:</b>") == 2


def test_llm_budget(monkeypatch):
    llm = LLM(base_url="http://127.0.0.1:9", max_calls_day=1)
    try:
        llm.chat("s", "u", retries=0)
    except LLMError:
        pass
    try:
        llm.chat("s", "u", retries=0)
        assert False
    except LLMError as e:
        assert "batas 1 panggilan" in str(e)


def test_agent_journal_snapshot_and_lessons(tmp_path):
    j = AgentJournal(tmp_path / "a.jsonl")
    j.append({"type": "snapshot", "role": "primary", "signal_key": "k1", "signal_candle_utc": "2026-12-28 13:00:00+00:00"})
    j.append({"type": "snapshot", "role": "primary", "signal_key": "k2", "signal_candle_utc": "2026-12-28 15:00:00+00:00"})
    j.append({"type": "postmortem", "role": "primary", "label": "x", "text": "t"})
    assert j.snapshot_for("primary", key="k1")["signal_key"] == "k1"
    assert j.snapshot_for("primary", before_utc="2026-12-28 14:00:00+00:00")["signal_key"] == "k1"
    assert j.snapshot_for("secondary", key="k1") is None
    assert len(j.lessons()) == 1


def test_release_calendar_offline(monkeypatch, tmp_path):
    monkeypatch.setenv("FRED_API_KEY", "")
    cpi = tmp_path / "cpi.csv"
    cpi.write_text("release_datetime_utc\n2027-01-13 13:30:00+00:00\n2026-12-10 13:30:00+00:00\n", encoding="utf-8")
    now = pd.Timestamp("2027-01-12 00:00", tz="UTC")       # Selasa
    fomc = pd.DatetimeIndex([pd.Timestamp("2027-01-27 19:00", tz="UTC")])
    cal = mc.release_calendar(now, 72, cpi, fomc)
    names = [e["event"] for e in cal]
    assert names[0] == "CPI (inflasi)" and any("Jobless" in n for n in names)   # Kamis 14 Jan
    assert all("FOMC" not in n for n in names)                                   # di luar 72 jam
    claims = next(e for e in cal if "Jobless" in e["event"])
    assert claims["time_utc"].startswith("2027-01-14 13:30")                     # 08:30 ET = 13:30 UTC


def test_market_facts_and_text(tmp_path):
    t = pd.date_range("2026-12-22 00:00", periods=48, freq="1h", tz="UTC")
    h1 = pd.DataFrame({"time": t, "open": 3580.0, "high": 3585.0, "low": 3575.0, "close": 3582.0})
    h1.to_csv(tmp_path / "x_h1.csv", index=False)
    h1.iloc[::4].to_csv(tmp_path / "x_h4.csv", index=False)
    bias = {"h4": {"ema50_vs_ema200": "BEAR", "close_vs_ema50": "BEAR"}, "h1": {"ema20_vs_ema50": "BEAR", "close_vs_ema20": "BULL"},
            "m15": {"ema20_vs_ema50": "BULL", "close_vs_ema20": "BULL"}, "close": 3582.0}
    res = {"bias": bias, "last_closed_m5_open_utc": "2026-12-23 23:55:00+00:00",
           "nearby_zones": [{"kind": "SUPPORT", "low": 3570.0, "high": 3572.0}]}
    m = mc.market_facts(tmp_path, "x", res)
    assert m["atr_h1"] == 10.0 and m["zones"][0]["distance_usd"] == -11.0 and m["zones"][0]["distance_atr_h1"] == -1.1
    txt = mc.facts_text(market=m, calendar=[])
    assert "3582.0" in txt and "SUPPORT 3570.0-3572.0" in txt and "Tidak ada rilis" in txt
