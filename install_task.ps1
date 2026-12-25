$ErrorActionPreference = "Stop"

$taskName = "Championz Elo Hourly"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$runner = Join-Path $root "run_hourly.ps1"

$action = New-ScheduledTaskAction `
    -Execute "powershell.exe" `
    -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$runner`"" `
    -WorkingDirectory $root

$nextHour = (Get-Date).Date.AddHours((Get-Date).Hour + 1)
$trigger = New-ScheduledTaskTrigger `
    -Once `
    -At $nextHour `
    -RepetitionInterval (New-TimeSpan -Hours 1) `
    -RepetitionDuration (New-TimeSpan -Days 3650)

$settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -MultipleInstances IgnoreNew

Register-ScheduledTask `
    -TaskName $taskName `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Description "Collects ChampionZ guild ELO snapshot every hour and updates the dashboard." `
    -Force | Out-Null

Write-Host "Scheduled task '$taskName' installed. First run: $($nextHour.ToString('yyyy-MM-dd HH:mm'))"
Write-Host "Run now manually: powershell -ExecutionPolicy Bypass -File `"$runner`""
