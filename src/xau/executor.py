"""Eksekusi otomatis KHUSUS AKUN DEMO untuk forward test strategi beku.

- Order, SL dan TP diambil persis dari sinyal strategi beku (tidak ada aturan baru).
- Ukuran lot dihitung dari saldo akun saat order dipasang (risiko % tetap), sehingga hasil bergulung
  (compounding): saldo naik -> lot naik, saldo turun -> lot turun.
- Fill, exit, slippage dan R dicatat otomatis ke jurnal dari riwayat transaksi MT5.
- Pengaman: menolak akun selain demo, butuh AUTO_TRADE=1 di .env + tombol Algo Trading di MT5,
  satu posisi per strategi, magic number per strategi (posisi manual tidak disentuh), bisa dijeda /auto off.

Broker dibungkus kelas tipis (Mt5Broker) agar logika Executor bisa dites dengan broker palsu.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import pandas as pd

MAGIC = {"primary": 26122201, "secondary": 26122202}


# --------------------------------------------------------------------------------------- ukuran lot
def size_lot(basis_usd: float, risk_pct: float, risk_per_oz: float, contract_oz: float,
             vol_min: float, vol_step: float, vol_max: float, max_risk_pct: float) -> dict:
    """Lot = (risk_pct% x saldo) / (jarak SL per oz x ukuran kontrak), dibulatkan ke kelipatan step TERDEKAT
    (rata-rata risiko tetap ~risk_pct); bila pembulatan ke atas melewati max_risk_pct, turun satu step.

    Bila hasilnya di bawah lot minimum, dipakai lot minimum SELAMA risikonya <= max_risk_pct; kalau lebih,
    order dilewati (lebih aman daripada memaksa risiko besar)."""
    if basis_usd <= 0 or risk_per_oz <= 0 or contract_oz <= 0:
        return {"lot": 0.0, "risk_usd": 0.0, "risk_pct": 0.0, "skip": "data saldo/SL tidak valid"}
    per_lot = risk_per_oz * contract_oz                      # rugi USD per 1 lot bila kena SL
    raw = basis_usd * risk_pct / 100 / per_lot
    steps = math.floor(raw / vol_step + 0.5)
    if steps * vol_step * per_lot > basis_usd * max_risk_pct / 100:
        steps = math.floor(raw / vol_step + 1e-9)
    lot = min(steps * vol_step, vol_max)
    digits = max(0, -int(math.floor(math.log10(vol_step)))) if vol_step < 1 else 0
    lot = round(lot, digits)
    note = ""
    if lot < vol_min:
        if vol_min * per_lot <= basis_usd * max_risk_pct / 100:
            lot, note = vol_min, "dinaikkan ke lot minimum"
        else:
            r = vol_min * per_lot / basis_usd * 100
            return {"lot": 0.0, "risk_usd": 0.0, "risk_pct": 0.0,
                    "skip": f"lot minimum {vol_min} berisiko {r:.1f}% (> batas {max_risk_pct:g}%)"}
    risk_usd = lot * per_lot
    return {"lot": lot, "risk_usd": round(risk_usd, 2), "risk_pct": round(risk_usd / basis_usd * 100, 2),
            "skip": None, "note": note}


@dataclass
class AutoConfig:
    risk_pct: float = 1.0
    max_risk_pct: float = 2.0
    basis: str = "balance"           # balance | equity
    dry_run: bool = False            # True: tidak mengirim order, hanya mensimulasikan
    deviation_points: int = 50
    roles: tuple = ("primary", "secondary")


def floor5(t: pd.Timestamp) -> pd.Timestamp:
    return t.floor("5min")


def utc(x) -> pd.Timestamp:
    """Timestamp UTC sadar-zona (string dari scan bisa tanpa zona: dianggap UTC)."""
    t = pd.Timestamp(x)
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")


# --------------------------------------------------------------------------------------- eksekutor
class Executor:
    """Satu panggilan sync() per scan. State disimpan di dict (bagian dari state bot)."""

    def __init__(self, broker, state: dict, cfg: AutoConfig):
        self.b, self.cfg = broker, cfg
        self.st = state.setdefault("auto", {"orders": {}, "paused": False, "warned": []})
        self.st.setdefault("orders", {})
        self.st.setdefault("warned", [])

    # -- util
    def active_for_role(self, role: str) -> dict | None:
        return next((o for o in self.st["orders"].values() if o["role"] == role and o["status"] in ("pending", "open")),
                    None)

    def _warn_once(self, key: str, text: str, out: list) -> None:
        if key not in self.st["warned"]:
            self.st["warned"].append(key)
            del self.st["warned"][:-30]
            out.append(text)

    # -- utama
    def sync(self, *, journal, result: dict, events: list[dict], now: pd.Timestamp) -> list[str]:
        out: list[str] = []
        acc = self.b.account()
        if not acc["demo"]:
            self._warn_once("not_demo", "⛔ <b>Eksekusi otomatis DITOLAK</b>: akun MT5 yang login bukan akun demo. "
                            "Tidak ada order yang dikirim.", out)
            return out
        if not self.cfg.dry_run and not acc["trade_allowed"]:
            self._warn_once("algo_off", "⚠️ Eksekusi otomatis aktif, tetapi tombol <b>Algo Trading</b> di MT5 masih mati. "
                            "Nyalakan tombol itu di MT5 agar order bisa dipasang.", out)
            return out
        sym = self.b.symbol()
        tick_time = sym["tick_time"]
        self._reconcile(journal, result, tick_time, out)
        for ev in events:
            if ev["type"] != "setup" or ev["role"] not in self.cfg.roles:
                continue
            jr = journal.by_key(ev["key"])
            if jr is None:
                continue
            if ev["kind"] == "PENDING":
                if self.st["paused"]:
                    out.append(f"⏸ Sinyal #{jr['id']} tidak dipasang otomatis (eksekusi otomatis sedang dijeda, "
                               f"kirim <code>/auto on</code> untuk lanjut).")
                    continue
                self._place(ev, jr, journal, acc, sym, out)
            elif ev["kind"] in ("INVALIDATED", "EXPIRED", "BLOCKED"):
                self._cancel_for(jr["id"], ev["kind"], out)
            elif ev["kind"] == "TRIGGERED" and jr["id"] not in self.st["orders"]:
                out.append(f"ℹ️ Sinyal #{jr['id']} sudah terpicu sebelum order otomatis sempat dipasang — dilewati "
                           f"(tidak mengejar harga).")
        self._timeouts(tick_time, out)
        return out

    def _skip(self, journal, jid: str, role: str, status: str, reason: str) -> None:
        self.st["orders"][jid] = {"role": role, "status": status, "reason": reason}
        try:
            journal.skip(str(pd.Timestamp.now(tz="UTC").floor("s")), jid, f"auto: {reason}")
        except ValueError:
            pass

    def _place(self, ev, jr, journal, acc, sym, out) -> None:
        role, item = ev["role"], ev["item"]
        o = item["order"]
        if jr["id"] in self.st["orders"]:
            return
        if self.active_for_role(role):
            out.append(f"⏭ Sinyal #{jr['id']}: tidak dipasang karena strategi ini masih punya order/posisi aktif "
                       f"(aturan: satu posisi sekaligus).")
            self._skip(journal, jr["id"], role, "skipped", "masih ada order/posisi aktif")
            return
        basis = acc["equity"] if self.cfg.basis == "equity" else acc["balance"]
        sz = size_lot(basis, self.cfg.risk_pct, float(o["risk_usd_per_oz"]), sym["contract"], sym["vol_min"],
                      sym["vol_step"], sym["vol_max"], self.cfg.max_risk_pct)
        if sz["skip"]:
            out.append(f"⏭ Sinyal #{jr['id']} tidak dipasang: {sz['skip']}.")
            self._skip(journal, jr["id"], role, "skipped", sz["skip"])
            return
        d = 1 if item["direction"] == "LONG" else -1
        trig = float(o["trigger_price"])
        if (d == 1 and sym["ask"] >= trig) or (d == -1 and sym["bid"] <= trig):
            out.append(f"⏭ Sinyal #{jr['id']} tidak dipasang: harga sudah melewati level order {trig}.")
            self._skip(journal, jr["id"], role, "skipped", "harga sudah lewat level order")
            return
        valid_until = utc(item["signal_candle_utc"]) + pd.Timedelta(minutes=5 * (int(o["valid_for_m5_candles"]) + 1))
        res = self.b.place_stop(direction=item["direction"], volume=sz["lot"], price=trig,
                                sl=float(o["stop_loss"]), tp=float(o["take_profit"]), magic=MAGIC.get(role, 26122299),
                                comment=f"xau#{jr['id']}", deviation=self.cfg.deviation_points,
                                expire_utc=valid_until + pd.Timedelta(minutes=2))
        if not res["ok"]:
            out.append(f"❌ Order sinyal #{jr['id']} gagal dipasang: {res['msg']}")
            self._skip(journal, jr["id"], role, "failed", f"order gagal ({res['msg']})")
            return
        self.st["orders"][jr["id"]] = {
            "role": role, "status": "pending", "order": res["ticket"], "position": None, "volume": sz["lot"],
            "risk_usd": sz["risk_usd"], "risk_pct": sz["risk_pct"], "direction": item["direction"],
            "valid_until_utc": str(valid_until), "max_hold_min": 5 * int(o["max_hold_m5_candles"]),
            "force_close_utc": o.get("force_close_utc"), "basis_usd": round(basis, 2)}
        dry = " <i>(simulasi, tidak dikirim ke MT5)</i>" if self.cfg.dry_run else ""
        out.append(f"🤖 <b>Order otomatis dipasang</b> — sinyal #{jr['id']}{dry}\n"
                   f"{o['type']} {sz['lot']} lot di {trig} · 🛑 SL {o['stop_loss']} · 🎯 TP {o['take_profit']}\n"
                   f"Risiko: {sz['risk_usd']} USD ({sz['risk_pct']}% dari saldo {basis:,.2f})"
                   + (f" — {sz['note']}" if sz.get("note") else ""))

    def _cancel_for(self, jid: str, why: str, out) -> None:
        o = self.st["orders"].get(jid)
        if not o or o["status"] != "pending":
            return
        if self.b.order_exists(o["order"]):
            ok = self.b.cancel(o["order"])
            o["status"] = "cancelled" if ok else o["status"]
            reason = {"INVALIDATED": "sinyal batal", "EXPIRED": "tidak terpicu dalam batas waktu",
                      "BLOCKED": "diblokir aturan harian", "TIMEOUT": "melewati batas waktu"}.get(why, why)
            out.append(f"🗑 Order sinyal #{jid} dihapus ({reason})." if ok else f"⚠️ Gagal menghapus order sinyal #{jid}.")

    def _timeouts(self, tick_time, out) -> None:
        for jid, o in self.st["orders"].items():
            if o["status"] == "pending" and tick_time > utc(o["valid_until_utc"]) + pd.Timedelta(minutes=5):
                self._cancel_for(jid, "TIMEOUT", out)

    def _reconcile(self, journal, result, tick_time, out) -> None:
        for jid, o in self.st["orders"].items():
            if o["status"] == "pending" and not self.b.order_exists(o["order"]):
                deals = self.b.deals_for_position(o["order"])
                ins = [x for x in deals if x["entry"] == "in"]
                if not ins:
                    o["status"] = "cancelled"
                    out.append(f"ℹ️ Order sinyal #{jid} sudah tidak ada di MT5 (dibatalkan/kedaluwarsa di broker).")
                    continue
                dl = ins[0]
                o.update(status="open", position=o["order"], fill_price=dl["price"], fill_time_utc=str(dl["time"]))
                try:
                    r = journal.fill(dl["price"], str(dl["time"]), jid)
                    slip = float(r["entry_slippage"])
                except ValueError:
                    slip = None
                out.append(f"🟢 <b>Order terisi</b> — sinyal #{jid}: {o['volume']} lot di {dl['price']}"
                           + (f" (slippage {slip:+.3f} USD)" if slip is not None else ""))
            if o["status"] == "open":
                pos = self.b.position(o["position"])
                if pos is not None:
                    self._maybe_time_close(jid, o, tick_time, out)
                    continue
                deals = self.b.deals_for_position(o["position"])
                outs = [x for x in deals if x["entry"] == "out"]
                if not outs:
                    continue
                last = outs[-1]
                reason = last["reason"] if last["reason"] in ("sl", "tp") else ("time" if o.get("time_closed") else "manual")
                profit = sum(x.get("profit", 0.0) for x in deals)
                o.update(status="closed", exit_price=last["price"], exit_time_utc=str(last["time"]), profit_usd=round(profit, 2))
                try:
                    r = journal.exit(last["price"], str(last["time"]), reason, jid)
                    R = float(r["R"])
                except ValueError:
                    R = None
                why = {"sl": "kena stop loss", "tp": "kena take profit", "time": "batas waktu tahan",
                       "manual": "ditutup manual"}[reason]
                out.append(f"{'✅' if profit > 0 else '❌'} <b>Posisi ditutup</b> — sinyal #{jid} di {last['price']} ({why})\n"
                           f"Hasil: <b>{profit:+.2f} USD</b>" + (f" · {R:+.2f}R" if R is not None else ""))

    def _maybe_time_close(self, jid, o, tick_time, out) -> None:
        fill = utc(o["fill_time_utc"])
        deadline = floor5(fill) + pd.Timedelta(minutes=o["max_hold_min"])
        fc = o.get("force_close_utc")
        if fc:
            day_fc = fill.normalize() + pd.Timedelta(hours=fc[0], minutes=fc[1])
            deadline = min(deadline, day_fc)
        if tick_time >= deadline:
            ok = self.b.close_position(o["position"], o["volume"], o["direction"], self.cfg.deviation_points)
            if ok:
                o["time_closed"] = True
                out.append(f"⌛ Posisi sinyal #{jid} ditutup karena batas waktu tahan habis.")
            else:
                self._warn_once(f"close_fail_{jid}", f"⚠️ Gagal menutup posisi sinyal #{jid} saat batas waktu. "
                                "Tutup manual di MT5.", out)


# --------------------------------------------------------------------------------------- broker MT5
class Mt5Broker:
    """Pembungkus MetaTrader5. Pakai sebagai context manager: initialize ... shutdown."""

    def __init__(self, terminal: str, symbol: str = "XAUUSDm", dry_run: bool = False):
        self.terminal, self.symbol_name, self.dry_run = terminal, symbol, dry_run
        self._fake = 900000000

    def __enter__(self):
        import MetaTrader5 as mt5
        self.mt5 = mt5
        if not mt5.initialize(self.terminal, timeout=60000):
            raise RuntimeError(f"MT5 initialize gagal: {mt5.last_error()}")
        mt5.symbol_select(self.symbol_name, True)
        return self

    def __exit__(self, *exc):
        self.mt5.shutdown()

    def account(self) -> dict:
        a, t = self.mt5.account_info(), self.mt5.terminal_info()
        return {"demo": a.trade_mode == self.mt5.ACCOUNT_TRADE_MODE_DEMO, "balance": float(a.balance),
                "equity": float(a.equity), "currency": a.currency, "login": a.login,
                "trade_allowed": bool(t.trade_allowed and a.trade_allowed and a.trade_expert)}

    def symbol(self) -> dict:
        s, tk = self.mt5.symbol_info(self.symbol_name), self.mt5.symbol_info_tick(self.symbol_name)
        return {"contract": float(s.trade_contract_size), "vol_min": float(s.volume_min), "vol_step": float(s.volume_step),
                "vol_max": float(s.volume_max), "bid": float(tk.bid), "ask": float(tk.ask),
                "tick_time": pd.Timestamp(tk.time, unit="s", tz="UTC"), "filling_mode": int(s.filling_mode),
                "digits": int(s.digits)}

    def _filling(self) -> int:
        fm = self.mt5.symbol_info(self.symbol_name).filling_mode
        if fm & 2:
            return self.mt5.ORDER_FILLING_IOC
        if fm & 1:
            return self.mt5.ORDER_FILLING_FOK
        return self.mt5.ORDER_FILLING_RETURN

    def _send(self, req: dict) -> dict:
        if self.dry_run:
            self._fake += 1
            return {"ok": True, "ticket": self._fake, "msg": "dry-run"}
        r = self.mt5.order_send(req)
        if r is None:
            return {"ok": False, "ticket": None, "msg": str(self.mt5.last_error())}
        ok = r.retcode in (self.mt5.TRADE_RETCODE_DONE, self.mt5.TRADE_RETCODE_PLACED)
        return {"ok": ok, "ticket": int(r.order) if ok else None, "msg": f"retcode {r.retcode} {r.comment}"}

    def place_stop(self, *, direction, volume, price, sl, tp, magic, comment, deviation, expire_utc=None) -> dict:
        """Pasang buy/sell stop. Bila broker menerima, order diberi waktu kedaluwarsa di sisi broker juga
        (pengaman kalau laptop tidur); bila ditolak, ulang tanpa kedaluwarsa (bot yang membatalkan)."""
        m = self.mt5
        d = self.symbol()["digits"]
        req = {"action": m.TRADE_ACTION_PENDING, "symbol": self.symbol_name, "volume": float(volume),
               "type": m.ORDER_TYPE_BUY_STOP if direction == "LONG" else m.ORDER_TYPE_SELL_STOP,
               "price": round(price, d), "sl": round(sl, d), "tp": round(tp, d), "deviation": deviation,
               "magic": magic, "comment": comment[:31], "type_time": m.ORDER_TIME_GTC,
               "type_filling": m.ORDER_FILLING_RETURN}
        if expire_utc is not None:
            res = self._send({**req, "type_time": m.ORDER_TIME_SPECIFIED, "expiration": int(utc(expire_utc).timestamp())})
            if res["ok"]:
                return res
        return self._send(req)

    def order_exists(self, ticket) -> bool:
        if self.dry_run and ticket and ticket > 900000000:
            return True
        return bool(self.mt5.orders_get(ticket=int(ticket)))

    def cancel(self, ticket) -> bool:
        return self._send({"action": self.mt5.TRADE_ACTION_REMOVE, "order": int(ticket)})["ok"]

    def position(self, ticket) -> dict | None:
        p = self.mt5.positions_get(ticket=int(ticket)) if ticket else None
        return {"ticket": p[0].ticket, "volume": p[0].volume, "price": p[0].price_open} if p else None

    def close_position(self, ticket, volume, direction, deviation) -> bool:
        m = self.mt5
        tk = m.symbol_info_tick(self.symbol_name)
        req = {"action": m.TRADE_ACTION_DEAL, "symbol": self.symbol_name, "volume": float(volume),
               "type": m.ORDER_TYPE_SELL if direction == "LONG" else m.ORDER_TYPE_BUY, "position": int(ticket),
               "price": tk.bid if direction == "LONG" else tk.ask, "deviation": deviation,
               "magic": 0, "comment": "xau time exit", "type_time": m.ORDER_TIME_GTC, "type_filling": self._filling()}
        return self._send(req)["ok"]

    def deals_for_position(self, pos_id) -> list[dict]:
        m = self.mt5
        ds = m.history_deals_get(position=int(pos_id)) or []
        reason = {getattr(m, "DEAL_REASON_SL", 4): "sl", getattr(m, "DEAL_REASON_TP", 5): "tp",
                  getattr(m, "DEAL_REASON_EXPERT", 3): "expert"}
        out = []
        for x in ds:
            entry = {m.DEAL_ENTRY_IN: "in", m.DEAL_ENTRY_OUT: "out"}.get(x.entry)
            if entry is None:
                continue
            out.append({"entry": entry, "price": float(x.price), "time": pd.Timestamp(x.time, unit="s", tz="UTC"),
                        "reason": reason.get(x.reason, "manual"), "volume": float(x.volume),
                        "profit": float(x.profit) + float(getattr(x, "commission", 0.0)) + float(getattr(x, "swap", 0.0))
                        + float(getattr(x, "fee", 0.0))})
        return out
