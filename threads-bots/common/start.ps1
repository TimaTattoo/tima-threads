# Вмикає бота одного акаунта: завдання Windows "Threads Bot <key>". Працює постійно; якщо зупинився, Windows піднімає його за 5 хвилин.
param([Parameter(Mandatory=$true)][ValidateSet("tima","urban")][string]$Key)
$ErrorActionPreference = "Stop"
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}
$common = Split-Path -Parent $MyInvocation.MyCommand.Path
$dir = Join-Path (Split-Path -Parent $common) $Key
$old = Join-Path (Split-Path -Parent (Split-Path -Parent $common)) "threads-alerts"
$ready = (Test-Path (Join-Path $dir "telegram.json")) -or ($Key -eq "tima" -and (Test-Path (Join-Path $old "telegram.json")))
if (-not $ready) { Write-Host "Спершу запусти «1. Підключити Telegram.bat» у цій папці."; exit 1 }
$pyw = $null
foreach ($v in "3.13","3.12","3.11","3") {
  if (-not $pyw) { try { $exe = (& py "-$v" -c "import sys;print(sys.executable)" 2>$null); if ($LASTEXITCODE -eq 0 -and $exe) { $pyw = Join-Path (Split-Path $exe) "pythonw.exe" } } catch {} }
}
if (-not $pyw) { $pyw = Join-Path (Split-Path (Get-Command python.exe).Source) "pythonw.exe" }
if ($Key -eq "tima" -and (Get-ScheduledTask -TaskName "Threads Alerts" -ErrorAction SilentlyContinue)) {
  Stop-ScheduledTask -TaskName "Threads Alerts" -ErrorAction SilentlyContinue
  Unregister-ScheduledTask -TaskName "Threads Alerts" -Confirm:$false
  Start-Sleep -Seconds 3
  Write-Host "Попередню версію бота вимкнено, її файли лишились у threads-alerts."
}
$name = "Threads Bot $Key"
$script = Join-Path $common "bot.py"
$action = New-ScheduledTaskAction -Execute $pyw -Argument "`"$script`" $Key" -WorkingDirectory $dir
$trigger = New-ScheduledTaskTrigger -Once -At ((Get-Date).Date.AddMinutes(1)) -RepetitionInterval (New-TimeSpan -Minutes 5)
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero)
Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
Start-ScheduledTask -TaskName $name
Write-Host "Готово: бот $Key запущено. Відкрий Telegram, кнопки з'являться внизу за кілька секунд."
