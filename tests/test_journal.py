"""Tes jurnal forward test (fill/exit nyata) dan rekap terhadap kriteria lulus."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from xau.journal import Journal, summarize, verdict  # noqa: E402


def _setup(direction="LONG", trig=3585.2, sl=3578.0, tp=3596.25, risk=7.3, t="2026-12-28 13:00:00+00:00"):
    return {"direction": direction, "signal_candle_utc": t,
            "order": {"trigger_price": trig, "stop_loss": sl, "take_profit": tp, "risk_usd_per_oz": risk}}


def test_fill_exit_long_slippage_and_R(tmp_path):
    j = Journal(tmp_path / "j.csv")
    r = j.register_signal("primary|a|LONG", "primary", "v3_reference", _setup(), "now")
    assert r["id"] == "1" and r["status"] == "SIGNAL"
    j.fill(3585.4, "2026-12-28 13:10:00+00:00")
    assert j.get(1)["entry_slippage"] == pytest.approx(0.2)
    r = j.exit(3577.9, "2026-12-28 14:00:00+00:00", "sl")
    assert r["exit_slippage"] == pytest.approx(0.1)          # keluar 0.10 lebih buruk dari SL
    assert r["R"] == pytest.approx((3577.9 - 3585.4) / 7.3, abs=1e-3)
    j.save()
    again = Journal(tmp_path / "j.csv")
    assert again.get(1)["status"] == "CLOSED"


def test_short_signs_and_tp():
    j = Journal(Path("unused.csv"))
    j.register_signal("k", "primary", "v3_reference", _setup("SHORT", 3590.0, 3596.0, 3581.0, 6.0), "now")
    j.fill(3589.9, "t")                                         # SHORT fill lebih rendah = lebih buruk
    assert j.get(1)["entry_slippage"] == pytest.approx(0.1)
    r = j.exit(3581.0, "t2", "tp")
    assert r["exit_slippage"] == pytest.approx(0.0) and r["R"] == pytest.approx(8.9 / 6.0, abs=1e-3)


def test_ambiguity_and_errors():
    j = Journal(Path("unused.csv"))
    j.register_signal("a", "primary", "v3_reference", _setup(), "now")
    j.register_signal("b", "secondary", "intraday", _setup(t="x"), "now")
    with pytest.raises(ValueError, match="lebih dari satu"):
        j.fill(1.0, "t")
    with pytest.raises(ValueError, match="tidak ada"):
        j.exit(1.0, "t")
    j.mark_not_triggered("a", "EXPIRED")
    j.fill(3585.3, "t")                                         # hanya #2 yang masih terbuka
    assert j.get(2)["status"] == "FILLED" and j.get(1)["status"] == "NOT_TRIGGERED"
    j.fill(3585.3, "t", id_=1)                                  # dengan ID boleh walau bot bilang batal
    with pytest.raises(ValueError, match="alasan"):
        j.exit(1.0, "t", "kabur", id_=1)
    j.register_signal("c", "primary", "v3_reference", _setup(t="y"), "now")
    assert j.skip("t", note="sibuk")["status"] == "SKIPPED"


def test_registering_twice_keeps_id_and_updates_price():
    j = Journal(Path("unused.csv"))
    j.register_signal("a", "primary", "v3_reference", _setup(), "now")
    r = j.register_signal("a", "primary", "v3_reference", _setup(trig=3585.5), "later")
    assert r["id"] == "1" and r["trigger_price"] == 3585.5 and len(j.rows) == 1


def test_summary_and_verdict():
    rows = []
    for i, R in enumerate([1.5, -1.0, -1.0, 1.5, -1.0]):
        rows.append({"role": "primary", "status": "CLOSED", "R": R, "entry_slippage": 0.05,
                     "exit_slippage": "" if R > 0 else 0.15, "fill_time_utc": f"2026-12-2{i} 13:00:00+00:00"})
    rows.append({"role": "primary", "status": "FILLED", "entry_slippage": 0.3, "fill_time_utc": "2026-12-29"})
    s = summarize(rows)
    assert s["closed"] == 5 and s["open"] == 1
    assert s["expectancy_R"] == pytest.approx(0.0) and s["max_dd_R"] == pytest.approx(2.0)
    assert s["median_slippage"] == pytest.approx(0.05)  # 5x0.05, 3x0.15, 1x0.30
    v = verdict(s, {"min_trades_primary": 60, "min_duration_weeks": 12}, "2027-01-30")
    assert any("5 dari 60" in x for x in v) and any("❌ Rata-rata per trade" in x for x in v)
    assert any("✅ Slippage tengah" in x for x in v) and any("Lama uji" in x for x in v)
    assert not any("BERHENTI" in x for x in v)
