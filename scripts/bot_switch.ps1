# Saklar bot XAU: satu jendela kecil dengan status dan tombol ON / OFF.
# Dibuka lewat shortcut "Saklar Bot XAU" di desktop (lihat docs/telegram-bot.md).
#   ON  = buka 9router bila belum jalan (jendela diperkecil), aktifkan task "XAU Telegram Bot"
#         (termasuk penjaga 5 menit) lalu jalankan bot
#   OFF = nonaktifkan task (penjaga ikut berhenti) lalu hentikan bot
param([switch]$On, [switch]$Off, [switch]$Status)
$TaskName = 'XAU Telegram Bot'

function Get-BotProcess {
    Get-CimInstance Win32_Process | Where-Object {
        $_.ProcessId -ne $PID -and $_.CommandLine -match 'scripts\\telegram_bot\.py|scripts\\run_bot\.ps1|scripts\\run_bot_hidden\.vbs'
    }
}

function Get-BotState {
    $t = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if (-not $t) { return @{ Text = 'Task "XAU Telegram Bot" tidak ditemukan'; On = $false } }
    $running = @(Get-BotProcess | Where-Object { $_.CommandLine -match 'telegram_bot' }).Count -gt 0
    $enabled = $t.State -ne 'Disabled'
    if ($enabled -and $running) { return @{ Text = 'Bot MENYALA'; On = $true } }
    if ($enabled) { return @{ Text = 'Bot sedang dinyalakan / menunggu penjaga (maks 5 menit)'; On = $true } }
    return @{ Text = 'Bot MATI (tidak akan menyala sampai ditekan ON)'; On = $false }
}

function Test-RouterRunning {
    @(Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'node.exe' -and $_.CommandLine -match '9router' }).Count -gt 0
}

function Start-Router {
    # 9router (tim AI) dibuka di jendela cmd yang diperkecil; tutup jendela itu untuk mematikannya.
    if (Test-RouterRunning) { return 'sudah jalan' }
    $cmd = Join-Path $env:APPDATA 'npm\9router.cmd'
    if (-not (Test-Path $cmd)) { return 'tidak ditemukan (buka manual)' }
    Start-Process -FilePath 'cmd.exe' -ArgumentList '/k', "`"$cmd`" --no-browser --skip-update" -WindowStyle Minimized
    return 'dibuka'
}

function Set-BotOn {
    $script:RouterNote = Start-Router
    Enable-ScheduledTask -TaskName $TaskName | Out-Null
    Start-ScheduledTask -TaskName $TaskName
}

function Set-BotOff {
    Disable-ScheduledTask -TaskName $TaskName | Out-Null
    Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    Get-BotProcess | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

if ($On) { Set-BotOn; Start-Sleep 3; (Get-BotState).Text + " · 9router: $script:RouterNote"; return }
if ($Off) { Set-BotOff; Start-Sleep 2; (Get-BotState).Text; return }
if ($Status) { (Get-BotState).Text; return }

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()

$form = New-Object System.Windows.Forms.Form
$form.Text = 'Saklar Bot XAU'
$form.Size = New-Object System.Drawing.Size(380, 210)
$form.StartPosition = 'CenterScreen'
$form.FormBorderStyle = 'FixedDialog'
$form.MaximizeBox = $false
$form.Font = New-Object System.Drawing.Font('Segoe UI', 10)

$label = New-Object System.Windows.Forms.Label
$label.Location = New-Object System.Drawing.Point(20, 18)
$label.Size = New-Object System.Drawing.Size(330, 50)
$form.Controls.Add($label)

$btnOn = New-Object System.Windows.Forms.Button
$btnOn.Text = 'ON'
$btnOn.Location = New-Object System.Drawing.Point(20, 80)
$btnOn.Size = New-Object System.Drawing.Size(155, 55)
$btnOn.BackColor = [System.Drawing.Color]::FromArgb(46, 160, 67)
$btnOn.ForeColor = [System.Drawing.Color]::White
$btnOn.Font = New-Object System.Drawing.Font('Segoe UI', 14, [System.Drawing.FontStyle]::Bold)
$form.Controls.Add($btnOn)

$btnOff = New-Object System.Windows.Forms.Button
$btnOff.Text = 'OFF'
$btnOff.Location = New-Object System.Drawing.Point(195, 80)
$btnOff.Size = New-Object System.Drawing.Size(155, 55)
$btnOff.BackColor = [System.Drawing.Color]::FromArgb(207, 34, 46)
$btnOff.ForeColor = [System.Drawing.Color]::White
$btnOff.Font = New-Object System.Drawing.Font('Segoe UI', 14, [System.Drawing.FontStyle]::Bold)
$form.Controls.Add($btnOff)

$hint = New-Object System.Windows.Forms.Label
$hint.Location = New-Object System.Drawing.Point(20, 142)
$hint.Size = New-Object System.Drawing.Size(340, 22)
$hint.ForeColor = [System.Drawing.Color]::Gray
$hint.Font = New-Object System.Drawing.Font('Segoe UI', 8.5)
$hint.Text = 'ON juga membuka 9router. Bot lalu mengirim cek kesiapan ke Telegram.'
$form.Controls.Add($hint)

function Update-View {
    $s = Get-BotState
    $label.Text = 'Status: ' + $s.Text + "`n9router: " + $(if (Test-RouterRunning) { 'berjalan' } else { 'tidak berjalan' })
    $label.ForeColor = if ($s.On) { [System.Drawing.Color]::FromArgb(26, 127, 55) } else { [System.Drawing.Color]::FromArgb(207, 34, 46) }
}

$btnOn.Add_Click({
    $form.Cursor = 'WaitCursor'; $label.Text = 'Menyalakan...'; $form.Refresh()
    try { Set-BotOn; Start-Sleep 3 } catch { [System.Windows.Forms.MessageBox]::Show("Gagal menyalakan: $_") | Out-Null }
    Update-View; $form.Cursor = 'Default'
})
$btnOff.Add_Click({
    $form.Cursor = 'WaitCursor'; $label.Text = 'Mematikan...'; $form.Refresh()
    try { Set-BotOff; Start-Sleep 2 } catch { [System.Windows.Forms.MessageBox]::Show("Gagal mematikan: $_") | Out-Null }
    Update-View; $form.Cursor = 'Default'
})

$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 5000
$timer.Add_Tick({ Update-View })
$timer.Start()

Update-View
[void]$form.ShowDialog()
