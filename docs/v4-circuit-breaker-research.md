# Riset v4: batas harian (circuit breaker) di atas v3

Status: **protokol ditetapkan, hasil belum dilihat** (28 Des 2026).

## Permintaan pengguna dan cara menerjemahkannya
| Permintaan | Terjemahan ke aturan pasti |
|---|---|
| Batas rugi harian 2,5% dibagi ke beberapa peluru | 3 peluru per hari, risiko per peluru 2,5% / 3 = 0,833% saldo |
| Berhenti saat batas rugi harian tersentuh | Setelah 3 trade, atau rugi hari itu mencapai 3R, tidak ada entry baru |
| Berhenti saat target profit harian tercapai | Setelah untung hari itu mencapai 3R (sekitar 2,5% saldo). Angka target **tidak disebut pengguna**; ini pilihan kami, disamakan dengan batas rugi |
| Deteksi fractal dan rejection | Sudah ada di v3: titik balik (pivot 3 kiri, 3 kanan) dan penolakan di zona |
| AI memberi izin arah tren harian | Diganti aturan pasti H4 dan H1 (sudah ada di v3). Model AI bisa "mengingat" harga masa lalu, jadi backtest dengan AI tidak jujur |

Arah tetap hanya BELI, karena SELL tidak lulus ([v4-follow-trend-research.md](v4-follow-trend-research.md)).
Batas harian mengatur risiko; ia tidak diharapkan membuat sinyal lebih akurat.

## Protokol (tidak diubah setelah hasil terlihat)
- **Data:** development 2020–2024. Holdout 2025 ke atas tidak disentuh tanpa persetujuan khusus pengguna.
- **Pembanding utama:** v3 dengan risiko yang sama (0,833%), supaya perbedaannya murni dari batas harian. v3 dengan risiko 1% juga dilaporkan.
- **Ukuran:** return dibagi drawdown terdalam (saldo compounding, dihitung per trade selesai).
- **Lulus** bila v4, dibanding v3 berisiko sama, memenuhi **semua** syarat:
  1. return/drawdown lebih tinggi di 2020–2022 **dan** 2023–2024 (slippage 0,10)
  2. return/drawdown lebih tinggi di 2020–2024 pada slippage 0,20
  3. return 2020–2024 tidak turun lebih dari sepersepuluh (slippage 0,10)
- Tidak ada varian penyelamat setelah hasil terlihat.
