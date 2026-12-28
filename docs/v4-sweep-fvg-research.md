# Riset v4: liquidity sweep dan FVG sebagai pemicu entry

Status: **protokol ditetapkan, hasil belum dilihat** (28 Des 2026).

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
