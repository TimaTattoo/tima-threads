# Вимикає бота одного акаунта. Другий бот працює далі.
param([Parameter(Mandatory=$true)][ValidateSet("tima","urban")][string]$Key)
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}
$name = "Threads Bot $Key"
if (-not (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue)) { Write-Host "Бот $Key і так не запущений."; exit 0 }
Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName $name -Confirm:$false
if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) { Write-Host "Не вдалося зупинити. Скинь скриншот Claude."; exit 1 }
Write-Host "Бот $Key зупинено. Сам він не запуститься."
