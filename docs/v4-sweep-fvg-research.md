# Riset v4: liquidity sweep dan FVG sebagai pemicu entry

Status: **KEDUANYA TIDAK LULUS** (28 Des 2026). Protokol di-commit sebelum hasil (0547aab). Holdout 2025+ tidak dibuka.

## Yang diuji
Hanya pemicu entry v3 yang diganti. Yang lain tetap sama: hanya BELI saat H4 dan H1 naik, 12–17 UTC, blokir CPI/NFP/FOMC,
filter biaya 20%, BUY STOP di atas high candle sinyal (5 candle), SL di bawah zona dengan jarak 0,5 ATR M15, TP 1,5R, tahan 4 jam.

| Ide | Aturan pasti | Zona (untuk SL) |
|---|---|---|
| Liquidity sweep | Low swing terakhir (M15 atau H1, 3 kiri 3 kanan) ditembus pertama kali, lalu candle M5 menutup kembali di atasnya dalam 3 candle | Low tusukan sampai low lama |
| FVG | Low candle ke-3 M15 di atas high candle ke-1, celah minimal 0,25 ATR M15, badan candle tengah minimal 55% rentangnya. Sinyal: harga pertama kali kembali ke celah dan ditolak di M5 (syarat penolakan sama dengan v3), dalam 24 jam, belum ada penutupan di bawah celah | Celah itu sendiri |

Setiap low dan setiap celah hanya dipakai sekali. Ini terjemahan kami; trader ICT lain bisa memakai definisi berbeda.

**Perubahan sebelum hasil dilihat:** versi awal sweep hanya memakai low H1 dan memberi 56 kandidat, terlalu sedikit untuk dinilai.
Low M15 ditambahkan berdasarkan jumlah kandidat saja; untung-rugi belum dihitung.

## Protokol (tidak diubah setelah hasil terlihat)
- **Data:** development 2020–2024. Holdout 2025 ke atas tetap disegel.
- **Pembanding:** v3, risiko 1% per trade, saldo compounding.
- Satu ide **lulus** bila memenuhi **semua** syarat:
  1. minimal 100 trade
  2. batas bawah rentang kepercayaan 97,5% rata-rata R di atas 0 (lebih ketat dari 95% karena ada dua ide), slippage 0,10
  3. return/drawdown di atas v3 di 2020–2022 **dan** 2023–2024, slippage 0,10
  4. rata-rata R di atas 0 pada slippage 0,20
- Tidak ada varian penyelamat setelah hasil terlihat.

## Hasil (development 2020–2024, risiko 1%)
| Pemicu | Slippage | Trade | Win rate | Rata-rata | CI 97,5% | Return | Drawdown |
|---|---|---|---|---|---|---|---|
| v3 (pembanding) | 0,10 | 611 | 49,1% | +0,138R | +0,029 s/d +0,246 | +123,3% | 12,7% |
| Liquidity sweep | 0,10 | 196 | 44,4% | −0,044R | −0,214 s/d +0,127 | −9,3% | 18,8% |
| FVG | 0,10 | 177 | 42,9% | −0,070R | −0,241 s/d +0,103 | −12,6% | 16,3% |
| Liquidity sweep | 0,20 | 178 | 44,4% | −0,069R | | −12,5% | 18,5% |
| FVG | 0,20 | 167 | 41,3% | −0,111R | | −17,7% | 20,7% |

Keduanya hanya lolos syarat jumlah trade; syarat 2, 3, dan 4 gagal. Kesimpulan berlaku untuk definisi di atas, bukan seluruh metode ICT.

## Peringkat semua strategi yang pernah dicoba
Dihitung ulang dengan cara yang sama oleh `scripts/research_rank_strategies.py` (2020–2024, risiko 1%, compounding).

| Strategi | Trade | Return, slippage 0,10 | Drawdown | Return, slippage 0,20 | Return 2023–2024 |
|---|---|---|---|---|---|
| v3 BELI + SELL | 1017 | +179,4% | 17,5% | +27,1% (drawdown 24,0%) | +37,4% |
| **v3 (dipakai)** | 611 | +123,3% | 12,7% | +40,6% | +34,6% |
| v3 + batas harian | 575 | +109,2% | 12,1% | +41,1% | +30,1% |
| v3 + volatilitas A2.0 | 299 | +92,8% | 9,8% | +40,5% | +12,2% |
| v3 + volatilitas A1.5 | 103 | +61,5% | 3,3% | +35,8% | +9,5% |
| Intraday (dipakai) | 146 | +29,9% | 10,2% | +2,8% | +6,6% |
| Scalping | 279 | +19,2% | 8,7% | −7,8% | +6,8% |
| Liquidity sweep | 196 | −9,3% | 18,8% | −12,5% | −4,7% |
| FVG | 177 | −12,6% | 16,3% | −17,7% | −1,7% |

- Peringkat ini deskriptif: memilih yang teratas setelah melihat hasil membuat angkanya cenderung terlalu bagus.
- Di pencarian 864 kombinasi parameter v3, enam total R tertinggi juga BELI + SELL.
- Strategi pertama proyek (teknikal dan teknikal + makro) rugi dan diuji sampai Okt 2026, sebelum aturan segel ada. Untuk aturan SnR v3/v4,
  hasil 2025 ke atas belum pernah dihitung.
