"""Tes logika bot Telegram dan pembaruan MT5 inkremental (tanpa jaringan/MT5)."""
import csv
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from xau import telebot as tb  # noqa: E402
from xau.mt5_feed import _tail, closed_new_bars  # noqa: E402


def _setup(status, direction="LONG", t="2026-12-22 13:00:00+00:00", checks=None):
    return {"signal_candle_utc": t, "direction": direction, "status": status,
            "zone": {"kind": "SUPPORT", "low": 3580.0, "high": 3582.0, "pivots": 3, "timeframes": 2},
            "order": {"type": "BUY STOP", "trigger_price": 3585.2, "entry_est": 3585.3, "stop_loss": 3578.0,
                      "take_profit": 3596.25, "risk_usd_per_oz": 7.3, "cancel_if_price_crosses": 3580.0,
                      "valid_for_m5_candles": 5, "max_hold_m5_candles": 48, "force_close_utc": None},
            "checks": checks or {"session_ok": True}}


def _result(setups=(), trades=()):
    return {"frozen_id": "x", "last_closed_m5_open_utc": "2026-12-22 13:05:00+00:00",
            "bias": {"h4": {"ema50_vs_ema200": "BULL", "close_vs_ema50": "BULL"},
                     "h1": {"ema20_vs_ema50": "BULL", "close_vs_ema20": "BEAR"},
                     "m15": {"ema20_vs_ema50": "BEAR", "close_vs_ema20": "BEAR"}, "close": 3584.0},
            "nearby_zones": [{"kind": "SUPPORT", "low": 3580.0, "high": 3582.0}],
            "upcoming_news_48h_utc": [], "next_fomc_utc": "2027-01-27 19:00:00+00:00", "warnings": [],
            "strategies": {"primary": {"mode": "v3_reference", "role_label": "strategi utama",
                                       "today": {"trades": 0, "realized_R_closed": 0.0, "max_trades_day": None,
                                                 "daily_loss_r": None},
                                       "trades_today": list(trades), "setups": list(setups)}}}


def test_new_setup_notifies_once_then_on_status_change():
    state = {}
    ev = tb.diff_events(_result([_setup("PENDING")]), state)
    assert [(e["kind"], e["notify"]) for e in ev] == [("PENDING", True)]
    assert tb.diff_events(_result([_setup("PENDING")]), state) == []
    ev = tb.diff_events(_result([_setup("TRIGGERED pada candle 2026-12-22 13:10")]), state)
    assert [(e["kind"], e["notify"]) for e in ev] == [("TRIGGERED", True)]
    assert "Stop loss: <b>3578.0</b>" in tb.format_event(_result(), ev[0])


def test_filtered_logged_but_not_notified():
    state = {}
    ev = tb.diff_events(_result([_setup("FILTERED: long_only_ok", "SHORT", checks={"long_only_ok": False})]), state)
    assert len(ev) == 1 and ev[0]["notify"] is False
    # setup yang langsung kedaluwarsa (belum pernah terlihat) tidak perlu dikirim
    ev = tb.diff_events(_result([_setup("EXPIRED", t="2026-12-22 12:00:00+00:00")]), state)
    assert ev[0]["notify"] is False


def test_closed_trade_event_and_log(tmp_path):
    trade = {"entry_time_utc": "2026-12-22 13:10:00+00:00", "direction": "LONG", "entry": 3585.3,
             "stop_loss": 3578.0, "take_profit": 3596.25, "open": False, "exit_time_utc": "2026-12-22 14:00:00+00:00",
             "exit": 3596.15, "exit_reason": "TP", "R": 1.49, "unrealized_R": None}
    state = {}
    res = _result([_setup("FILTERED: x", checks={"x": False})], [dict(trade, open=True, R=None)])
    assert [e["type"] for e in tb.diff_events(res, state)] == ["setup"]  # posisi terbuka belum jadi event
    res = _result([], [trade])
    ev = tb.diff_events(res, state)
    assert [e["kind"] for e in ev] == ["CLOSED"]
    assert "+1.49R" in tb.format_event(res, ev[0])
    assert tb.diff_events(res, state) == []
    log = tmp_path / "log.csv"
    tb.log_events(log, res, ev, "2026-12-22 14:00:20+00:00")
    tb.log_events(log, res, ev, "2026-12-22 14:00:20+00:00")
    rows = list(csv.DictReader(open(log, encoding="utf-8")))
    assert len(rows) == 2 and rows[0]["exit_reason"] == "TP" and rows[0]["R"] == "1.49"


def test_formatters_escape_and_warn_bias():
    res = _result([_setup("PENDING")])
    res["warnings"] = ["a < b & c"]
    st = tb.fmt_status(res, {"last_scan_utc": "now", "last_update": "OK"})
    assert "a &lt; b &amp; c" in st and "Menunggu: BUY STOP di 3585.2" in st
    assert "mungkin muncul" in tb.fmt_bias(res)
    res["bias"]["h1"]["ema20_vs_ema50"] = "BEAR"
    assert "tidak ada entry" in tb.fmt_bias(res)
    assert "FOMC (The Fed) berikutnya: Kam 28 Jan 02:00 WIB" in tb.fmt_news(res)


def test_setup_message_is_plain_and_local_time():
    res = _result([_setup("PENDING")])
    m = tb.fmt_setup(res, "primary", _setup("PENDING"))
    assert "SINYAL BELI" in m and "Pasang <b>BUY STOP</b> di <b>3585.2</b>" in m
    assert "turun di bawah 3580.0" in m and "25 menit" in m and "4 jam" in m
    assert "Sel 22 Des 20:00 WIB" in m
    gone = tb.fmt_setup(res, "primary", _setup("EXPIRED"))
    assert "KEDALUWARSA" in gone and "Hapus order" in gone
    assert tb.local("2026-12-28 13:30+00:00") == "Sen 28 Des 20:30 WIB"


def test_prune_keeps_newest():
    state = {"seen": {f"k{i}": "PENDING" for i in range(10)}}
    tb.prune_seen(state, keep=3)
    assert list(state["seen"]) == ["k7", "k8", "k9"]


def test_closed_new_bars_drops_forming_and_old():
    t0 = pd.Timestamp("2026-12-22 12:00", tz="UTC")
    rates = pd.DataFrame({"time": [int((t0 + pd.Timedelta(minutes=5 * k)).timestamp()) for k in range(4)],
                          "open": 1.0})
    now = t0 + pd.Timedelta(minutes=17)  # bar 12:15 masih berjalan
    got = closed_new_bars(rates, t0 + pd.Timedelta(minutes=5), 5, now)
    assert list(got["time"].dt.strftime("%H:%M")) == ["12:05", "12:10"]


def test_final_bar_kept_when_market_closed():
    t0 = pd.Timestamp("2026-12-24 18:30", tz="UTC")
    rates = pd.DataFrame({"time": [int((t0 + pd.Timedelta(minutes=5 * k)).timestamp()) for k in range(3)],
                          "open": 1.0})
    tick = pd.Timestamp("2026-12-24 18:44:59", tz="UTC")  # tick terakhir sebelum libur
    got = closed_new_bars(rates, t0, 5, tick)
    assert list(got["time"].dt.strftime("%H:%M")) == ["18:30", "18:35"]  # tanpa jam dunia: 18:40 hilang
    got = closed_new_bars(rates, t0, 5, tick, wall_now=pd.Timestamp("2026-12-26 12:00", tz="UTC"))
    assert list(got["time"].dt.strftime("%H:%M")) == ["18:30", "18:35", "18:40"]
    # pasar buka: jam dunia baru 1 menit lewat akhir bar -> bar 18:40 belum dianggap tutup
    got = closed_new_bars(rates, t0, 5, tick, wall_now=pd.Timestamp("2026-12-24 18:46", tz="UTC"))
    assert list(got["time"].dt.strftime("%H:%M")) == ["18:30", "18:35"]


def test_tail_reads_last_line_and_offset(tmp_path):
    p = tmp_path / "x.csv"
    p.write_bytes(b"time,open\r\n2026-12-22 12:00:00+00:00,1\r\n2026-12-22 12:05:00+00:00,2\r\n")
    t, off = _tail(p)
    assert t == pd.Timestamp("2026-12-22 12:05", tz="UTC")
    assert p.read_bytes()[off:].startswith(b"2026-12-22 12:05")
