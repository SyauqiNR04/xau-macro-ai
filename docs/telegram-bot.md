# Bot Telegram (forward test demo)

Bot ini memberi tahu sinyal dari strategi **beku** (`frozen_strategies.yaml`): v3 sebagai strategi utama, intraday sebagai pembanding.
Aturannya sama persis dengan backtest, karena bot memanggil `scripts/frozen_live_signal.py:run_scan`.
Bot hanya membuka order di **akun demo**, dan hanya bila pengguna sendiri menyalakan [eksekusi otomatis](#eksekusi-otomatis-khusus-akun-demo).
Bila eksekusi otomatis mati atau dijeda, entry dilakukan manual. Ini bukan saran finansial.

## Alur tiap candle M5 (dijalankan 20 detik setelah candle tutup)
1. `src/xau/mt5_feed.py` menambahkan candle yang **sudah tutup** ke `data/raw/xauusdm_{m5,m15,h1,h4}.csv`.
   Baris terakhir yang mungkin tersimpan saat candle masih berjalan diganti dengan versi yang sudah tutup.
   Bila MT5 tertutup atau belum login, bot mengirim peringatan lalu tetap memindai data yang ada.
2. Bot memindai setup dalam 24 jam terakhir untuk kedua strategi.
3. Notifikasi dikirim untuk:
   - setup baru yang **MENUNGGU TRIGGER**, lengkap dengan BUY STOP, SL, TP dan batas batal
   - perubahan status: TERPICU, BATAL, KEDALUWARSA, DIBLOKIR
   - posisi tertutup (TP/SL/TIME/EOD) beserta hasil R menurut simulasi

   Setup yang **TERSARING** (misalnya SHORT atau di luar sesi) hanya dicatat ke log, tidak dikirim.
4. Semua event dicatat ke `reports/forward_test_signals.csv`.
5. Ringkasan harian (bias, news, peringatan) dikirim sekali sehari pukul 06:00 UTC (`--daily-hour-utc`).

Admin bisa memakai semua perintah di chat utama (`TELEGRAM_CHAT_ID`); daftar lengkapnya ada di `/help`. Akun lain yang diizinkan hanya bisa memakai
`/status`, `/bias`, `/news`, `/analisa`, dan `/help` (lihat [Akun lain lewat chat pribadi](#akun-lain-lewat-chat-pribadi-disarankan)).

## Jurnal forward test (fill nyata dari akun demo)
Saat eksekusi otomatis aktif, jurnal terisi sendiri dari riwayat MT5. `/fill`, `/exit`, dan `/skip` hanya diperlukan untuk entry manual.
Setiap notifikasi setup MENUNGGU/TERPICU membawa ID, misalnya **#3**:

| Perintah | Arti |
|---|---|
| `/fill 3585.6 3` | entry di demo pada 3585.6 untuk sinyal #3 (ID boleh dihilangkan bila hanya satu sinyal terbuka). Opsional spread: `/fill 3585.6 3 0.20` |
| `/exit 3596.1 tp 3` | posisi #3 ditutup di 3596.1 karena TP (`sl`, `tp`, `time`, `manual`) |
| `/skip 3 sedang sibuk` | sinyal #3 tidak diambil |
| `/jurnal` | 8 catatan terakhir |
| `/rekap` | expectancy, drawdown, median slippage, jumlah trade dan durasi dibanding kriteria lulus |

Slippage dihitung terhadap harga rencana (positif = lebih buruk): entry terhadap harga trigger, exit SL/TP terhadap level SL/TP.
R nyata = (exit − fill) × arah ÷ risiko rencana. Data tersimpan di `reports/forward_test_journal.csv`.
`/rekap` juga menampilkan hasil simulasi bot pada periode yang sama sebagai pembanding.

## Tim analis AI (tahap 2a) — hanya informatif
Setiap notifikasi setup dan ringkasan harian mendapat **balasan susulan** berupa poin sebab → akibat, misalnya
`Yield 10Y: 4.84% → 5.02% (naik 0.18) → XAU 🔴 bear`. Analis pasar dan makro **disusun oleh kode** (`src/xau/points.py`), tanpa AI dan tanpa token.
Penulis jurnal, pelatih, dan peneliti tetap memakai AI dengan format poin yang sama:

| Anggota | Isi | Sumber fakta |
|---|---|---|
| 📊 Analis pasar | tren H4/H1/M15, posisi harga vs zona, volatilitas | CSV MT5 (`macro_context.market_facts`) |
| 📰 Analis news & makro | rilis ekonomi 48 jam ke depan dan arti yield/real yield/dolar untuk emas | FRED (DGS10, DFII10, T10YIE, DTWEXBGS), kalender CPI, FOMC, rilis FRED, klaim mingguan |
| 📓 Penulis jurnal | evaluasi setiap trade tutup (demo via `/exit`, juga simulasi bot) dengan satu hipotesis yang bisa diuji | snapshot konteks saat sinyal + hasil |

Perintah: `/analisa` (analisa sekarang), `/pelajaran` (5 evaluasi terakhir).

Aturan keselamatan:
- Kesimpulan makro hanya memakai real yield dan dolar. Yield 10Y ≈ real yield + ekspektasi inflasi, jadi menghitung semuanya
  berarti menghitung hal yang sama dua kali. Inflasi naik mendukung emas hanya bila suku bunga tidak naik lebih cepat.
- Sebab-akibat makro adalah kecenderungan umum, bukan kepastian, dan tidak mengubah sinyal.
- Semua angka dihitung oleh kode; model hanya merangkai kalimat. Kalimat yang memuat angka di luar fakta **dibuang otomatis**
  (`llm.drop_unverified_sentences`), dan jumlahnya ditampilkan.
- Prompt melarang saran beli/jual/entry/exit atau mengubah SL/TP. Tim tidak bisa mengubah sinyal.
- Catatan tim disimpan di `reports/agent_journal.jsonl` sebagai bahan pelatih mingguan (tahap 2c).
  Hipotesis hanya bahan riset; aturan berubah hanya lewat backtest dan versi beku baru.

Konfigurasi `.env` (endpoint kompatibel OpenAI, default 9router):
```
LLM_BASE_URL=http://localhost:20128/v1   # default 9router; Ollama: http://localhost:11434/v1
LLM_MODEL=analist-stabil                 # nama model/combo yang dipakai (default di kode: analist)
LLM_API_KEY=...                          # disimpan sendiri, tidak di-commit
LLM_MAX_CALLS_DAY=60                     # batas panggilan per hari
LLM_ENABLED=1                            # 0 = matikan tim
```
Uji tanpa mengirim ke Telegram: `python .\scripts\telegram_bot.py --once --dry-run --no-mt5 --team-test`.
9router dan model di combo `analist-stabil` bisa berganti-ganti; nama model yang menjawab ditampilkan di setiap tulisan AI.

## Menyala otomatis (Task Scheduler)
Task **XAU Telegram Bot** menjalankan `scripts/run_bot_hidden.vbs` saat Anda login ke Windows dan setiap 1 menit sebagai penjaga.
Peluncur ini membuka `scripts/run_bot.ps1` tanpa jendela, dan skrip itu menyalakan ulang bot 60 detik setelah berhenti atau crash.
Log ada di `reports/telegram_bot.log`. Hanya satu bot yang bisa berjalan (`reports/telegram_bot.lock`), jadi jangan jalankan `telegram_bot.py` manual saat task aktif.

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\bot_switch.ps1 -Status    # cek status
powershell -ExecutionPolicy Bypass -File .\scripts\bot_switch.ps1 -Off       # matikan bot beserta penjaganya
powershell -ExecutionPolicy Bypass -File .\scripts\bot_switch.ps1 -On        # nyalakan lagi
```
Cara termudah adalah [saklar di desktop](#saklar-onoff-di-desktop). Jangan hanya memakai `Stop-ScheduledTask`: penjaga akan menyalakan task lagi dalam 1 menit,
dan proses python bot bisa tetap hidup.
Komputer tidak boleh tidur (sleep) selama jam pasar, dan MT5 harus tetap login.

## Setup
1. Di Telegram, buka **@BotFather**, kirim `/newbot`, lalu salin token ke `.env` sebagai `TELEGRAM_BOT_TOKEN=...`.
2. Kirim pesan apa saja ke bot Anda, lalu jalankan:
   ```powershell
   .\.venv\Scripts\python .\scripts\telegram_bot.py --get-chat-id
   ```
   Salin angkanya ke `.env` sebagai `TELEGRAM_CHAT_ID=...`.
3. Buka MT5 dan login sendiri ke akun demo, lalu jalankan:
   ```powershell
   .\.venv\Scripts\python .\scripts\telegram_bot.py
   ```
   Biarkan jendelanya terbuka. Tekan Ctrl+C untuk berhenti. Komputer harus tetap menyala dan MT5 tetap login.

Uji tanpa Telegram: `--once --dry-run` (pesan dicetak ke konsol). Tambahkan `--no-mt5` untuk melewati update data.

## Catatan forward test
- Hasil R di notifikasi adalah **simulasi** dengan slippage 0.10. Slippage sebenarnya diukur dari harga fill dan exit nyata
  di akun demo, yang dicatat di jurnal. Kriteria lulus ada di `frozen_strategies.yaml` (`forward_test`).
- Filter news hanya memakai CPI, NFP (estimasi) dan FOMC, sama seperti backtest. News lain belum dipakai.
- Saat pertama kali menyala, bot hanya mengirim setup yang sedang MENUNGGU, supaya chat tidak dibanjiri setup lama.

## Manajer risiko — tahap 2b (mode bayangan)

Setiap setup baru diberi penilaian **🟢 SETUJU / 🟡 RAGU / 🔴 TOLAK** dari faktor deterministik
(`src/xau/risk.py`). Penilaian **hanya dicatat** ke `reports/risk_shadow.csv` dan ditampilkan di bawah
pesan sinyal; tidak memblokir sinyal dan tidak mengubah strategi beku. Tetap ambil sinyal sesuai aturan
beku, karena melewati sinyal TOLAK akan membuat forward test tidak jujur.

| Faktor | Ambang | Bobot |
|---|---|---|
| Rugi hari ini (strategi itu) | ≤ −1R (≤ −2R berat) | ringan / berat |
| Kalah beruntun | ≥ 3 | ringan |
| Volatil | rentang hari ≥ 2× ATR H4 atau ATR H1 ≥ 1.8× median 20 hari | ringan |
| Spread lebar | ≥ 2× median 20 hari | ringan |
| Rilis berdampak tinggi selama masa tahan | CPI/NFP/PCE/GDP/FOMC | ringan |
| Real yield 10Y naik > 0.10 dan dolar naik > 0.5% (5 observasi), sinyal LONG | — | ringan |
| Posisi bisa tertahan melewati Jumat 20:00 UTC | — | ringan |
| Ada posisi demo terbuka | ≥ 1 | ringan |
| Drawdown forward test | ≥ 10R | berat |

Verdict: TOLAK jika ada faktor berat atau ≥ 2 faktor ringan, RAGU jika 1 faktor ringan, selain itu SETUJU.
`/risiko` membandingkan verdict dengan R nyata dari `/exit`.

Uji di trade development 2020–2024 (`python .\scripts\eval_risk_shadow.py`, hasil di
`reports/risk_shadow_dev_summary.csv`): pada v3, trade bertanda *volatil* rata-rata −0.19R lebih buruk
(CI 90% −0.35 s/d −0.04), sedangkan SETUJU vs sisanya +0.15R (CI −0.02 s/d +0.32). Pada intraday tidak
ada perbedaan yang jelas. Karena banyak faktor diuji sekaligus, ini hanya petunjuk. Faktor baru boleh
menjadi filter lewat versi beku baru dan forward test sendiri, bukan di tengah forward test ini.

## Pelatih mingguan & peneliti — tahap 2c

Dua agent AI tambahan (`src/xau/coach.py` untuk fakta, peran di `src/xau/analysts.py`). Keduanya hanya
memberi informasi dan tidak mengubah strategi beku.

- **🏋 Pelatih mingguan**: setiap **Sabtu** setelah jam ringkasan harian (default 06:00 UTC), bot mengirim
  rekap 7 hari yang dihitung kode:
  - sinyal yang diambil, dilewati, tidak terpicu, dan **belum dicatat**
  - hasil nyata dibanding simulasi bot, serta slippage
  - verdict manajer risiko
  - progres kriteria forward test
  - hipotesis dari penulis jurnal

  Setelah itu pelatih menulis evaluasi dan satu fokus perbaikan proses. Rekap bisa diminta kapan saja dengan `/mingguan`.
- **🔬 Peneliti**: setelah rekap Sabtu, atau saat diminta lewat `/riset`, peneliti mengubah hipotesis dan
  diagnostik development (`reports/risk_shadow_dev_summary.csv`) menjadi maksimal 3 ide v4 beserta cara
  mengujinya. Ide baru disimpan ke `reports/research_backlog.jsonl` berstatus `usulan`. Untuk melihat
  backlog, pakai `/riset daftar`.

Ide di backlog **hanya boleh diuji di data development 2020–2024**. Ide yang terbukti dibekukan sebagai
versi baru dan diuji forward tersendiri. Holdout tetap disegel. Catatan pelatih dan peneliti disimpan di
`reports/agent_journal.jsonl` (tipe `weekly` dan `research`).

Uji tanpa mengirim pesan ke Telegram:

```powershell
.\.venv\Scripts\python .\scripts\telegram_bot.py --once --dry-run --no-mt5 --weekly-test
```

Mode `--dry-run` menulis ke file `*.dryrun.*` tersendiri, jadi jurnal dan backlog asli tidak tersentuh.

## Pantauan SELL (simulasi, tanpa order)

Strategi beku hanya BELI, sehingga bot diam saat tren turun. Pantauan ini menunjukkan apa yang terjadi bila aturan v3 dicerminkan:
H4 dan H1 turun, harga ditolak di resistance, lalu SELL STOP.

- Pesan 👁 SIMULASI · PANTAUAN SELL dikirim ke admin dan akun yang diizinkan, lengkap dengan kabar terpicu, batal, dan hasilnya.
  Akun lain hanya menerima kabar lanjutan untuk sinyal yang pernah dikirim ke mereka. `/sell` tetap khusus admin.
- Hanya satu simulasi berjalan dalam satu waktu. Sinyal yang terpicu saat simulasi lain masih berjalan ditandai "tidak dihitung".
- **Tidak ada order yang dipasang.** Hasilnya tidak masuk jurnal, `/rekap`, atau kriteria forward test.
- Catatan disimpan di `reports/sell_watch_signals.csv`; `/sell` menampilkan rekapnya.
- Latar belakang: SELL tidak lulus uji 2020–2024 ([v4-follow-trend-research.md](v4-follow-trend-research.md)).

## Eksekusi otomatis (khusus akun demo)

Agar tidak ada sinyal yang terlewat selama forward test, bot dapat memasang order sendiri di MT5 **demo**.
Defaultnya mati, dan baru aktif bila pengguna sendiri mengisi `AUTO_TRADE=1` di `.env` lalu menyalakan tombol **Algo Trading** di MT5.

| Bagian | Aturan |
|---|---|
| Order | BUY STOP di harga trigger sinyal; SL dan TP persis dari strategi beku (TP 1,5R) |
| Ukuran lot | `risiko% × saldo ÷ (jarak SL per oz × 100 oz)`, dibulatkan ke 0,01 terdekat, dihitung ulang setiap order. Lot ikut naik saat saldo naik (compounding) dan turun saat saldo turun |
| Batas risiko | Lot minimum 0,01 hanya dipakai bila risikonya ≤ `AUTO_MAX_RISK_PCT` (default 2%); kalau lebih, sinyal dilewati dan dicatat |
| Batal | Order dihapus saat sinyal batal, kedaluwarsa, atau diblokir aturan harian; order juga diberi waktu kedaluwarsa di broker |
| Tutup waktu | Posisi ditutup saat batas waktu tahan habis (v3: 4 jam) atau jam tutup paksa intraday |
| Jurnal | Fill, exit, slippage, dan R dicatat otomatis dari riwayat transaksi MT5 (`/fill` dan `/exit` tidak perlu) |
| Pengaman | Menolak akun real; satu order/posisi per strategi; magic number per strategi (posisi manual tidak disentuh); `/auto off` atau `/stop` untuk menjeda |

Di data backtest 2020–2024 (jarak SL median 3,7 USD/oz), saldo $1.000 dengan risiko 1% menghasilkan risiko nyata rata-rata 1,0% (0,67–1,53%) per trade, tanpa sinyal yang dilewati.

Perintah: `/auto` (status, saldo, contoh lot), `/auto off`, `/auto on`, `/stop`.

Bot hanya bisa mengakses **satu akun MT5**: akun yang sedang login di terminal MT5 laptop ini.
Sinyal dan laporan dikirim ke satu chat utama (`TELEGRAM_CHAT_ID`), yang bisa berupa chat pribadi atau grup.

## Akun lain lewat chat pribadi (disarankan)

Chat admin tetap pribadi. Akun lain bisa mengirim pesan langsung ke bot dan hanya melihat balasan untuk dirinya sendiri.
Mereka menerima seluruh rangkaian sinyal (baru, terpicu, batal, hasil), tetapi tidak pernah melihat isi chat admin, jurnal, saldo, lot, atau laporan eksekusi.
`/status` juga menampilkan sinyal yang menunggu dan posisi terbuka menurut hitungan bot.

1. Akun lain mengirim pesan apa saja ke bot. Bot menjawab "belum diizinkan" dan mengirim permintaan akses ke admin, berisi ID akun tersebut.
2. Admin membalas `/izinkan ID`. Akun itu lalu bisa memakai `/status`, `/bias`, `/news`, dan `/analisa` (paling sering 1x per 10 menit, dihitung untuk semua akun lain bersama), plus `/help` versi singkat.
3. Setiap sinyal baru (dari kedua strategi) otomatis dikirim ke chat pribadi mereka: harga entry, SL, TP, dan batas batal. Mereka juga diberi tahu saat sinyal itu terpicu, batal, kedaluwarsa, atau diblokir, dan saat hasilnya keluar (dalam R, menurut hitungan bot).
   Pantauan SELL juga dikirim, dengan label **SIMULASI** karena bot sendiri tidak memasang order SELL.
   Bot tidak memasang order untuk mereka; memasang atau tidak adalah keputusan mereka sendiri.
4. `/pengguna` menampilkan daftar akun yang diizinkan; `/cabut ID` mencabut akses.

Izin bisa juga ditulis tetap di `.env`: `TELEGRAM_VIEWER_IDS=ID1,ID2`. Isi `*` untuk mengizinkan siapa saja (tidak disarankan; notifikasi sinyal tetap hanya dikirim ke ID yang terdaftar).

## Grup Telegram (opsional)

Sinyal, hasil trade, dan laporan eksekusi otomatis dikirim ke grup. Hak aksesnya:

| Siapa | Perintah |
|---|---|
| Admin (`TELEGRAM_ADMIN_IDS`) | Semua perintah |
| Anggota lain | `/status`, `/bias`, `/news`, `/analisa` (paling sering 1x per 10 menit), `/help` versi singkat |

Cara memindahkan bot ke grup:
1. Buat grup di Telegram, lalu tambahkan bot sebagai anggota.
2. Kirim `/status` di grup. Bot belum menjawab, tetapi ID grup (angka negatif) tercatat di `reports/telegram_bot.log` dengan awalan `[grup]`.
3. Isi `TELEGRAM_CHAT_ID` di `.env` dengan ID grup itu. `TELEGRAM_ADMIN_IDS` berisi ID akun Telegram Anda.
4. Restart bot.

Kalau grup berubah menjadi supergroup, ID-nya berganti. Log akan mencatat ID baru dengan awalan `[grup]`.
Setelah pindah ke grup, chat pribadi dengan bot tidak dilayani lagi. Pesan eksekusi otomatis (lot, risiko dalam USD, saldo) ikut terlihat oleh semua anggota grup.

## Cek kesiapan dan penjaga

Bot memeriksa perangkat secara berurutan dan mengirim langkah yang perlu dilakukan lewat Telegram:

1. Laptop tersambung ke charger
2. MT5 terbuka
3. MT5 login ke akun demo, dan akun itu memang demo
4. MT5 tersambung ke server broker
5. Tombol Algo Trading menyala (dicek bila `AUTO_TRADE=1`)
6. Data harga baru masuk (dicek hanya saat pasar buka)
7. 9router berjalan (dicek bila tim AI aktif)

Kapan pesan dikirim:
- saat bot menyala, misalnya setelah laptop dihidupkan (🔌)
- saat ada yang mati atau kembali normal, setelah kondisinya bertahan 2 kali cek berturut-turut, agar gangguan sesaat tidak memicu pesan (⚠️ / ✅)
- setiap Senin pukul 05:00 WIB (Minggu 22:00 UTC), sebelum pasar buka (🌅)
- kapan saja lewat `/cek`

Bot tidak bisa mengirim pesan bila laptop mati, tidur, atau tidak tersambung internet.

**Kebal Ctrl+C:** bot dan peluncurnya (`run_bot.ps1`) pernah berhenti bersamaan karena menerima sinyal Ctrl+C dari luar
(kode `0xC000013A`). Sekarang keduanya mengabaikan Ctrl+C dan Ctrl+Break. Penutupan konsol, logoff, dan shutdown Windows tetap
menghentikan bot, tetapi dicatat di log sebagai `sinyal dari Windows: ...` supaya penyebabnya terlihat.

**Penjaga:** task "XAU Telegram Bot" di Task Scheduler punya pemicu tambahan **setiap 1 menit**, selain pemicu saat login.
Pengaturan `IgnoreNew` mencegah dua bot berjalan bersamaan. Bila bot mati, pemicu berikutnya menyalakannya lagi dalam paling lama 1 menit
(teruji: 32 detik).

**Tanpa jendela:** task menjalankan `wscript.exe "<repo>\scripts\run_bot_hidden.vbs"`, yang membuka `run_bot.ps1` dalam keadaan
tersembunyi sejak awal dan menunggu sampai selesai. Tidak ada jendela konsol yang muncul, jadi tidak ada yang bisa tertutup tanpa
sengaja (menutup jendela konsol bot dengan X menghentikan bot dengan kode `0xC000013A`), dan game layar penuh tidak terganggu.
Untuk kembali ke cara lama, ganti action task menjadi
`powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "<repo>\scripts\run_bot.ps1"`.

## Saklar ON/OFF di desktop

Shortcut **Saklar Bot XAU** di desktop membuka jendela kecil berisi status bot dan dua tombol:
- **ON**: membuka 9router kalau belum berjalan (di jendela cmd yang diperkecil; tutup jendela itu untuk mematikannya), mengaktifkan task "XAU Telegram Bot" beserta penjaga 1 menit, lalu menjalankan bot. Bot langsung mengirim cek kesiapan ke Telegram. MT5 dibuka sendiri oleh bot saat mengambil data pertama.
- **OFF**: menonaktifkan task, sehingga penjaga ikut berhenti dan bot tidak menyala saat login, lalu menghentikan bot.

Pakai OFF saat laptop dinyalakan untuk keperluan lain. Skripnya `scripts/bot_switch.ps1`, yang juga bisa dijalankan dengan `-On`, `-Off`, atau `-Status`.
Untuk membuat ulang shortcut, buat shortcut ke:
`powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "<repo>\scripts\bot_switch.ps1"`.
