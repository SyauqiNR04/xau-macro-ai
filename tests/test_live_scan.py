"""Pemindai live harus tetap jalan saat hari ini sudah ada trade (posisi terbuka maupun tertutup)."""
import sys
import types
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
import frozen_live_signal as fls  # noqa: E402
import xau.telebot as tb  # noqa: E402
from xau.modes import MODES  # noqa: E402

DAY = pd.Timestamp("2024-07-09", tz="UTC")               # Selasa, bukan hari CPI/NFP/FOMC


def frame(direction=1, bars_after=3, last=None):
    """Candle datar dengan satu sinyal pukul 13:00 UTC yang terpicu di candle berikutnya."""
    n = 6 + bars_after
    t = pd.date_range(DAY + pd.Timedelta(hours=12, minutes=35), periods=n, freq="5min")
    df = pd.DataFrame({"time": t, "signal_time": t + pd.Timedelta(minutes=5), "open": 2000.0, "high": 2000.5, "low": 1999.5,
                       "close": 2000.0, "spread_price": 0.1, "m5_atr14": 2.0, "m15_atr14": 3.0, "signal": 0,
                       "zone_low": 1998.0, "zone_high": 2002.0, "zone_score": 4, "zone_kind": "SUPPORT" if direction == 1 else "RESISTANCE",
                       "zone_pivots": 3, "zone_timeframes": 1})
    df.loc[4, "signal"] = direction
    df.loc[5:, ["open", "close"]] = 2000.0 + direction
    df.loc[5:, "high"], df.loc[5:, "low"] = (2001.5, 1999.8) if direction == 1 else (2000.2, 1998.5)
    if last:
        for k, v in last.items():
            df.loc[n - 1, k] = v
    return df


def scan(df, mode=MODES["v3_reference"]):
    return fls.scan_mode(df, mode, pd.DatetimeIndex([DAY - pd.Timedelta(days=30)]), 0.10, DAY)


def test_scan_with_open_trade_today():
    out = scan(frame())
    assert len(out["trades_today"]) == 1
    t = out["trades_today"][0]
    assert t["direction"] == "LONG" and t["open"] is True and t["R"] is None


def test_scan_with_closed_trade_today():
    t = scan(frame(last={"low": 1990.0}))["trades_today"][0]
    assert t["direction"] == "LONG" and t["open"] is False and t["exit_reason"] == "SL" and t["R"] < -1.0


def test_buy_only_strategies_never_trade_sell():
    out = scan(frame(direction=-1))
    assert out["trades_today"] == [] and all(s["status"].startswith("FILTERED") for s in out["setups"])


def test_sell_watch_finds_sell_and_ignores_buy():
    ev = pd.DatetimeIndex([DAY - pd.Timedelta(days=30)])
    sell = fls.scan_sell_watch(frame(direction=-1), ev, 0.10, DAY)
    assert [t["direction"] for t in sell["trades_today"]] == ["SHORT"]
    buy = fls.scan_sell_watch(frame(direction=1), ev, 0.10, DAY)
    assert buy["trades_today"] == [] and buy["setups"] == []


def _bot(monkeypatch, tmp_path):
    for k, v in {"TELEGRAM_CHAT_ID": "42", "TELEGRAM_BOT_TOKEN": "x", "AUTO_TRADE": "0"}.items():
        monkeypatch.setenv(k, v)
    import telegram_bot as tbm
    for name in ("STATE", "JOURNAL", "SELL_LOG", "LOG"):
        monkeypatch.setattr(tbm, name, tmp_path / name.lower())
    bot = tbm.Bot(types.SimpleNamespace(dry_run=True, no_mt5=True, no_team=True, slippage=0.1, lookback_hours=24.0,
                                        daily_hour_utc=99))
    sent = []
    bot.tg.send = lambda chat, text, reply_to=None: sent.append((chat, text)) or 1
    return bot, sent, tbm


def test_sell_watch_reaches_viewers_but_never_orders_or_journal(monkeypatch, tmp_path):
    bot, sent, tbm = _bot(monkeypatch, tmp_path)
    bot.state["viewers"] = {"77": "t"}
    bot.auto_on, synced = True, []
    bot.auto_sync = lambda events: synced.extend(events)
    ev = pd.DatetimeIndex([DAY - pd.Timedelta(days=30)])
    empty = {"mode": "v3_reference", "trades_today": [], "setups": [], "today": {"trades": 0, "realized_R_closed": 0.0, "max_trades_day": None}}

    def scan_with(df):
        monkeypatch.setattr(tbm, "run_scan", lambda *a: {
            "frozen_id": "f", "last_closed_m5_open_utc": "x", "warnings": [], "strategies": {"primary": dict(empty)},
            "sell_watch": fls.scan_sell_watch(df, ev, 0.10, DAY)})
        bot.scan()
        bot.viewer_worker.submit(lambda: None).result()

    scan_with(frame(direction=-1, bars_after=-1))          # sinyal baru, belum terpicu
    scan_with(frame(direction=-1))                         # terpicu
    scan_with(frame(direction=-1, last={"high": 2010.0}))  # kena SL
    scan_with(frame(direction=-1, last={"high": 2010.0}))  # tidak dikirim dua kali
    admin, viewer = ([t for c, t in sent if c == who] for who in ("42", "77"))
    heads = [t.split("\n")[0] for t in admin]
    assert len(heads) == 3 and "PANTAUAN SELL XAUUSD" in heads[0] and "terpicu" in heads[1] and "selesai: -" in heads[2]
    assert [t.split("\n")[0] for t in viewer] == heads     # akun lain: sinyal, terpicu, hasil
    assert all("SIMULASI" in t and "bukan ajakan entry" in t and "/sell" not in t for t in viewer)
    assert {c for c, _ in sent} == {"42", "77"} and not bot.state["sell_watch"]["viewers"]
    assert synced == [] and bot.journal.rows == []         # tidak ada order dan jurnal
    recap = tbm.tb.fmt_sell_recap(tbm.coach.read_csv_rows(tbm.SELL_LOG))
    assert "Trade selesai: 1" in recap and "belum bisa disimpulkan" in recap


def test_viewers_get_full_buy_sequence(monkeypatch, tmp_path):
    bot, sent, tbm = _bot(monkeypatch, tmp_path)
    monkeypatch.setenv("BOT_DEMO_BALANCE", "1000")
    bot.state["viewers"] = {"77": "t"}

    def scan_with(df):
        out = scan(df)
        monkeypatch.setattr(tbm, "run_scan", lambda *a: {
            "frozen_id": "f", "last_closed_m5_open_utc": "x", "warnings": [], "strategies": {"primary": out}})
        bot.scan()
        bot.viewer_worker.submit(lambda: None).result()

    scan_with(frame(bars_after=-1))
    scan_with(frame())
    bot.state["viewers"]["79"] = "t"                       # baru diizinkan: tidak menerima hasil sinyal lama
    scan_with(frame(last={"low": 1990.0}))
    scan_with(frame(last={"low": 1990.0}))                 # tidak dikirim dua kali
    got = [t for c, t in sent if c == "77"]
    heads = [t.split("\n")[0] for t in got]
    assert len(heads) == 3 and "SINYAL BELI XAUUSD" in heads[0] and "TERPICU" in heads[1] and "HASIL SINYAL BELI: -" in heads[2]
    assert "Hasil akhirnya akan dikabari" in got[1]
    assert not any(x in t.lower() for t in got for x in ("lot", "saldo", "/exit", "/fill", "sinyal #"))
    assert not [t for c, t in sent if c == "79"] and not bot.state["viewer_signals"]


def _sell_events(bot, *evs, trades=()):
    st = bot.state.setdefault("sell_watch", {})
    bot._notify_accounts(list(evs), {"sell_watch": {"trades_today": list(trades)}}, st.setdefault("viewers", {}),
                         lambda ev, counted: tb.fmt_sell_watch(ev, counted, viewer=True))
    bot.viewer_worker.submit(lambda: None).result()


def _setup(kind, status=None, key="k", notify=True):
    order = {"trigger_price": 3590.0, "stop_loss": 3598.0, "take_profit": 3578.0, "cancel_if_price_crosses": 3595.0,
             "valid_for_m5_candles": 5}
    return {"type": "setup", "role": "sell_watch", "key": key, "kind": kind, "notify": notify,
            "item": {"status": status or kind, "direction": "SHORT", "signal_candle_utc": "2026-12-28 13:00:00+00:00",
                     "order": order}}


def test_sell_followups_only_for_accounts_that_got_the_signal(monkeypatch, tmp_path):
    bot, sent, _ = _bot(monkeypatch, tmp_path)
    bot.state["viewers"] = {"77": "t", "78": "t", "42": "t"}   # 42 = admin, tidak dikirimi dua kali
    _sell_events(bot, _setup("INVALIDATED", key="lama"), _setup("FILTERED", key="f", notify=False))
    assert not sent
    _sell_events(bot, _setup("PENDING"))
    assert [c for c, _ in sent] == ["77", "78"]
    del bot.state["viewers"]["78"]                             # izin dicabut
    bot.state["viewers"]["79"] = "t"                           # baru diizinkan
    sent.clear()
    _sell_events(bot, _setup("INVALIDATED"))
    assert [c for c, _ in sent] == ["77"] and "batal" in sent[0][1]


def test_sell_triggered_while_other_simulation_runs_is_marked_uncounted(monkeypatch, tmp_path):
    bot, sent, _ = _bot(monkeypatch, tmp_path)
    bot.state["viewers"] = {"77": "t"}
    _sell_events(bot, _setup("PENDING"))
    _sell_events(bot, _setup("TRIGGERED", "TRIGGERED pada candle 2026-12-28 14:45:00+00:00"),
                 trades=[{"entry_time_utc": "2026-12-28 14:30:00+00:00"}])
    assert "tidak dihitung" in sent[-1][1] and not bot.state["sell_watch"]["viewers"]


def test_sell_watch_error_does_not_break_bot(monkeypatch, tmp_path):
    bot, sent, _ = _bot(monkeypatch, tmp_path)
    bot.result = {"sell_watch": {"error": "ValueError: x"}}
    bot.sell_watch("t")
    assert not sent
