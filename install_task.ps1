$ErrorActionPreference = "Stop"

$taskName = "Championz Elo Every 31 Minutes"
$legacyTasks = @("Championz Elo Hourly", "Championz Elo Every 10 Minutes")
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$runner = Join-Path $root "run_hourly.ps1"

# Remove any old task names if they exist.
foreach ($legacy in $legacyTasks) {
    $old = Get-ScheduledTask -TaskName $legacy -ErrorAction SilentlyContinue
    if ($old) {
        Unregister-ScheduledTask -TaskName $legacy -Confirm:$false
        Write-Host "Removed old task '$legacy'."
    }
}

$action = New-ScheduledTaskAction `
    -Execute "powershell.exe" `
    -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$runner`"" `
    -WorkingDirectory $root

$nextRun = (Get-Date).AddMinutes(31)
$trigger = New-ScheduledTaskTrigger `
    -Once `
    -At $nextRun `
    -RepetitionInterval (New-TimeSpan -Minutes 31) `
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
    -Description "Collects ChampionZ guild ELO snapshot every 31 minutes (right after Electus 30-minute updates) and updates the dashboard." `
    -Force | Out-Null

Write-Host "Scheduled task '$taskName' installed. First run: $($nextRun.ToString('yyyy-MM-dd HH:mm'))"
Write-Host "Run now manually: powershell -ExecutionPolicy Bypass -File `"$runner`""
