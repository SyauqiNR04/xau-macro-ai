import pandas as pd

from xau import health

MON = pd.Timestamp("2026-12-28 03:00", tz="UTC")
SAT = pd.Timestamp("2026-12-26 15:00", tz="UTC")
OK_MT5 = {"open": True, "login": True, "demo": True, "connected": True, "algo": True, "tick_time": MON}


def test_all_ready():
    res = health.evaluate(power=True, mt5=OK_MT5, router=True, now=MON, auto_on=True, team_on=True)
    assert not health.problems(res)
    assert "Semua siap" in health.format_check(res)


def test_after_reboot_steps_are_ordered():
    mt5 = {"open": False, "login": None, "demo": None, "connected": None, "algo": None, "tick_time": None}
    res = health.evaluate(power=False, mt5=mt5, router=False, now=MON, auto_on=True, team_on=True)
    assert health.problems(res) == ["power", "mt5_open", "router"]
    text = health.format_check(res).split("berurutan")[1]
    assert text.startswith(":</b>\n1. Colokkan charger") and text.index("charger") < text.index("MetaTrader 5") < text.index("9router")


def test_algo_off_and_stale_data_only_when_relevant():
    mt5 = dict(OK_MT5, algo=False, tick_time=MON - pd.Timedelta(hours=1))
    res = health.evaluate(power=True, mt5=mt5, router=True, now=MON, auto_on=True, team_on=True)
    assert health.problems(res) == ["algo", "data"]
    res = health.evaluate(power=True, mt5=mt5, router=True, now=SAT, auto_on=False, team_on=True)
    assert health.problems(res) == []          # pasar tutup & auto mati: tidak dicek


def test_market_hours():
    assert not health.market_open(SAT)
    assert not health.market_open(pd.Timestamp("2026-12-27 22:30", tz="UTC"))
    assert health.market_open(pd.Timestamp("2026-12-27 23:30", tz="UTC"))
    assert health.market_open(MON)
