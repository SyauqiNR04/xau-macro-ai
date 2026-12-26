"""Tes tim analis AI tahap 2a tanpa jaringan: klien LLM, penyaring angka, fakta, jurnal tim."""
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from xau import macro_context as mc  # noqa: E402
from xau.analysts import AgentJournal, Team, format_team  # noqa: E402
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
    llm = FakeLLM(["Harga 3587.5 dekat resistance. Target 3700.", LLMError("tidak terjangkau")])
    ans = Team(llm).on_signal(FACTS, FACTS)
    assert ans[0]["role"] == "pasar" and ans[0]["dropped"] == 1 and "3700" not in ans[0]["text"]
    assert ans[1]["role"] == "news" and ans[1]["error"] == "tidak terjangkau"
    sys_prompt, user = llm.calls[0]
    assert "Jangan memberi saran beli/jual" in sys_prompt and "hanya LONG" in sys_prompt
    assert user.startswith("FAKTA:\n" + FACTS)
    msg = format_team("Uji <x>", ans, esc)
    assert "Uji &lt;x&gt;" in msg and "tidak tersedia" in msg and "1 kalimat" in msg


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
