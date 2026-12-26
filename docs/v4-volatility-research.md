# Riset v4: filter volatilitas untuk v3

Status: **selesai — DITOLAK** (26 Des 2026). Protokol ditetapkan dan di-commit sebelum hasil dilihat; bagian hasil ditambahkan sesudahnya.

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

## Hasil (dijalankan 26 Des 2026, setelah protokol di-commit pada `5bc5fab`)
Skrip: `python .\scripts\research_v4_volatility.py`. Laporan: `reports/v4_volatility_variants.csv`,
`reports/v4_volatility_annual.csv`, `reports/v4_volatility_verdict.json`.

Baseline cocok dengan strategi beku: 611 trade, expectancy +0.138R (slippage 0.10).

| Varian | 2020–2022: trade | 2020–2022: exp. R | 2023–2024: trade | 2023–2024: exp. R | 2023–2024: net R |
|---|---|---|---|---|---|
| BASE | 350 | +0.151 | 261 | +0.121 | +31.6 |
| A1.5 | 65 | +0.607 | 38 | +0.246 | +9.3 |
| A2.0 | 184 | +0.302 | 115 | +0.107 | +12.3 |
| A2.5 | 261 | +0.204 | 174 | +0.041 | +7.1 |
| B1.5 | 324 | +0.162 | 242 | +0.112 | +27.0 |
| B1.8 | 335 | +0.164 | 257 | +0.112 | +28.8 |
| B2.2 | 345 | +0.147 | 260 | +0.116 | +30.1 |
| AB | 183 | +0.298 | 115 | +0.107 | +12.3 |

- **Pemilihan (2020–2022):** varian yang memenuhi syarat adalah A2.5, B1.5, dan B1.8. A1.5, A2.0, dan AB gugur
  karena menyisakan kurang dari 60% trade. Varian terpilih adalah **A2.5**, dengan expectancy +0.204R dibanding baseline +0.151R.
- **Validasi (2023–2024):** A2.5 hanya +0.041R dibanding baseline +0.121R (selisih −0.080R), dan net R turun 24.4R.
  Pada slippage 0.20 juga lebih buruk (−0.095R). Hanya 2 dari 5 tahun yang ≥ baseline. **Keempat syarat gagal.**

## Kesimpulan: **DITOLAK**
- Filter volatilitas tidak lolos protokol. Ide ini ditandai `ditolak` di backlog riset.
- Pola yang terlihat: semua varian A (rentang harian) tampak sangat bagus di 2020–2022, tetapi keunggulannya
  hampir hilang di 2023–2024. Ini tanda klasik efek yang tidak stabil antar periode atau sekadar kebetulan,
  bukan sinyal yang bisa diandalkan.
- Varian B (ATR H1 terhadap median) hampir tidak mengubah apa pun.
- Sesuai protokol, tidak ada "penyelamatan" setelah hasil terlihat, misalnya memilih A1.5 atau mengganti periode.
  Kalau ingin menguji lagi, perlu hipotesis baru dengan protokol baru, dan sebaiknya memakai data forward.
- Strategi beku dan manajer risiko tidak berubah. Faktor *volatil* tetap dicatat dalam mode bayangan,
  jadi forward test akan menunjukkan apakah faktor ini punya arti di data yang benar-benar baru.
