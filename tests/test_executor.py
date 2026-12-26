import pandas as pd

from xau import executor as ex
from xau.journal import Journal


def test_size_lot_compounds_with_balance():
    a = ex.size_lot(1000, 1.0, 3.7, 100, 0.01, 0.01, 200, 2.0)
    b = ex.size_lot(2000, 1.0, 3.7, 100, 0.01, 0.01, 200, 2.0)
    assert a["lot"] == 0.03 and b["lot"] == 0.05      # lot ikut saldo, dibulatkan ke step terdekat
    assert a["risk_pct"] <= 2.0 and b["risk_pct"] <= 2.0
    assert ex.size_lot(1000, 1.0, 3.0, 100, 0.01, 0.01, 200, 1.0)["lot"] == 0.03  # 0.033 -> 0.03 (1% batas)


def test_size_lot_min_lot_and_skip():
    z = ex.size_lot(1000, 1.0, 15.0, 100, 0.01, 0.01, 200, 2.0)   # 0.0067 -> lot minimum, risiko 1.5%
    assert z["lot"] == 0.01 and z["risk_pct"] == 1.5 and not z["skip"]
    z = ex.size_lot(500, 1.0, 15.0, 100, 0.01, 0.01, 200, 2.0)    # lot minimum = 3% > 2% -> lewati
    assert z["lot"] == 0 and z["skip"]


class FakeBroker:
    def __init__(self, demo=True, allowed=True, balance=1000.0):
        self.demo, self.allowed, self.balance = demo, allowed, balance
        self.orders, self.positions, self.deals, self.sent = {}, {}, {}, []
        self.t = pd.Timestamp("2026-12-28 03:00:30", tz="UTC")
        self.n = 100

    def account(self):
        return {"demo": self.demo, "balance": self.balance, "equity": self.balance, "currency": "USD", "login": 1,
                "trade_allowed": self.allowed}

    def symbol(self):
        return {"contract": 100.0, "vol_min": 0.01, "vol_step": 0.01, "vol_max": 200.0, "bid": 2600.0, "ask": 2600.2,
                "tick_time": self.t, "digits": 3}

    def place_stop(self, **kw):
        self.n += 1
        self.orders[self.n] = kw
        self.sent.append(("place", kw))
        return {"ok": True, "ticket": self.n, "msg": ""}

    def order_exists(self, t):
        return t in self.orders

    def cancel(self, t):
        self.orders.pop(t, None)
        self.sent.append(("cancel", t))
        return True

    def position(self, t):
        return self.positions.get(t)

    def close_position(self, t, vol, d, dev):
        self.sent.append(("close", t))
        self.positions.pop(t)
        self.deals[t].append({"entry": "out", "price": 2604.0, "time": self.t, "reason": "expert", "profit": 8.0})
        return True

    def deals_for_position(self, t):
        return self.deals.get(t, [])

    # simulasi kejadian di broker
    def fill(self, t, price):
        self.orders.pop(t)
        self.positions[t] = {"ticket": t}
        self.deals[t] = [{"entry": "in", "price": price, "time": self.t, "reason": "expert", "profit": 0.0}]

    def hit(self, t, price, reason, profit):
        self.positions.pop(t)
        self.deals[t].append({"entry": "out", "price": price, "time": self.t, "reason": reason, "profit": profit})


def setup(kind="PENDING", key="primary|2026-12-28 03:00:00|LONG"):
    item = {"signal_candle_utc": "2026-12-28 03:00:00", "direction": "LONG", "status": kind,
            "order": {"type": "BUY STOP", "trigger_price": 2601.0, "stop_loss": 2597.3, "take_profit": 2606.55,
                      "risk_usd_per_oz": 3.7, "valid_for_m5_candles": 5, "max_hold_m5_candles": 48,
                      "force_close_utc": None}}
    return {"type": "setup", "role": "primary", "key": key, "kind": kind, "item": item, "notify": True}


def run(tmp_path, broker, state, events, journal=None):
    j = journal or Journal(tmp_path / "j.csv")
    for ev in events:
        if ev["kind"] == "PENDING":
            j.register_signal(ev["key"], ev["role"], "v3_reference", ev["item"], "2026-12-28 03:05:20")
    out = ex.Executor(broker, state, ex.AutoConfig()).sync(journal=j, result={}, events=events, now=broker.t)
    return j, out


def test_refuses_real_account(tmp_path):
    b = FakeBroker(demo=False)
    _, out = run(tmp_path, b, {}, [setup()])
    assert not b.sent and "bukan akun demo" in out[0]


def test_algo_trading_off_sends_nothing(tmp_path):
    b = FakeBroker(allowed=False)
    _, out = run(tmp_path, b, {}, [setup()])
    assert not b.sent and "Algo Trading" in out[0]


def test_full_lifecycle_place_fill_tp_journal(tmp_path):
    b, st = FakeBroker(), {}
    j, out = run(tmp_path, b, st, [setup()])
    kind, kw = b.sent[0]
    assert kind == "place" and kw["volume"] == 0.03 and kw["sl"] == 2597.3 and kw["tp"] == 2606.55
    assert kw["magic"] == ex.MAGIC["primary"]
    tk = next(iter(b.orders))
    b.fill(tk, 2601.1)
    out = ex.Executor(b, st, ex.AutoConfig()).sync(journal=j, result={}, events=[], now=b.t)
    r = j.get("1")
    assert r["status"] == "FILLED" and abs(float(r["entry_slippage"]) - 0.1) < 1e-9
    b.hit(tk, 2606.55, "tp", 11.1)
    out = ex.Executor(b, st, ex.AutoConfig()).sync(journal=j, result={}, events=[], now=b.t)
    r = j.get("1")
    assert r["status"] == "CLOSED" and r["exit_reason"] == "TP" and float(r["R"]) > 1.4
    assert "Posisi ditutup" in out[-1]


def test_cancel_on_invalidated_and_one_position_per_role(tmp_path):
    b, st = FakeBroker(), {}
    j, _ = run(tmp_path, b, st, [setup()])
    ev2 = setup(key="primary|2026-12-28 03:10:00|LONG")
    j.register_signal(ev2["key"], "primary", "v3_reference", ev2["item"], "x")
    out = ex.Executor(b, st, ex.AutoConfig()).sync(journal=j, result={}, events=[ev2], now=b.t)
    assert sum(1 for k, _ in b.sent if k == "place") == 1 and "satu posisi" in out[0]
    assert j.get("2")["status"] == "SKIPPED"
    inv = setup(kind="INVALIDATED")
    ex.Executor(b, st, ex.AutoConfig()).sync(journal=j, result={}, events=[inv], now=b.t)
    assert b.sent[-1][0] == "cancel" and not b.orders


def test_time_exit_after_max_hold(tmp_path):
    b, st = FakeBroker(), {}
    j, _ = run(tmp_path, b, st, [setup()])
    tk = next(iter(b.orders))
    b.fill(tk, 2601.0)
    ex.Executor(b, st, ex.AutoConfig()).sync(journal=j, result={}, events=[], now=b.t)
    b.t = b.t + pd.Timedelta(hours=4, minutes=1)
    ex.Executor(b, st, ex.AutoConfig()).sync(journal=j, result={}, events=[], now=b.t)   # tutup karena waktu
    ex.Executor(b, st, ex.AutoConfig()).sync(journal=j, result={}, events=[], now=b.t)   # catat dari deal
    assert ("close", tk) in b.sent
    assert j.get("1")["exit_reason"] == "TIME"


def test_paused_places_nothing(tmp_path):
    b, st = FakeBroker(), {"auto": {"orders": {}, "paused": True, "warned": []}}
    _, out = run(tmp_path, b, st, [setup()])
    assert not b.sent and "dijeda" in out[0]
