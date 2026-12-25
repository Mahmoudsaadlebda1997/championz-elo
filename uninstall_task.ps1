$ErrorActionPreference = "Stop"
$taskName = "Championz Elo Hourly"
Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
Write-Host "Scheduled task '$taskName' removed."
