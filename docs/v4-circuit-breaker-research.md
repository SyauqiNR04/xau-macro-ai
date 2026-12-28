# Riset v4: batas harian (circuit breaker) di atas v3

Status: **TIDAK LULUS** (28 Des 2026). Protokol di-commit sebelum hasil (89a4d04). Holdout 2025+ belum dibuka.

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

## Hasil (development 2020–2024)
| Varian | Slippage | Trade | Rata-rata | Return | Drawdown terdalam | Return/drawdown | Hari terburuk |
|---|---|---|---|---|---|---|---|
| v3, risiko 1% | 0,10 | 611 | +0,138R | +123,3% | 12,7% | 9,73 | −4,06% |
| v3, risiko 0,833% | 0,10 | 611 | +0,138R | +96,5% | 10,6% | 9,10 | −3,39% |
| **v4 batas harian** | 0,10 | 575 | +0,135R | +86,0% | 10,1% | 8,51 | −2,58% |
| v3, risiko 0,833% | 0,20 | 443 | +0,084R | +33,3% | 10,3% | 3,25 | −2,63% |
| **v4 batas harian** | 0,20 | 431 | +0,086R | +33,7% | 10,3% | 3,29 | −2,63% |

- Syarat 1 **gagal**: 2020–2022 sedikit lebih baik (7,11 lawan 7,08), 2023–2024 lebih buruk (2,46 lawan 2,68).
- Syarat 2 lulus tipis (3,29 lawan 3,25).
- Syarat 3 **gagal**: return turun 10,8% dari semula (96,5% menjadi 86,0%), batasnya 10%.
- Pada slippage 0,10, 36 trade yang dibuang rata-rata +0,19R. Di sampel ini batas harian lebih sering memotong trade untung.
- Manfaat nyatanya: hari terburuk mengecil dari −3,39% ke −2,58%. Tidak persis 2,5% karena spread dan slippage saat SL.

Koreksi teknis sebelum hasil terlihat: pemeriksaan "semua trade selesai di hari yang sama" ternyata salah (satu trade 24 Des 2020
menginap karena libur Natal). Diganti pemeriksaan bahwa posisi tidak tumpang tindih; hasil trade dihitung ke hari entry.
