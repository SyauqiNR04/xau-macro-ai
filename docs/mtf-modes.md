# Mode entry SCALPING & INTRADAY (multi timeframe) di atas SnR v3

Kode: `src/xau/modes.py`, runner `scripts/run_mtf_modes.py`, tes `tests/test_modes.py`.
Dasar kedua mode = **v3 terpilih** (hasil tertinggi dari `run_snr_v3_optimize.py`): zona SnR kausal M15/H1,
rejection M5, tren H4/H1, LONG-only, sesi 12–17 UTC, blackout CPI/NFP/FOMC, biaya ≤ 20% risiko,
stop-entry konfirmasi, SL struktural.

## Kekurangan v3 yang diperbaiki ("cara trading yang benar")

| Kekurangan v3 | Perbaikan |
|---|---|
| Satu gaya untuk semua: target 1.5R, tahan 4 jam | Dua mode dengan horizon jelas: scalping (≤ 1 jam, 1R) dan intraday (2R, tutup 20:00 UTC) |
| Timeframe besar hanya dipakai sebagai syarat EMA bersilang | Top-down eksplisit per mode: bias → setup/zona → konfirmasi → entry |
| Tidak ada batas risiko harian (bisa overtrading saat hari buruk) | Maks trade per hari + berhenti setelah −2R per hari |
| Target tetap tanpa melihat resistance di depan | Intraday: lewati setup bila swing high H1 terakhir < 1.5R dari entry |
| Posisi bisa terbawa sampai rollover | Intraday: tutup paksa 20:00 UTC (03:00 WIB), tanpa menginap |

## Aturan

**SCALPING — H1 → M15 → M5:** harga di atas EMA20 H1; EMA20 M15 > EMA50 M15; rejection M5 di zona +
buy stop di atas high candle sinyal (berlaku 3 candle); SL zona − 0.25 ATR M15 (0.75–3 ATR M5);
target 1R; tahan maks 12 candle M5; maks 4 trade/hari; stop harian −2R.

**INTRADAY — H4 → H1 → M15 → M5:** close H4 di atas EMA50 H4; zona harus berisi pivot H1;
close M15 terakhir di atas EMA20 M15; buy stop (berlaku 5 candle M5); SL zona − 0.5 ATR M15;
target 2R; ruang ke swing high H1 ≥ 1.5R; tutup 20:00 UTC; maks 2 trade/hari; stop harian −2R.

Parameter ditetapkan sebelum backtest; satu konfigurasi per mode, tidak dioptimasi.

## Hasil development 2020–2024 (holdout 2025+ tetap terkunci)

Slippage USD 0.10/sisi, akun simulasi risiko 1% per trade (compounding).

| Mode | Trade | Trade/bulan | Win rate | Expectancy | CI 95% | Net R | Return akun | Max DD |
|---|---|---|---|---|---|---|---|---|
| v3 (pembanding) | 611 | 10.2 | 49% | +0.138R | [0.045, 0.230] | +84.6 | +123% | −12.7% |
| Scalping | 279 | 4.7 | 54% | +0.067R | [−0.042, 0.176] | +18.7 | +19% | −8.7% |
| Intraday | 146 | 2.4 | 46% | +0.188R | [−0.030, 0.409] | +27.5 | +30% | −10.2% |

Per slippage (expectancy): scalping +0.143 / +0.067 / **−0.059** R (0.05/0.10/0.20);
intraday +0.194 / +0.188 / +0.036 R; v3 +0.188 / +0.138 / +0.084 R.

Per tahun (0.10): intraday 2020 +0.13, 2021 +0.10, 2022 +0.49, 2023 +0.44, **2024 −0.03**;
scalping +0.07, **−0.06**, +0.17, **−0.04**, +0.15.

### Cara membaca

- **Profit total tertinggi tetap v3.** Filter MTF tambahan menyaring banyak trade; sisa trade intraday
  rata-rata lebih bagus per trade (+0.188R), tetapi jumlahnya hanya ~2–3 per bulan sehingga total profit
  lebih kecil dan CI masih mencakup 0.
- **Scalping paling rapuh terhadap biaya:** SL sempit membuat spread + slippage memakan porsi besar R.
  Pada slippage 0.20 sudah rugi. Hanya layak bila eksekusi nyata ≤ 0.10/sisi.
- **Intraday** punya expectancy per trade tertinggi tetapi sampel kecil (146 trade) dan 2024 negatif.
- v3 sendiri dipilih dari 864 konfigurasi → angka v3 optimistis (walk-forward jujur: +0.091R).
  Kedua mode baru dibangun di atas v3, jadi mewarisi bias pemilihan itu.

## Menjalankan

```powershell
.\.venv\Scripts\Activate.ps1
python -m pytest .\tests -q
python .\scripts\run_mtf_modes.py                 # semua mode
python .\scripts\run_mtf_modes.py --modes intraday
```

Laporan: `reports/mtf_modes_summary.csv`, `mtf_modes_annual.csv`, `mtf_modes_funnel.csv`,
`mtf_modes_account.csv`, `mtf_trades_<mode>.csv`.

## Status: DIBEKUKAN (2026-12-22)

v3 (utama) dan intraday (pembanding) dibekukan di `frozen_strategies.yaml`, termasuk prasyarat,
kriteria lulus forward test demo, dan aturan membuka holdout. `tests/test_frozen.py` gagal bila
parameter di kode menyimpang dari file tersebut.
