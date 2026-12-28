# Riset v4: trend following dua arah di H4

Status: **protokol ditetapkan, hasil belum dilihat** (28 Des 2026).

Permintaan pengguna: strategi yang aman untuk BUY dan SELL, dan tetap mengikuti tren yang sedang berjalan.
Dasarnya aturan breakout gaya Turtle, diterapkan ke candle H4 (aslinya candle harian).

## Aturan
| Bagian | BUY | SELL |
|---|---|---|
| Tren | EMA50 H4 di atas EMA200 H4 | EMA50 H4 di bawah EMA200 H4 |
| Masuk | Candle H4 tutup di atas puncak N candle sebelumnya | Candle H4 tutup di bawah dasar N candle sebelumnya |
| Stop loss | 2 x ATR14 H4 di bawah entry | 2 x ATR14 H4 di atas entry |
| Keluar | Candle H4 tutup di bawah dasar M candle terakhir | Candle H4 tutup di atas puncak M candle terakhir |

- Dua varian saja, angka klasik Turtle: N/M = 20/10 dan 55/20. Tidak ada pencarian parameter.
- Tidak ada TP: untung dibiarkan berjalan. Satu posisi sekaligus, tanpa menambah posisi, risiko 1%.
- Posisi bisa menginap dan melewati berita serta akhir pekan. Celah harga dihitung di harga pembukaan.
- Swap XAUUSDm di akun demo 28 Des 2026 adalah 0. Karena bisa berubah, diuji juga biaya 5% per tahun dari nilai posisi, dua arah.

## Protokol (tidak diubah setelah hasil terlihat)
- **Data:** development 2020–2024. Holdout 2025 ke atas tetap disegel.
- Ini ide v4 kelima di data yang sama, jadi syaratnya lebih ketat. Varian **lulus** bila memenuhi **semua**:
  1. minimal 100 trade
  2. BUY dan SELL masing-masing untung rata-rata, slippage 0,10
  3. untung rata-rata di 2020–2022 dan di 2023–2024
  4. batas bawah rentang kepercayaan 99% rata-rata R di atas 0
  5. tetap untung pada slippage 0,20 ditambah swap 5% per tahun
  6. drawdown terdalam, termasuk rugi mengambang, paling besar 15% pada risiko 1%
- Tidak ada varian penyelamat setelah hasil terlihat.
