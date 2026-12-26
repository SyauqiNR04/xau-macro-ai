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

## Jurnal forward test (fill nyata dari akun demo)
Setiap notifikasi setup MENUNGGU/TERPICU membawa ID, misalnya **#3**. Catat eksekusi nyata Anda:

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

## Menyala otomatis (Task Scheduler)
Task **XAU Telegram Bot** menjalankan `scripts/run_bot.ps1` saat Anda login ke Windows. Skrip ini menyalakan ulang bot
60 detik setelah berhenti atau crash. Log ada di `reports/telegram_bot.log`. Hanya satu bot yang bisa berjalan
(`reports/telegram_bot.lock`), jadi jangan jalankan `telegram_bot.py` manual saat task aktif.

```powershell
Get-ScheduledTask -TaskName "XAU Telegram Bot"            # cek status
Stop-ScheduledTask -TaskName "XAU Telegram Bot"           # hentikan sementara
Start-ScheduledTask -TaskName "XAU Telegram Bot"          # nyalakan lagi
Unregister-ScheduledTask -TaskName "XAU Telegram Bot"     # hapus task
```
Bila menghentikan task, proses python bot bisa tetap hidup; hentikan juga lewat Task Manager (python.exe dengan `telegram_bot.py`).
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
- Hasil R di notifikasi adalah **simulasi** dengan slippage 0.10. Catat harga fill dan exit nyata dari akun demo
  untuk mengukur slippage sebenarnya. Kriteria lulus ada di `frozen_strategies.yaml` (`forward_test`).
- Filter news hanya memakai CPI, NFP (estimasi) dan FOMC, sama seperti backtest. News lain belum dipakai.
- Saat pertama kali menyala, bot hanya mengirim setup yang sedang MENUNGGU, supaya chat tidak dibanjiri setup lama.
