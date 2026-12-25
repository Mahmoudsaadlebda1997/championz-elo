$ErrorActionPreference = "Stop"
foreach ($taskName in @("Championz Elo Every 31 Minutes", "Championz Elo Every 10 Minutes", "Championz Elo Hourly")) {
    $task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    if ($task) {
        Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
        Write-Host "Scheduled task '$taskName' removed."
    }
}
