' Menjalankan run_bot.ps1 tanpa jendela sama sekali (tidak ada jendela konsol yang bisa tertutup tanpa sengaja).
' Dipanggil oleh task "XAU Telegram Bot". Menunggu sampai run_bot.ps1 selesai, agar Task Scheduler
' tetap melihat bot sebagai sedang berjalan (penjaga tidak membuka bot kedua) dan tombol OFF bisa menghentikannya.
Set sh = CreateObject("WScript.Shell")
dir = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName)
sh.Run "powershell.exe -NoProfile -ExecutionPolicy Bypass -File """ & dir & "\run_bot.ps1""", 0, True
