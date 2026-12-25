$ErrorActionPreference = "Stop"

$taskName = "Championz Elo Every 10 Minutes"
$legacyTask = "Championz Elo Hourly"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$runner = Join-Path $root "run_hourly.ps1"

# Remove the old hourly task if it exists.
$old = Get-ScheduledTask -TaskName $legacyTask -ErrorAction SilentlyContinue
if ($old) {
    Unregister-ScheduledTask -TaskName $legacyTask -Confirm:$false
    Write-Host "Removed old task '$legacyTask'."
}

$action = New-ScheduledTaskAction `
    -Execute "powershell.exe" `
    -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$runner`"" `
    -WorkingDirectory $root

$now = Get-Date
$nextRun = $now.Date.AddHours($now.Hour).AddMinutes(([math]::Floor($now.Minute / 10) + 1) * 10)
$trigger = New-ScheduledTaskTrigger `
    -Once `
    -At $nextRun `
    -RepetitionInterval (New-TimeSpan -Minutes 10) `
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
    -Description "Collects ChampionZ guild ELO snapshot every 10 minutes and updates the dashboard." `
    -Force | Out-Null

Write-Host "Scheduled task '$taskName' installed. First run: $($nextRun.ToString('yyyy-MM-dd HH:mm'))"
Write-Host "Run now manually: powershell -ExecutionPolicy Bypass -File `"$runner`""
