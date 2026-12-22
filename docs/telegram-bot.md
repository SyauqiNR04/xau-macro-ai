# Bot Telegram tahap 1 (forward test demo)

Bot ini memberi tahu sinyal dari strategi **beku** (`frozen_strategies.yaml`): v3 sebagai strategi utama, intraday sebagai pembanding.
Aturannya sama persis dengan backtest, karena bot memanggil `scripts/frozen_live_signal.py:run_scan`.
**Bot tidak membuka order.** Entry dilakukan manual di akun demo. Ini bukan saran finansial.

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

Perintah bot (hanya dilayani dari `TELEGRAM_CHAT_ID`): `/status`, `/bias`, `/news`, `/help`.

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
- Hasil R di notifikasi adalah **simulasi** dengan slippage 0.10. Catat harga fill dan exit nyata dari akun demo
  untuk mengukur slippage sebenarnya. Kriteria lulus ada di `frozen_strategies.yaml` (`forward_test`).
- Filter news hanya memakai CPI, NFP (estimasi) dan FOMC, sama seperti backtest. News lain belum dipakai.
- Saat pertama kali menyala, bot hanya mengirim setup yang sedang MENUNGGU, supaya chat tidak dibanjiri setup lama.
