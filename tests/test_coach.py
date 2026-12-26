import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from xau import coach  # noqa: E402

NOW = "2027-01-09 06:00+00:00"
CRIT = {"min_trades_primary": 60, "min_duration_weeks": 12}


def jrow(**kw):
    base = {"id": "1", "status": "SIGNAL", "role": "primary", "signal_key": "k", "notified_utc": "2027-01-05 10:00+00:00",
            "fill_time_utc": "", "entry_slippage": "", "exit_slippage": "", "exit_time_utc": "", "R": ""}
    return {**base, **kw}


def test_weekly_facts_counts_and_window():
    journal = [
        jrow(id="1", status="CLOSED", fill_time_utc="2027-01-05 10:05+00:00", entry_slippage="0.05",
             exit_slippage="0.0", exit_time_utc="2027-01-05 12:00+00:00", R="1.4"),
        jrow(id="2", status="SKIPPED"),
        jrow(id="3", status="SIGNAL"),
        jrow(id="4", status="CLOSED", notified_utc="2026-12-20 10:00+00:00", fill_time_utc="2026-12-20 10:05+00:00",
             exit_time_utc="2026-12-20 12:00+00:00", R="-1.0"),  # di luar jendela 7 hari
    ]
    signals = [{"role": "primary", "kind": "trade", "R": "1.5", "logged_at_utc": "2027-01-05 12:00+00:00"},
               {"role": "primary", "kind": "trade", "R": "-1", "logged_at_utc": "2026-12-01 12:00+00:00"}]
    shadow = [{"role": "primary", "verdict": "TOLAK", "logged_utc": "2027-01-05 10:00+00:00"}]
    agents = [{"type": "postmortem", "logged_utc": "2027-01-05 12:01+00:00", "text": "Bagus.\nHipotesis: zona skor 4 lebih kuat"}]
    w = coach.weekly_facts(journal_rows=journal, signal_rows=signals, shadow_rows=shadow, agent_records=agents,
                           crit=CRIT, now_utc=NOW)
    p = w["roles"]["primary"]
    assert (p["signals"], p["filled"], p["skipped"], p["unrecorded"]) == (3, 1, 1, 1)
    assert p["closed"] == 1 and p["sum_R"] == 1.4 and p["sim_closed"] == 1
    assert p["risk_verdicts"]["TOLAK"] == 1
    assert p["cumulative"]["closed"] == 2  # kumulatif tetap menghitung semua
    assert w["hypotheses"] == ["zona skor 4 lebih kuat"]
    text = coach.weekly_text(w)
    assert "1 belum dicatat" in text and "+1.40R" in text and "belum adaR" not in text


def test_backlog_parses_ideas_and_dedupes(tmp_path):
    b = coach.Backlog(tmp_path / "b.jsonl")
    text = "Pengantar.\n1. Ide: Filter volatilitas harian\nUji di dev.\n2) Ide: Skor zona minimal 4\n"
    assert [x["title"] for x in b.add_from_text(text, NOW, "m")] == ["Filter volatilitas harian", "Skor zona minimal 4"]
    assert b.add_from_text("Ide: filter volatilitas harian", NOW, "m") == []
    assert len(b.read()) == 2 and b.read()[0]["status"] == "usulan"
    inline = "Ide: Filter A pada v3. Cara uji: dev 0.5R. Ide: Filter B dengan n=4, bukti lemah Ide: Filter C."
    assert [x["title"] for x in b.add_from_text(inline, NOW, "m")] == ["Filter A pada v3", "Filter B dengan n=4, bukti lemah", "Filter C"]


def test_research_facts_mentions_rules_and_backlog():
    f = coach.research_facts(agent_records=[], dev_summary_rows=[
        {"strategy": "v3_reference", "group": "faktor volatile", "n": "282", "mean_R": "0.034",
         "diff_vs_rest": "-0.194", "ci90_lo": "-0.349", "ci90_hi": "-0.039"}],
        journal_rows=[], backlog=[{"title": "Ide lama"}])
    assert "disegel" in f and "faktor volatile" in f and "Ide lama" in f


def test_backlog_set_status(tmp_path):
    b = coach.Backlog(tmp_path / "b.jsonl")
    b.add_from_text("Ide: Filter volatilitas v3. Ide: Skor zona.", NOW, "m")
    assert b.set_status("VOLATILITAS", "ditolak", "docs/v4-volatility-research.md") == 1
    items = b.read()
    assert items[0]["status"] == "ditolak" and items[0]["note"].endswith(".md") and items[1]["status"] == "usulan"
    f = coach.research_facts(agent_records=[], dev_summary_rows=[], journal_rows=[], backlog=items)
    assert "[ditolak]" in f


def test_backlog_skips_reworded_duplicates(tmp_path):
    b = coach.Backlog(tmp_path / "b.jsonl")
    b.add_from_text("Ide: Filter volatilitas v3 reference.", NOW, "m")
    new = b.add_from_text("Ide: Filter volatile v3 reference. Ide: Filter macro headwind v3 reference.", NOW, "m")
    assert [x["title"] for x in new] == ["Filter macro headwind v3 reference"]
    assert coach.similar("Filter spread wide intraday", "Filter spread_wide v3_reference")
    assert not coach.similar("Filter spread wide", "Skor zona minimal 4")
