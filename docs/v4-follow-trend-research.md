# Riset v4: ikuti arah pasar (tambah SELL saat tren turun)

Status: **protokol ditetapkan, hasil belum dilihat** (28 Des 2026).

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
