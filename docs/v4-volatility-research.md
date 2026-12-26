# Riset v4: filter volatilitas untuk v3

Status: **protokol ditetapkan sebelum hasil dilihat** (26 Des 2026). Bagian hasil ditambahkan setelah skrip dijalankan.

## Latar belakang
Ide ini datang dari diagnostik manajer risiko di tahap 2b (`scripts/eval_risk_shadow.py`). Pada v3, trade
bertanda *volatil* rata-rata 0.19R lebih buruk dibanding trade lain (CI 90% −0.35 s/d −0.04), dengan n=282 dari 611.
Peneliti tahap 2c menaruh ide ini di urutan pertama backlog.

**Masalah utama:** ide ini ditemukan di data 2020–2024 yang sama. Kalau diuji ulang di data yang sama,
hasilnya pasti terlihat bagus. Protokol di bawah dibuat untuk mengurangi bias itu, tetapi tidak bisa menghapusnya.
Bukti yang bersih hanya bisa datang dari forward test tersendiri.

## Protokol (tidak diubah setelah hasil terlihat)
- **Data:** development 2020-01-01 s/d 2024-12-31, mode `v3_reference` dengan aturan beku. Holdout tidak disentuh.
- **Simulasi:** kandidat yang lolos filter disimulasikan ulang dengan `simulate_mode`, dengan aturan satu posisi
  dan batas harian yang sama. Trade tidak sekadar dibuang, karena slot yang kosong bisa terisi kandidat lain.
- **Fitur** dihitung kausal pada candle sinyal M5 yang sudah tutup:
  - `range_vs_atr_h4` = (high − low hari ini sejak 00:00 UTC sampai candle sinyal) / ATR14 H4
  - `atr_ratio` = ATR14 H1 / median ATR14 H1 selama 20 hari sebelumnya
- **7 varian** (grid kecil yang ditetapkan sekarang); kandidat dibuang jika:
  - A1.5 / A2.0 / A2.5: `range_vs_atr_h4` ≥ 1.5 / 2.0 / 2.5
  - B1.5 / B1.8 / B2.2: `atr_ratio` ≥ 1.5 / 1.8 / 2.2
  - AB: A2.0 **atau** B1.8 (definisi yang dipakai manajer risiko)
- **Pemilihan:** varian dipilih **hanya dari 2020–2022**, yaitu yang expectancy-nya tertinggi dan masih mempertahankan
  minimal 60% trade baseline. Kalau tidak ada varian yang mengalahkan baseline di 2020–2022, hasilnya ditolak.
- **Validasi:** varian terpilih dinilai di **2023–2024**. Lulus jika **semua** syarat ini terpenuhi:
  1. expectancy naik minimal +0.05R dibanding baseline pada slippage 0.10
  2. net R (total) tidak lebih rendah dari baseline, supaya filter tidak sekadar mengurangi jumlah trade
  3. expectancy tetap lebih baik dari baseline pada slippage 0.20
  4. expectancy ≥ baseline di minimal 4 dari 5 tahun (2020–2024, slippage 0.10)
- **Hasil:**
  - Jika lulus, varian menjadi **kandidat v4**. Ia tidak menggantikan strategi beku yang sedang di-forward test,
    dan hanya bisa dipakai setelah dibekukan sebagai versi baru lalu lolos forward test sendiri.
  - Jika tidak lulus, ide ditandai `ditolak` di backlog.
- **Catatan bias:**
  - 2023–2024 sudah pernah dilihat saat ide ditemukan, jadi validasi ini tidak sepenuhnya out-of-sample
  - 7 varian diuji sekaligus
  - kedua hal ini ikut ditulis di kesimpulan
