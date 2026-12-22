"""Tambahkan jadwal rilis CPI mendatang ke data/processed/cpi_release_calendar.csv.

build_cpi_release_calendar.py hanya membaca arsip rilis yang SUDAH terbit. Forward test butuh
jadwal ke depan, jadi baris di bawah diambil dari jadwal resmi BLS:
https://www.bls.gov/schedule/news_release/cpi.htm (dibaca 2026-12-22). Semua pukul 08:30 ET.
Baris yang reference_month-nya sudah ada di CSV tidak diubah. Jalankan ulang bila BLS memperbarui jadwal.

    python .\\scripts\\update_cpi_schedule.py
"""
from __future__ import annotations

import sys
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
CSV = ROOT / "data" / "processed" / "cpi_release_calendar.csv"
SOURCE = "https://www.bls.gov/schedule/news_release/cpi.htm"
SCHEDULE = {  # reference_month: release_date
    "2026-10-01": "2026-11-10", "2026-11-01": "2026-12-10", "2026-12-01": "2027-01-13",
    "2027-01-01": "2027-02-11", "2027-02-01": "2027-03-10", "2027-03-01": "2027-04-13",
    "2027-04-01": "2027-05-12", "2027-05-01": "2027-06-10", "2027-06-01": "2027-07-14",
    "2027-07-01": "2027-08-11", "2027-08-01": "2027-09-14", "2027-09-01": "2027-10-14",
    "2027-10-01": "2027-11-10", "2027-11-01": "2027-12-10",
}


def main():
    if not CSV.exists():
        sys.exit(f"{CSV} belum ada. Jalankan dulu: python .\\src\\build_cpi_release_calendar.py")
    cal = pd.read_csv(CSV, encoding="utf-8-sig", dtype=str)
    have = set(cal["reference_month"])
    et, utc = ZoneInfo("America/New_York"), ZoneInfo("UTC")
    rows = []
    for ref, date in SCHEDULE.items():
        if ref in have:
            continue
        t_et = pd.Timestamp(f"{date} 08:30:00").tz_localize(et)
        rows.append({"reference_month": ref, "release_date": date, "release_time_et": "08:30:00",
                     "release_datetime_et": t_et.strftime("%Y-%m-%d %H:%M:%S"),
                     "release_datetime_utc": t_et.tz_convert(utc).strftime("%Y-%m-%d %H:%M:%S"),
                     "status": "scheduled_bls_schedule", "source_url": SOURCE,
                     "time_basis": "bls_schedule_ET", "release_date_verified": "True",
                     "release_time_verified": "True"})
    if not rows:
        print("Tidak ada baris baru.")
        return
    out = pd.concat([cal, pd.DataFrame(rows)], ignore_index=True)
    out.to_csv(CSV, index=False, encoding="utf-8-sig")
    print(f"Ditambahkan {len(rows)} jadwal CPI: {rows[0]['release_date']} .. {rows[-1]['release_date']}")


if __name__ == "__main__":
    main()
