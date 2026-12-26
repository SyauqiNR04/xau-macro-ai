# SnR v2 — perbaikan anti fake candle (uji development + demo)

## Apa yang diubah

Logika zona SnR asli (`src/xau/snr.py`) **tidak diubah**. Perbaikan ada di `src/xau/improve.py`
dan diterapkan di atas sinyal asli:

| Filter | Aturan | Alasan |
|---|---|---|
| `confirm` | Entry = buy stop di atas high candle sinyal (+spread) / sell stop di bawah low, berlaku 3 candle M5. Batal jika harga menembus sisi lain zona lebih dulu. | Fake candle = candle rejection yang tidak dilanjutkan. Menunggu harga menembus candle sinyal menyaring sebagian besar fake. |
| `struct_sl` | SL di luar zona + 0.5×ATR M15 (minimal 1×ATR M5, maksimal 4×ATR M5). | SL 1.5×ATR M5 dari entry sering berada di dalam zona → kena wick. |
| `cost` | Tolak setup jika (spread + 2×slippage) / risiko > 15%. | Risiko M5 yang sempit membuat biaya memakan sebagian besar R. |
| `session` | Hanya sinyal 07:00–17:00 UTC (14:00–24:00 WIB). | Hindari jam sepi/rollover dengan spread lebar. |
| `news` | Blokir ±60 menit rilis CPI (kalender BLS) dan ±90 menit perkiraan NFP (Jumat pertama). | Spike news paling sering menghasilkan candle palsu. FOMC belum masuk kalender. |
| `fib` | Zona harus overlap golden pocket 0.5–0.786 swing H1 terakhir. | **Diuji tetapi tidak dipakai** — lihat hasil. |

Parameter ditetapkan sebelum pengujian dan **tidak** dioptimasi.

## Hasil ablation (development 2020–2024, slippage USD 0.10/sisi)

| Varian | Trade | Win rate | Expectancy | CI 95% | PF |
|---|---|---|---|---|---|
| A baseline | 7180 | 27.6% | −0.279R | [−0.308, −0.250] | 0.63 |
| D + fib saja | 890 | 27.2% | −0.279R | [−0.364, −0.193] | 0.63 |
| E + confirm | 3565 | 34.6% | −0.093R | [−0.137, −0.048] | 0.86 |
| G confirm + struct_sl | 3255 | 37.7% | −0.020R | [−0.066, 0.025] | 0.97 |
| **I semua kecuali fib (v2)** | **955** | **41.2%** | **+0.025R** | [−0.059, 0.103] | 1.04 |
| H semua + fib | 102 | 38.2% | −0.024R | [−0.269, 0.230] | 0.96 |

Varian v2 (I) per skenario slippage: +0.079R (0.05; CI [0.008, 0.153]), +0.025R (0.10), −0.026R (0.20).
Per tahun (slippage 0.10): 2020 +0.11, 2021 −0.06, 2022 +0.07, 2023 +0.00, 2024 +0.02.
Split: selection 2020–2022 +0.033R, validation 2023–2024 +0.016R.
LONG +0.067R (587 trade), SHORT −0.040R (368 trade).

### Cara membaca hasil ini

- Konfirmasi stop-entry adalah perbaikan terbesar: expectancy naik dari −0.28R ke −0.09R.
- Fibonacci golden pocket **tidak** menambah edge pada zona ini (expectancy sama dengan baseline)
  dan hanya mengurangi jumlah trade.
- v2 mendekati impas sampai sedikit positif, tetapi CI masih mencakup 0 pada slippage 0.10 dan
  hasilnya sangat sensitif terhadap biaya. 10 varian diuji pada data yang sama, sehingga hasil
  terbaik cenderung optimistis (multiple testing). **Belum terbukti profitable.**

## Cara menjalankan

```powershell
.\.venv\Scripts\Activate.ps1
python -m pytest .\tests -q                                # termasuk tests/test_snr_v2.py
python .\scripts\run_snr_v2_ablation.py                    # bangun sinyal dev (~35 menit) + ablation
python .\scripts\run_snr_v2_ablation.py --cache            # pakai cache sinyal (detik)
python .\src\download_intraday_mt5.py                      # perbarui data dari MT5
python .\scripts\snr_v2_live_signal.py                     # setup v2 terbaru -> reports/snr_v2_live_signal.json
```

Laporan: `reports/snr_v2_ablation_summary.csv`, `reports/snr_v2_ablation_annual.csv`,
`reports/snr_v2_filter_funnel.csv`, `reports/snr_v2_trades_<varian>.csv`.

## Rencana uji yang disarankan

1. **Forward test demo** minimal 8–12 minggu atau 100 trade dengan aturan v2 persis (tanpa diubah).
   Catat slippage dan spread aktual Exness di setiap entry — v2 runtuh jika slippage ≈ 0.20.
2. Bandingkan hasil demo dengan distribusi backtest (win rate ~41%, expectancy sekitar 0).
3. Holdout 2025+ dibuka **sekali** saja, setelah aturan v2 dibekukan dan dicatat
   (lihat README; holdout tidak disentuh dalam pekerjaan ini).
4. Ide berikutnya (uji satu per satu, di development): LONG-only, menambah FOMC ke kalender
   news, dan konfirmasi close M15.
