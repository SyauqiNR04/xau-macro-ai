import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from xau import risk  # noqa: E402


def test_clean_context_is_setuju():
    a = risk.assess({"direction": "LONG", "day_R": 0.0, "loss_streak": 0, "range_vs_atr_h4": 1.0, "atr_ratio": 1.0})
    assert a["verdict"] == "SETUJU" and a["flags"] == []


def test_one_soft_flag_is_ragu_two_is_tolak():
    assert risk.assess({"loss_streak": 3})["verdict"] == "RAGU"
    assert risk.assess({"loss_streak": 3, "events_in_hold": ["CPI"]})["verdict"] == "TOLAK"


def test_hard_flags():
    a = risk.assess({"day_R": -2.5})
    assert a["verdict"] == "TOLAK" and a["flags"][0]["level"] == "hard"
    assert risk.assess({"fwd_drawdown_R": 11})["verdict"] == "TOLAK"
    assert risk.assess({"day_R": -1.2})["verdict"] == "RAGU"


def test_macro_headwind_only_for_long():
    ctx = {"real_yield_chg5": 0.2, "dollar_chg5_pct": 0.8}
    assert risk.assess({**ctx, "direction": "LONG"})["verdict"] == "RAGU"
    assert risk.assess({**ctx, "direction": "SHORT"})["verdict"] == "SETUJU"
    assert risk.assess({"real_yield_chg5": 0.2, "dollar_chg5_pct": 0.1, "direction": "LONG"})["verdict"] == "SETUJU"


def test_loss_streak_and_weekend():
    assert risk.loss_streak([1, -1, -0.5, -1]) == 3
    assert risk.loss_streak([-1, 1]) == 0
    assert risk.crosses_weekend("2026-12-25 18:00+00:00", 240)  # Jumat 18:00 + 4 jam
    assert not risk.crosses_weekend("2026-12-25 10:00+00:00", 60)
    assert not risk.crosses_weekend("2026-12-24 22:00+00:00", 240)  # Kamis


def test_shadow_report_joins_on_signal_key(tmp_path):
    p = tmp_path / "s.csv"
    risk.log_shadow(p, {"role": "primary", "signal_key": "k1", "verdict": "SETUJU", "flags": [], "context": {}})
    risk.log_shadow(p, {"role": "primary", "signal_key": "k2", "verdict": "TOLAK", "flags": ["streak"], "context": {}})
    import csv
    rows = list(csv.DictReader(open(p, encoding="utf-8")))
    journal = [{"signal_key": "k1", "role": "primary", "status": "CLOSED", "R": "1.5"},
               {"signal_key": "k2", "role": "primary", "status": "SKIPPED", "R": ""}]
    rep = risk.shadow_report(rows, journal)["primary"]
    assert rep["assessed"] == 2 and rep["pending"] == 1
    assert rep["groups"]["SETUJU"] == {"n": 1, "mean_R": 1.5, "win_rate": 1.0}
    assert rep["groups"]["TOLAK"]["n"] == 0
