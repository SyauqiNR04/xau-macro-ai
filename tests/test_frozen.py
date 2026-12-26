"""Penjaga: aturan di src/xau/modes.py harus sama dengan frozen_strategies.yaml."""
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from xau.improve import ImproveConfig  # noqa: E402
from xau.modes import MODES  # noqa: E402

FROZEN = yaml.safe_load((ROOT / "frozen_strategies.yaml").read_text(encoding="utf-8"))


def _check(spec):
    mode = MODES[spec["mode"]]
    imp = {**ImproveConfig().to_dict(), **mode.improve}
    p = spec["params"]
    assert imp["long_only"] is p["long_only"]
    assert [imp["session_start_utc"], imp["session_end_utc"]] == p["session_utc"]
    for key in ("confirm_bars", "target_r", "max_hold_bars", "max_cost_to_risk", "struct_buffer_m15_atr"):
        assert imp[key] == p[key], key
    assert imp["news"] is p["news"] and imp["fomc"] is p["fomc"]
    assert imp["confirm"] and imp["struct_sl"] and imp["session"] and imp["cost"]
    return mode


def test_primary_matches_frozen():
    spec = FROZEN["strategies"]["primary"]
    mode = _check(spec)
    assert mode.mtf == "none" and mode.max_trades_day is None and mode.force_close_utc is None


def test_secondary_matches_frozen():
    spec = FROZEN["strategies"]["secondary"]
    mode = _check(spec)
    assert mode.mtf == "intraday"
    assert mode.room_min_r == spec["params"]["room_min_r"]
    assert mode.max_trades_day == spec["daily_limits"]["max_trades_day"]
    assert mode.daily_loss_r == spec["daily_limits"]["daily_loss_r"]
    assert list(mode.force_close_utc) == spec["force_close_utc"]
