# Реєструє завдання "Threads Alerts": щогодини о :35 перевіряє коментарі. Ноут зі сну не будить.
$ErrorActionPreference = "Stop"
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not (Test-Path (Join-Path $dir "telegram.json"))) { Write-Host "Спершу запусти «1. Підключити Telegram.bat»."; exit 1 }
$pyw = $null
foreach ($v in "3.13","3.12","3.11","3") {
  if (-not $pyw) { try { $exe = (& py "-$v" -c "import sys;print(sys.executable)" 2>$null); if ($LASTEXITCODE -eq 0 -and $exe) { $pyw = Join-Path (Split-Path $exe) "pythonw.exe" } } catch {} }
}
if (-not $pyw) { $pyw = Join-Path (Split-Path (Get-Command python.exe).Source) "pythonw.exe" }
$action = New-ScheduledTaskAction -Execute $pyw -Argument "alerts.py" -WorkingDirectory $dir
$trigger = New-ScheduledTaskTrigger -Once -At ((Get-Date).Date.AddMinutes(35)) -RepetitionInterval (New-TimeSpan -Hours 1)
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RunOnlyIfNetworkAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 5)
Register-ScheduledTask -TaskName "Threads Alerts" -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
Write-Host "Готово: щогодини о :35, з 9 до 23, коли ноут увімкнений."
