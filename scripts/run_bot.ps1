# Menjalankan bot Telegram terus-menerus dan menyalakan ulang bila berhenti/crash.
# Dipanggil oleh Task Scheduler saat login (lihat docs/telegram-bot.md). Log: reports\telegram_bot.log
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"
$bot = Join-Path $root "scripts\telegram_bot.py"
$log = Join-Path $root "reports\telegram_bot.log"
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUNBUFFERED = "1"
# Kebal sinyal Ctrl+C dari luar (pernah membuat bot dan peluncur ini berhenti bersamaan, kode 0xC000013A)
$env:XAU_IGNORE_CTRL_C = "1"
try { [Console]::TreatControlCAsInput = $true } catch {}
Set-Location $root
while ($true) {
    if ((Test-Path $log) -and ((Get-Item $log).Length -gt 5MB)) {
        Move-Item -Force $log "$log.1"
    }
    Add-Content -Path $log -Encoding utf8 -Value "=== $(Get-Date -Format o) start ==="
    # lewat cmd agar log tetap UTF-8 (redirect PowerShell 5.1 menulis UTF-16)
    cmd /c "`"$python`" `"$bot`" >> `"$log`" 2>&1"
    $code = $LASTEXITCODE
    Add-Content -Path $log -Encoding utf8 -Value "=== $(Get-Date -Format o) berhenti (exit $code), mulai lagi 60 detik ==="
    Start-Sleep -Seconds 60
}
