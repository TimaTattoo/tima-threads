# Реєструє завдання "Threads Alerts": бот працює постійно, поки ноут увімкнений. Кожні 5 хвилин Windows піднімає його, якщо він зупинився. Ноут зі сну не будить.
$ErrorActionPreference = "Stop"
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not (Test-Path (Join-Path $dir "telegram.json"))) { Write-Host "Спершу запусти «1. Підключити Telegram.bat»."; exit 1 }
$pyw = $null
foreach ($v in "3.13","3.12","3.11","3") {
  if (-not $pyw) { try { $exe = (& py "-$v" -c "import sys;print(sys.executable)" 2>$null); if ($LASTEXITCODE -eq 0 -and $exe) { $pyw = Join-Path (Split-Path $exe) "pythonw.exe" } } catch {} }
}
if (-not $pyw) { $pyw = Join-Path (Split-Path (Get-Command python.exe).Source) "pythonw.exe" }
$action = New-ScheduledTaskAction -Execute $pyw -Argument "bot.py" -WorkingDirectory $dir
$trigger = New-ScheduledTaskTrigger -Once -At ((Get-Date).Date.AddMinutes(1)) -RepetitionInterval (New-TimeSpan -Minutes 5)
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero)
Stop-ScheduledTask -TaskName "Threads Alerts" -ErrorAction SilentlyContinue
Register-ScheduledTask -TaskName "Threads Alerts" -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
Start-ScheduledTask -TaskName "Threads Alerts"
Write-Host "Готово: бот запущено. Відкрий Telegram, кнопки з'являться внизу за кілька секунд."
