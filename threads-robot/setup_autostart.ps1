# Реєструє фонове завдання "Threads Robot":
#  - при вході в Windows, при пробудженні зі сну і кожні 2 години; якщо ноут спить і підключений до мережі — Windows сам його будить
#  - запускається без вікна (pythonw)
$ErrorActionPreference = "Stop"
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$pyw = $null
foreach ($v in "3.13","3.12","3.11","3") {
  if (-not $pyw) { try { $exe = (& py "-$v" -c "import sys;print(sys.executable)" 2>$null); if ($LASTEXITCODE -eq 0 -and $exe) { $pyw = Join-Path (Split-Path $exe) "pythonw.exe" } } catch {} }
}
if (-not $pyw) { $py = (Get-Command python.exe).Source; $pyw = Join-Path (Split-Path $py) "pythonw.exe" }
Write-Host "Python: $pyw"
$user = "$env:USERDOMAIN\$env:USERNAME"
$xml = @"
<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.4" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <Triggers>
    <LogonTrigger><Enabled>true</Enabled><UserId>$user</UserId><Delay>PT2M</Delay></LogonTrigger>
    <EventTrigger><Enabled>true</Enabled><Delay>PT2M</Delay>
      <Subscription>&lt;QueryList&gt;&lt;Query Id="0" Path="System"&gt;&lt;Select Path="System"&gt;*[System[Provider[@Name='Microsoft-Windows-Power-Troubleshooter'] and EventID=1]]&lt;/Select&gt;&lt;/Query&gt;&lt;/QueryList&gt;</Subscription>
    </EventTrigger>
    <TimeTrigger><Enabled>true</Enabled><StartBoundary>2026-01-01T00:05:00</StartBoundary>
      <Repetition><Interval>PT2H</Interval><StopAtDurationEnd>false</StopAtDurationEnd></Repetition>
    </TimeTrigger>
  </Triggers>
  <Principals><Principal id="Author"><UserId>$user</UserId><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>true</RunOnlyIfNetworkAvailable>
    <ExecutionTimeLimit>PT1H</ExecutionTimeLimit>
    <WakeToRun>true</WakeToRun>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author">
    <Exec><Command>$pyw</Command><Arguments>-m robot.main run</Arguments><WorkingDirectory>$dir</WorkingDirectory></Exec>
  </Actions>
</Task>
"@
Register-ScheduledTask -TaskName "Threads Robot" -Xml $xml -Force | Out-Null
Write-Host "Готово: завдання 'Threads Robot' зареєстровано (вхід, пробудження, кожні 2 год, будить ноут зі сну)."
