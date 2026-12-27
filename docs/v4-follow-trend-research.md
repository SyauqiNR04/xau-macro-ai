# Riset v4: ikuti arah pasar (tambah SELL saat tren turun)

Status: **selesai — TIDAK LULUS** (28 Des 2026). Protokol di-commit pada `9b85b46` sebelum hasil dilihat.

## Latar belakang
Strategi beku hanya BELI, jadi tidak ada sinyal saat tren H4 atau H1 turun. Pengguna meminta aturan yang mengikuti arah pasar:
BELI saat H4 dan H1 naik, SELL saat H4 dan H1 turun.

**Yang sudah diketahui sebelum uji ini:** di v2, SELL rata-rata −0.040R (368 trade) dan BELI +0.067R (587 trade). Pilihan
"hanya BELI" juga menang di pencarian 864 kombinasi v3 di data yang sama. Jadi data ini tidak sepenuhnya baru untuk ide SELL.

## Protokol (tidak diubah setelah hasil terlihat)
- **Data:** development 2020-01-01 s/d 2024-12-31. Holdout 2025 ke atas tidak disentuh.
- **Aturan yang diuji:** sama persis dengan strategi beku, hanya `long_only` menjadi `false`. SELL adalah cermin BELI: harga menolak
  zona resistance, EMA50 H4 di bawah EMA200, EMA20 H1 di bawah EMA50, lalu SELL STOP. Tidak ada parameter lain yang dicari.
- **Dua mode:** `v3_reference` (utama, yang menentukan keputusan) dan `intraday` (pembanding, hanya dilaporkan).
- **Simulasi:** `simulate_mode` dengan satu posisi sekaligus dan biaya yang sama.
- **Lulus** bila mode utama memenuhi **semua** syarat ini:
  1. rata-rata SELL di atas 0R pada slippage 0.10, di 2020–2022 **dan** di 2023–2024
  2. rata-rata SELL di atas 0R pada slippage 0.20 di 2020–2024
  3. rata-rata SELL di atas 0R di minimal 3 dari 5 tahun
  4. di 2020–2024, total R gabungan BELI+SELL tidak lebih rendah dari hanya BELI, dan drawdown terdalam paling besar 1.25x
- **Hasil:** bila lulus, versi ini menjadi kandidat yang harus dibekukan sebagai versi baru dan memulai forward test dari nol.
  Bila gagal, ide ditandai `ditolak`. Tidak ada varian penyelamat setelah hasil terlihat.

## Hasil (dijalankan 28 Des 2026)
Skrip: `python .\scripts\research_v4_follow_trend.py`. Baseline cocok dengan strategi beku: 611 trade, +0.138R.

| Mode utama (v3) | Trade | Rata-rata, slippage 0.10 | Total R | Drawdown terdalam | Rata-rata, slippage 0.20 |
|---|---|---|---|---|---|
| Hanya BELI | 611 | +0.138R | +84.6R | 12.9R | +0.084R |
| Bagian SELL saja | 406 | +0.062R (CI 90% −0.030 s/d +0.159) | +25.1R | 12.5R | −0.030R |
| BELI + SELL | 1017 | +0.108R | +109.7R | 18.4R | +0.040R |

| Syarat | Hasil |
|---|---|
| 1. SELL positif di kedua periode | Lolos: +0.081R (2020–2022), +0.022R (2023–2024) |
| 2. SELL positif pada slippage 0.20 | **Gagal**: −0.030R |
| 3. SELL positif di minimal 3 dari 5 tahun | Lolos: 4 dari 5 |
| 4. Total R tidak turun dan drawdown ≤ 1.25x | **Gagal**: total R naik, tetapi drawdown 1.42x (18.4R vs 12.9R) |

Mode intraday (pembanding): SELL −0.060R pada slippage 0.10 dan −0.082R pada 0.20.

## Kesimpulan
- **Tidak lulus** protokol. Strategi beku tidak berubah.
- SELL di mode utama tidak seburuk di v2: sedikit untung bila slippage 0.10, tetapi rugi bila 0.20, dan CI masih mencakup nol.
- Drawdown gabungan 18.4R melewati batas berhenti forward test (15R).
- SELL di mode intraday rugi pada kedua tingkat slippage.
- Slippage nyata belum diketahui. Forward test akan mengukurnya, dan itu menentukan apakah ide SELL layak diuji ulang dengan protokol baru.

## Catatan deskriptif (dihitung setelah hasil, bukan syarat)
| Mode utama 2020–2024 | Trade per minggu | Minggu tanpa trade | Jeda terlama |
|---|---|---|---|
| Hanya BELI | 2.3 | 46% | 113 hari (Apr–Agu 2022) |
| BELI + SELL | 3.9 | 13% | 20 hari |
