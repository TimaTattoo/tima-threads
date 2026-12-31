# Режим сервера: ноут у зарядці не засинає, кришку можна закрити. Плюс запасне пробудження щогодини, якщо він усе ж заснув.
# Звичайний режим: повертає саме ті налаштування, що були.
param([Parameter(Mandatory=$true)][ValidateSet("server","normal")][string]$Mode)
$ErrorActionPreference = "Stop"
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}
$common = Split-Path -Parent $MyInvocation.MyCommand.Path
$save = Join-Path (Split-Path -Parent $common) "power_before.json"
$wakeTask = "Threads Bots Wake"
$sleep = "238c9fa8-0aad-41ed-83f4-97be242c8f20"
$buttons = "4f971e89-eebd-4455-a8de-9e59040e7347"
$items = [ordered]@{
  sleep     = @($sleep,   "29f6c1db-86da-48c5-9fdb-f2b67b1f44da", 0)   # сон від мережі: ніколи
  hibernate = @($sleep,   "9d7815a6-7ee4-497e-8888-515a05f02364", 0)   # гібернація від мережі: ніколи
  wake      = @($sleep,   "bd3b718a-0680-4d9d-8ab2-e1d2b4ac806d", 1)   # таймери пробудження від мережі: дозволено
  lid       = @($buttons, "5ca83367-6e45-459f-a27b-476b1d01c936", 0)   # закрита кришка від мережі: нічого не робити
}
function Get-Ac($sub, $set) {
  # Мова Windows не важлива: у відповіді два останні числа 0x........ це значення від мережі та від батареї
  $hex = [regex]::Matches((& powercfg /qh SCHEME_CURRENT $sub $set | Out-String), "0x[0-9a-fA-F]{8}")
  if ($hex.Count -lt 2) { return $null }
  return [Convert]::ToInt64($hex[$hex.Count - 2].Value, 16)
}
function Set-Ac($sub, $set, $value) { & powercfg /setacvalueindex SCHEME_CURRENT $sub $set $value | Out-Null }

if ($Mode -eq "server") {
  if (-not (Test-Path $save)) {
    $before = @{}
    foreach ($k in $items.Keys) { $v = Get-Ac $items[$k][0] $items[$k][1]; if ($null -ne $v) { $before[$k] = $v } }
    ($before | ConvertTo-Json) | Set-Content -Path $save -Encoding UTF8
  }
  foreach ($k in $items.Keys) { Set-Ac $items[$k][0] $items[$k][1] $items[$k][2] }
  & powercfg /setactive SCHEME_CURRENT | Out-Null
  $pyw = $null
  foreach ($v in "3.13","3.12","3.11","3") {
    if (-not $pyw) { try { $exe = (& py "-$v" -c "import sys;print(sys.executable)" 2>$null); if ($LASTEXITCODE -eq 0 -and $exe) { $pyw = Join-Path (Split-Path $exe) "pythonw.exe" } } catch {} }
  }
  if (-not $pyw) { $pyw = Join-Path (Split-Path (Get-Command python.exe).Source) "pythonw.exe" }
  $action = New-ScheduledTaskAction -Execute $pyw -Argument "`"$(Join-Path $common 'wake.py')`"" -WorkingDirectory $common
  $trigger = New-ScheduledTaskTrigger -Once -At ((Get-Date).Date.AddMinutes(3)) -RepetitionInterval (New-TimeSpan -Hours 1)
  $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -WakeToRun -ExecutionTimeLimit (New-TimeSpan -Hours 1)
  Register-ScheduledTask -TaskName $wakeTask -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
  $bad = @()
  foreach ($k in "sleep","lid") { $v = Get-Ac $items[$k][0] $items[$k][1]; if ($null -ne $v -and $v -ne 0) { $bad += $k } }
  if ($bad.Count) { Write-Host "Windows не дав змінити: $($bad -join ', '). Скинь скриншот Claude."; exit 1 }
  Write-Host "Режим сервера увімкнено. Поки ноут у зарядці, він не засинає, кришку можна закрити."
  Write-Host "Від батареї все як раніше. Повернути назад: «Звичайний режим.bat»."
} else {
  if (Test-Path $save) {
    $before = Get-Content -Path $save -Raw -Encoding UTF8 | ConvertFrom-Json
    foreach ($k in $items.Keys) { $v = $before.$k; if ($null -ne $v) { Set-Ac $items[$k][0] $items[$k][1] $v } }
    & powercfg /setactive SCHEME_CURRENT | Out-Null
    Remove-Item -Path $save
    Write-Host "Повернуто твої попередні налаштування живлення."
  } else { Write-Host "Режим сервера не вмикався, живлення не чіпаю." }
  if (Get-ScheduledTask -TaskName $wakeTask -ErrorAction SilentlyContinue) { Unregister-ScheduledTask -TaskName $wakeTask -Confirm:$false }
}
