# Progress proyek xau-macro-ai

Periode: 21 Okt 2026 – 26 Des 2026. Untuk uji di akun demo, **bukan saran finansial**. Bot hanya membuka order di **akun demo**, dan hanya bila eksekusi otomatis dinyalakan sendiri oleh pengguna.

## Ringkasan singkat

Proyek ini berawal dari repo riset untuk scanner support/resistance (SnR) XAUUSD. Sekarang ia sudah menjadi
**sistem forward test yang berjalan 24/7**. Isinya: strategi yang dibekukan, bot Telegram, jurnal fill nyata,
tim analis (2 dari kode, 3 agent AI), manajer risiko mode bayangan, **eksekusi otomatis khusus akun demo** dengan lot yang
mengikuti saldo, dan akses terbatas untuk akun Telegram lain. Forward test resmi dimulai **Senin, 28 Des 2026**.

## Kronologi

### Tahap 0: Fondasi riset (21–27 Okt)
- Scanner SnR multi-timeframe, dengan perbaikan untuk zona yang tumpang tindih, candle yang belum tutup, dan zona waktu.
- Mesin backtest yang ketat:
  - validasi data dan spread
  - audit lookahead
  - sinyal yang dihitung kausal
  - simulasi stop dan target yang tervektorisasi
  - interval kepercayaan bootstrap
- **Holdout disegel**: data 2025 ke atas tidak boleh dilihat sampai strategi lolos forward test.
- Eksperimen awal filter makro (FRED) dan EMA pullback.
- **PR #1**: cache SnR inkremental dengan SQLite ([incremental-snr.md](incremental-snr.md)).

### Tahap 1: Strategi v2 dan v3 serta simulasi akun ([snr-v2.md](snr-v2.md))
- **v2**: entry dengan stop-entry, SL struktural, biaya, filter sesi, dan news blackout.
- **v3**: pencarian 864 kombinasi parameter, lalu walk-forward dan simulasi akun.
- Data XAUUSD diperbarui langsung dari MT5 Exness.

### Tahap 2: Mode scalping dan intraday, lalu pembekuan ([mtf-modes.md](mtf-modes.md))
- Dua cara entry, keduanya dengan konfirmasi multi-timeframe: **scalping** dan **intraday**.
- Strategi dibekukan sebagai `snr-v3-intraday-2026-12-22`:
  - **v3 sebagai strategi utama** (hanya LONG)
  - **intraday sebagai pembanding**
- Kriteria forward test ditetapkan sebelum melihat hasil:
  - **Durasi dan ukuran:** minimal 12 minggu dan minimal 60 trade.
  - **Lulus:** expectancy di atas 0, median slippage paling besar 0.10, max drawdown paling besar 15R.
  - **Berhenti lebih awal:** drawdown lebih dari 15R, atau median slippage lebih dari 0.20 setelah 30 trade.

Hasil di data development 2020–2024 dengan slippage 0.10. Angkanya optimistis karena ada bias multiple testing.

| Strategi | Expectancy | Jumlah trade | Return akun (risiko 1%) | Max DD |
|---|---|---|---|---|
| v3 (utama) | +0.138R (walk-forward sekitar +0.09R) | 611 | +123% | −12.7% |
| Intraday (pembanding) | +0.188R (CI mencakup 0) | 146 | +30% | −10.2% |

### Tahap 3: Prasyarat forward test
- Kalender FOMC 2026–2027 dan jadwal rilis CPI dari BLS.
- Scanner live (`scripts/frozen_live_signal.py`) yang memakai fungsi yang sama persis dengan backtest.

### Tahap 4: Bot Telegram ([telegram-bot.md](telegram-bot.md))
- **Tahap 1**:
  - update data MT5 inkremental, hanya untuk candle yang sudah tutup
  - scan setiap candle M5
  - notifikasi saat ada setup baru atau statusnya berubah
  - ringkasan harian pukul 06:00 UTC
  - perintah `/status`, `/bias`, `/news`
- **Jurnal forward test**: `/fill`, `/exit`, `/skip`, `/jurnal`, `/rekap`. Jurnal mencatat slippage dan R nyata, lalu membandingkannya dengan kriteria lulus.
- **Berjalan otomatis**:
  - lewat Windows Task Scheduler (`scripts/run_bot.ps1`)
  - menyala ulang sendiri kalau mati
  - hanya satu instance
  - log disimpan dalam UTF-8

### Tahap 5: Tim analis AI (tahap 2a)
- Tiga peran:
  - **analis pasar**
  - **analis news dan makro**, dengan data FRED: yield 10Y, real yield, breakeven, dan indeks dolar
  - **penulis jurnal**, yang mengevaluasi setiap trade
- Pengaman:
  - semua fakta dihitung oleh kode
  - kalimat yang memuat angka di luar fakta dibuang
  - AI dilarang memberi saran entry
  - AI berjalan di thread terpisah, jadi sinyal tidak pernah tertunda
- Perintah `/analisa` dan `/pelajaran`.
- Model diakses lewat 9router:
  - 15 model sudah diuji
  - combo **`analist-stabil`** memakai strategi fallback: gemini-3.5-flash-lite, lalu gemini-3.6-flash, gemini-3-flash-preview, dan nemotron-3.5-super-vl:free
  - hasil uji: 12/12 panggilan berhasil, sekitar 5 detik, tanpa angka karangan
- **PR #2** di-merge.

### Tahap 6: Manajer risiko mode bayangan (tahap 2b)
- Verdict 🟢 SETUJU, 🟡 RAGU, atau 🔴 TOLAK dari 9 faktor deterministik (`src/xau/risk.py`):
  - rugi hari ini
  - kalah beruntun
  - volatilitas
  - spread
  - rilis berdampak tinggi selama masa tahan
  - real yield dan dolar yang sama-sama naik
  - posisi yang bisa tertahan sampai akhir pekan
  - posisi terbuka
  - drawdown forward test
- Verdict **hanya dicatat** (`reports/risk_shadow.csv`) dan tidak memblokir sinyal. `/risiko` membandingkan verdict dengan R nyata.
- Uji di data development:
  - v3: SETUJU +0.24R, RAGU +0.09R, TOLAK +0.07R
  - faktor "volatil" −0.19R dibanding trade lain (CI 90% −0.35 s/d −0.04)
  - intraday: tidak ada perbedaan yang jelas
  - hasil ini hanya petunjuk, bukan dasar filter
- **PR #3** di-merge.

### Tahap 7: Pelatih mingguan dan peneliti (tahap 2c)
- **🏋 Pelatih mingguan** (`src/xau/coach.py` dan `src/xau/analysts.py`):
  - setiap **Sabtu** bot mengirim rekap 7 hari yang dihitung kode: sinyal yang diambil, dilewati, dan belum dicatat; R nyata dibanding simulasi bot; slippage; verdict risiko; progres kriteria; hipotesis dari penulis jurnal
  - pelatih menulis evaluasi dan satu fokus perbaikan proses, tanpa menilai strategi dari sampel kecil
  - perintah `/mingguan`
- **🔬 Peneliti**:
  - setelah rekap Sabtu atau lewat `/riset`, peneliti mengusulkan maksimal 3 ide v4 beserta cara mengujinya **hanya di data development**
  - ide disimpan ke `reports/research_backlog.jsonl` berstatus `usulan`; lihat dengan `/riset daftar`
  - ide pertama: filter volatilitas untuk v3, yang punya bukti terkuat dari uji tahap 2b
- Mode `--dry-run` sekarang menulis ke file `*.dryrun.*` terpisah, jadi jurnal asli tidak tersentuh.
- **PR #5** di-merge. PR #4 berisi dokumen ini.

### Tahap 8: Riset v4 pertama, filter volatilitas ([v4-volatility-research.md](v4-volatility-research.md))
- Protokol di-commit **sebelum** hasil dilihat, dengan 7 varian:
  - pemilihan hanya dari 2020–2022
  - validasi di 2023–2024
  - 4 syarat lulus
- Hasil: varian terpilih (A2.5) turun dari +0.204R di 2020–2022 menjadi +0.041R di 2023–2024, sedangkan baseline +0.121R.
  Keempat syarat gagal, jadi ide ini **DITOLAK** dan ditandai `ditolak` di backlog.
- Strategi beku tidak berubah. Faktor volatil tetap dipantau oleh manajer risiko dalam mode bayangan selama forward test.

- **PR #7** di-merge.

### Tahap 9: Backlog riset tanpa ide ganda
- Peneliti sempat mengusulkan ulang ide yang sudah ditolak dengan judul berbeda, ditambah dua ide yang lemah atau terbalik arahnya.
- Backlog sekarang menolak ide yang mirip dengan ide yang sudah ada (perbandingan kata dasar).
  Prompt peneliti juga diperketat: selisih positif bukan alasan membuat filter, ide yang sudah ditolak tidak boleh diulang,
  dan peneliti harus terus terang bila tidak ada ide dengan bukti cukup.
- Sisa diagnosa di data development sudah habis, jadi ide berikutnya ditunggu dari hipotesis forward test.
- **PR #8** di-merge.

### Tahap 10: Pesan bot yang mudah dipahami dan harga live
- Semua balasan bot ditulis ulang dalam bahasa sehari-hari dengan jam WIB. Contohnya "SINYAL BELI — tunggu harga",
  langkah di MT5 (BUY STOP, SL, TP), dan label risiko 🟢 AMAN, 🟡 HATI-HATI, 🔴 BERISIKO.
  Bantuan `/help` dikelompokkan dan menjelaskan arti R. **PR #9** di-merge.
- Perbaikan bug yang ditemukan pengguna: saat pasar tutup, candle terakhir tidak pernah dianggap tutup,
  sehingga `/analisa` memakai harga lama (3638.638, padahal harga penutupan 3636.788).
  Sekarang candle dianggap tutup bila jam dinding sudah lewat, dan `/status` serta tim AI menampilkan harga bid live dari MT5. **PR #10** di-merge.

### Tahap 11: Eksekusi otomatis demo dan akses akun lain ([telegram-bot.md](telegram-bot.md))
- **Eksekusi otomatis** (`src/xau/executor.py`), supaya tidak ada sinyal yang terlewat selama forward test:
  - bot memasang BUY STOP dengan SL dan TP persis dari sinyal strategi beku
  - **lot dihitung ulang dari saldo setiap order**: risiko 1% saldo ÷ (jarak SL × 100 oz), dibulatkan ke 0,01 lot terdekat,
    dengan batas 2%. Lot ikut naik saat saldo naik (compounding) dan turun saat saldo turun
  - order dihapus saat sinyal batal atau kedaluwarsa (juga diberi waktu kedaluwarsa di broker);
    posisi ditutup saat batas waktu tahan habis (v3: 4 jam) atau jam tutup paksa intraday
  - harga terisi, harga keluar, slippage, dan R dicatat otomatis ke jurnal dari riwayat transaksi MT5
  - pengaman: hanya akun demo, saklar `AUTO_TRADE=1` dan tombol Algo Trading dinyalakan pengguna sendiri,
    satu order per strategi, magic number per strategi, dan `/auto off` atau `/stop` untuk menjeda
  - di data backtest (jarak SL median 3,7 USD/oz), saldo $1.000 menghasilkan risiko rata-rata 1,0% per trade
    (0,67–1,53%) tanpa sinyal yang dilewati
- **Akses akun lain lewat chat pribadi**:
  - akun yang belum terdaftar memicu notifikasi 👤 permintaan akses ke admin; admin membalas `/izinkan ID`
  - akun yang diizinkan hanya bisa `/status`, `/bias`, `/news`, dan `/analisa` (maksimal 1x per 10 menit),
    dan `/help` mereka hanya menampilkan perintah itu
  - balasan hanya masuk ke chat mereka sendiri; jurnal dan saldo tidak terlihat (sejak Tahap 13 mereka juga menerima notifikasi sinyal)
  - `/pengguna` menampilkan daftar akun, `/cabut ID` mencabut akses. Mode grup tersedia sebagai opsi
- Diuji dengan broker MT5 palsu dan pemeriksaan `order_check` di MT5 tanpa mengirim order. Pengguna sudah menyalakan
  `AUTO_TRADE=1` dan Algo Trading, dan akses akun teman sudah dicoba. **PR #11** di-merge. **PR #12** memperbarui dokumen ini.

### Tahap 12: Cek kesiapan, penjaga, dan saklar ON/OFF
- **Masalah yang ditemukan:** bot sempat mati pukul 22:20 WIB karena dihentikan dari luar (kode `0xC000013A`),
  dan Task Scheduler tidak menyalakannya lagi, sehingga `/auto` tidak dibalas.
- **Penjaga:** task "XAU Telegram Bot" diberi pemicu tambahan setiap 5 menit (sekarang setiap 1 menit, lihat di bawah), selain pemicu saat login.
  Pengaturan `IgnoreNew` mencegah dua bot berjalan bersamaan. Sudah diuji: bot dimatikan pukul 22:31:53 dan menyala lagi sendiri pukul 22:32:54.
- **Cek kesiapan** (`src/xau/health.py`): bot memeriksa perangkat sesuai urutan menyalakan, yaitu charger, MT5 terbuka,
  login akun demo, koneksi broker, Algo Trading, data harga baru (saat pasar buka), dan 9router. Hasilnya dikirim ke Telegram
  sebagai daftar ✅/❌ dengan langkah perbaikan bernomor:
  - saat bot menyala, misalnya setelah laptop dihidupkan (🔌)
  - saat ada yang mati atau pulih, setelah bertahan 2 kali cek (⚠️ / ✅)
  - setiap Senin pukul 05:00 WIB sebelum pasar buka (🌅)
  - kapan saja lewat `/cek`
  **PR #13** di-merge.
- **Saklar ON/OFF** (`scripts/bot_switch.ps1`): shortcut **Saklar Bot XAU** di desktop membuka jendela berisi status bot
  dan tombol ON/OFF. OFF mematikan bot beserta penjaganya, jadi bot tidak menyala sampai ON ditekan lagi.
  Cocok untuk saat laptop dipakai keperluan lain. **PR #14** di-merge, dan **PR #15** memperbarui dokumen ini.
- **Tombol ON sekalian membuka 9router:** kalau 9router belum berjalan, ON membukanya di jendela cmd yang diperkecil
  (tanpa membuka browser dan tanpa cek update), lalu menyalakan bot. MT5 dibuka sendiri oleh bot saat mengambil data pertama.
  Jendela saklar juga menampilkan status 9router. Tombol OFF hanya mematikan bot; 9router dan MT5 ditutup manual. **PR #16** di-merge,
  dan **PR #17** memperbarui dokumen ini.
- **Bot mati lagi setelah laptop dinyalakan (27 Des, 23:53 WIB):** bot dan peluncurnya berhenti bersamaan dengan kode `0xC000013A`
  beberapa detik setelah ON ditekan. Log MT5 menunjukkan MT5 tidak restart. Penyebab yang paling mungkin: jendela konsol yang
  muncul sekejap saat bot dinyalakan tertutup dengan tombol X, dan itu menghentikan semua program di dalam konsol tersebut.
  Perbaikannya:
  - bot dan peluncur mengabaikan Ctrl+C dan Ctrl+Break, dan mencatat penutupan konsol, logoff, atau shutdown di log
  - task sekarang menjalankan `scripts/run_bot_hidden.vbs`, yang membuka bot **tanpa jendela sama sekali sejak awal**, sehingga tidak
    ada yang bisa tertutup tanpa sengaja dan game layar penuh tidak terganggu; tombol OFF ikut menghentikan peluncur ini
  - penjaga dipercepat menjadi **setiap 1 menit**
  - hasil uji: OFF tidak menyisakan proses, ON berjalan tanpa jendela, Ctrl+C diabaikan, dan setelah dimatikan paksa bot menyala lagi dalam 32 detik
  **PR #18** di-merge, dan dokumentasinya menyusul di **PR #19**.
- Beban di laptop: bot sekitar 95 MB RAM, MT5 sekitar 40 MB, dan 9router sekitar 120 MB.

### Tahap 13: Pesan sebab-akibat dan sinyal untuk akun lain
- Pesan tim ditulis sebagai poin sebab → akibat dengan nilai sebelum dan sesudah, misalnya `Yield 10Y: 4.84% → 5.02% (naik 0.18) → XAU 🔴 bear`.
- Analis pasar dan makro sekarang **disusun oleh kode** (`src/xau/points.py`), karena AI sempat menulis "yield naik 5.02" padahal 5.02% adalah nilainya.
  Penulis jurnal, pelatih, dan peneliti tetap memakai AI dengan format poin yang diwajibkan.
- Kesimpulan makro mengutamakan real yield dan dolar, dan poin inflasi menyebut alasannya.
- Akun lain yang diizinkan menerima **notifikasi sinyal** (entry, SL, TP, batas batal, dan kabar batal) di chat pribadi mereka,
  tanpa lot, saldo, jurnal, atau laporan eksekusi. Bot tidak memasang order untuk mereka.

### Tahap 14: Riset v4 kedua, ikuti arah pasar ([v4-follow-trend-research.md](v4-follow-trend-research.md))
- Uji menambah SELL saat H4 dan H1 turun, dengan protokol yang di-commit sebelum hasil dilihat.
- Hasil: **tidak lulus**. SELL +0.062R pada slippage 0.10, tetapi −0.030R pada 0.20, dan drawdown gabungan 18.4R (hanya BELI 12.9R).
- SELL sekarang **dipantau sebagai simulasi**: pesan 👁 ke admin, catatan di `reports/sell_watch_signals.csv`, dan rekap lewat `/sell`.
  Tidak ada order SELL, dan jurnal forward test tidak tersentuh.
- **Bug serius diperbaiki sebelum trade pertama:** scan live gagal setiap kali hari itu sudah ada trade (`int("LONG")`), sehingga hasil tidak akan
  tercatat dan batas waktu 4 jam tidak dijalankan. Tes `tests/test_live_scan.py` menjaganya.
- Hanya BELI memang bisa sepi lama: 46% minggu tanpa trade, dengan jeda terlama 113 hari di 2020–2024.

### Tahap 15: Riset v4 ketiga, batas harian ([v4-circuit-breaker-research.md](v4-circuit-breaker-research.md))
- Uji batas rugi harian 2,5% dalam 3 peluru, dan berhenti saat untung hari itu mencapai 3R, di atas aturan v3.
- Hasil 2020–2024: **tidak lulus**. Return turun dari 96,5% ke 86,0%, drawdown hanya turun dari 10,6% ke 10,1%; hari terburuk membaik dari −3,39% ke −2,58%.
- Holdout 2025+ belum dibuka. Membukanya perlu persetujuan khusus pengguna karena hanya bisa sekali.

### Tahap 16: Riset v4 keempat, liquidity sweep dan FVG ([v4-sweep-fvg-research.md](v4-sweep-fvg-research.md))
- Keduanya **tidak lulus** dan merugi di 2020–2024: sweep −0,044R (196 trade), FVG −0,070R (177 trade), pada slippage 0,10.
- Dokumen itu juga memuat peringkat semua strategi. Return tertinggi: v3 BELI + SELL (+179%), tetapi jatuh ke +27% pada slippage 0,20. v3 tetap yang paling tahan.

### Tahap 17: Riset v4 kelima, trend following dua arah di H4 ([v4-trend-h4-research.md](v4-trend-h4-research.md))
- Breakout gaya Turtle untuk BUY dan SELL: **tidak lulus**. Return −1,0% (20/10) dan +2,3% (55/20) dengan drawdown 28,6% dan 23,0%.
- BUY untung tetapi SELL rugi di kedua varian. Swap XAUUSDm di akun demo tercatat 0 pada 28 Des 2026.

### Tahap 18: Seluruh rangkaian sinyal untuk akun lain
- Sinyal BELI: akun yang diizinkan kini juga menerima kabar terpicu dan hasil akhirnya (R). Sebelumnya hanya sinyal baru dan kabar batal.
- Akun yang diizinkan kini menerima pantauan SELL berlabel **SIMULASI**: sinyal, terpicu, batal, dan hasil. Sebelumnya hanya admin.
- Sinyal yang terpicu saat simulasi lain masih berjalan ditandai "tidak dihitung", karena simulasi hanya memegang satu posisi.
- Tetap tanpa order SELL. Strategi beku, jurnal, dan hitungan 30 trade tidak berubah.

## Susunan tim agent

| Agent | Jenis | Tugas |
|---|---|---|
| 📊 Analis pasar | Aturan (tanpa AI) | Tren, volatilitas, dan jarak harga ke zona |
| 📰 Analis news & makro | Aturan (tanpa AI) | Yield, real yield, dolar, dan jadwal rilis |
| 📓 Penulis jurnal | AI | Evaluasi setiap trade dan hipotesisnya |
| 🏋 Pelatih mingguan | AI | Rekap dan evaluasi proses setiap Sabtu |
| 🔬 Peneliti | AI | Ide v4 untuk diuji di data development |
| 🛡 Manajer risiko | Aturan (tanpa AI) | Verdict SETUJU, RAGU, atau TOLAK dalam mode bayangan |
| 🤖 Eksekutor | Aturan (tanpa AI) | Memasang, membatalkan, dan menutup order di akun demo, lalu mencatat hasilnya |
| 🔌 Penjaga kesiapan | Aturan (tanpa AI) | Memeriksa laptop, MT5, Algo Trading, data, dan 9router, lalu mengirim langkah perbaikan |

Inti sistem, yaitu strategi dan sinyal, tetap murni kode. Agent AI memakai combo 9router
`analist-stabil` dan hanya memberi informasi. Eksekutor tidak memakai AI: ia hanya menjalankan sinyal strategi beku apa adanya.

## Perubahan dari awal sampai sekarang

| Aspek | Awal | Sekarang |
|---|---|---|
| Strategi | Scanner SnR dan backtest | v3 dan intraday **dibekukan** dengan kriteria lulus yang jelas |
| Data | CSV manual | Update otomatis dari MT5, hanya candle yang sudah tutup |
| News | Belum ada | Jadwal CPI, NFP, FOMC, PCE, GDP, PPI, dan lainnya, plus data makro FRED |
| Eksekusi | Hanya backtest | Bot Telegram live 24/7 yang memasang order sendiri di akun demo, dengan jurnal otomatis dari MT5 |
| Ukuran lot | Tetap di simulasi | Dihitung dari saldo setiap order (risiko 1%), sehingga hasilnya compounding |
| Akses | Hanya pemilik | Pemilik (admin) dan akun lain yang diizinkan, dengan perintah terbatas dan notifikasi sinyal |
| Keandalan | Dijalankan manual | Menyala saat login tanpa jendela, kebal Ctrl+C, penjaga 1 menit, cek kesiapan lewat Telegram, dan saklar ON/OFF di desktop |
| Analisa | Angka mentah | Poin sebab-akibat: 2 analis dari kode, 3 agent AI dengan validasi angka |
| Risiko | Hanya SL dan TP | Manajer risiko bayangan yang dievaluasi terhadap hasil nyata |
| Riset | Manual | Pelatih mingguan dan peneliti dengan backlog riset v4 |
| Pesan bot | Teknis | Bahasa sehari-hari dengan jam WIB dan harga live MT5 |
| Kode | Sekitar 20 commit riset | 19 PR di-merge (+7.344 / −212 baris), 75 tes lulus |

## File penting
- `frozen_strategies.yaml`: definisi strategi beku dan kriteria forward test.
- `scripts/telegram_bot.py`, `scripts/run_bot.ps1`, `scripts/run_bot_hidden.vbs`: bot, launcher-nya, dan peluncur tanpa jendela yang dipakai Task Scheduler.
- `scripts/bot_switch.ps1`: jendela saklar ON/OFF (shortcut **Saklar Bot XAU** di desktop).
- `src/xau/health.py`: cek kesiapan perangkat.
- `src/xau/journal.py`, `src/xau/analysts.py`, `src/xau/risk.py`, `src/xau/coach.py`, `src/xau/macro_context.py`, `src/xau/llm.py`: modul inti bot.
- `src/xau/executor.py`: eksekusi otomatis demo dan perhitungan lot.
- `scripts/research_v4_volatility.py`: riset v4 filter volatilitas.
- `scripts/eval_risk_shadow.py`: uji faktor risiko di data development.
- Laporan lokal yang tidak ikut di-commit, ada di `reports/`:
  - `forward_test_journal.csv`
  - `forward_test_signals.csv`
  - `risk_shadow.csv`
  - `agent_journal.jsonl`
  - `research_backlog.jsonl`
  - `telegram_bot.log`

## Aturan yang tetap berlaku
- Strategi beku **tidak diubah** selama forward test berjalan.
- Sinyal TOLAK tetap diambil supaya hasil uji jujur.
- Holdout 2025 ke atas tetap disegel.
- Kredensial (`.env`), data, dan `reports/` tidak pernah di-commit.
- Eksekusi otomatis hanya untuk akun demo. Saklar `AUTO_TRADE` dan tombol Algo Trading hanya dinyalakan oleh pengguna sendiri.

## Langkah selanjutnya
1. **Minggu 1–2 (mulai 28 Des):**
   - jalankan forward test
   - bot memasang dan mencatat order sendiri; `/fill`, `/exit`, dan `/skip` hanya dipakai bila eksekusi otomatis dijeda
   - tekan **ON** di Saklar Bot XAU (9router dan MT5 ikut terbuka), lalu ikuti daftar cek di Telegram sampai semuanya ✅ (charger, MT5 login demo, Algo Trading hijau, 9router)
   - cek `/auto` sesekali untuk melihat saldo dan order aktif
   - baca rekap pelatih setiap Sabtu, dan periksa `/rekap` serta `/risiko`
2. **Setelah sekitar 2 minggu:**
   - evaluasi kualitas operasional: order yang gagal atau terlewat, slippage nyata, gangguan MT5 atau 9router
   - perbaiki bug infrastruktur saja, tanpa mengubah strategi
3. **Setelah sekitar 4 minggu (riset v4):**
   - pilih 1–2 ide terkuat dari backlog peneliti (`/riset daftar`)
   - uji hanya di data development 2020–2024, dengan koreksi untuk banyaknya ide yang diuji
   - ide yang lolos dibekukan sebagai kandidat v4, tetapi tidak menggantikan strategi yang sedang diuji
4. **Minggu ke-12 atau setelah 60 trade:**
   - nilai forward test dengan kriteria beku
   - jika lulus, buka holdout satu kali
   - setelah itu baru putuskan langkah lanjut: akun demo yang lebih besar atau v4
