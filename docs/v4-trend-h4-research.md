# Riset v4: trend following dua arah di H4

Status: **KEDUA VARIAN TIDAK LULUS** (28 Des 2026). Protokol di-commit sebelum hasil (378e34c). Holdout 2025+ tidak dibuka.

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

## Hasil (development 2020–2024, risiko 1%, drawdown termasuk rugi mengambang)
| Varian | Biaya | Trade | Win rate | Rata-rata | Return | Drawdown |
|---|---|---|---|---|---|---|
| H4 20/10 | slippage 0,10 | 143 | 27,3% | +0,019R | −1,0% | 28,6% |
| H4 20/10 | 0,20 + swap 5% | 145 | 26,2% | −0,080R | −14,2% | 34,0% |
| H4 55/20 | slippage 0,10 | 88 | 23,9% | +0,057R | +2,3% | 23,0% |
| H4 55/20 | 0,20 + swap 5% | 88 | 21,6% | −0,059R | −7,4% | 27,8% |
| v3 BELI (pembanding) | slippage 0,10 | 611 | 49,1% | +0,138R | +123,3% | 13,8% |
| v3 BELI + SELL (pembanding) | slippage 0,10 | 1017 | 47,9% | +0,108R | +179,4% | 18,6% |

- BUY untung (+0,198R dan +0,404R), SELL rugi (−0,244R dan −0,420R). Emas cenderung naik sepanjang periode uji.
- 20/10 hanya lolos syarat jumlah trade; 55/20 gagal di semua syarat.
- Drawdown di sini sedikit lebih besar daripada laporan sebelumnya karena rugi mengambang ikut dihitung.
