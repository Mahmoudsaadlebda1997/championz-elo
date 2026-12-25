$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

$logDir = Join-Path $root "data\logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir "monitor.log"

$stamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
"[ $stamp ] Starting collect (every 10 minutes)" | Out-File -FilePath $log -Append -Encoding utf8

$pythonCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $pythonCmd) {
    "[ $stamp ] ERROR: python not found in PATH" | Out-File -FilePath $log -Append -Encoding utf8
    exit 1
}

$env:PYTHONIOENCODING = "utf-8"
try {
    & $pythonCmd.Source (Join-Path $root "monitor.py") collect 2>&1 |
        Out-File -FilePath $log -Append -Encoding utf8
    if ($LASTEXITCODE -ne 0) {
        "[ $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') ] FAILED with exit code $LASTEXITCODE" |
            Out-File -FilePath $log -Append -Encoding utf8
        exit $LASTEXITCODE
    }
    "[ $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') ] Done" | Out-File -FilePath $log -Append -Encoding utf8
} catch {
    "[ $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') ] ERROR: $_" | Out-File -FilePath $log -Append -Encoding utf8
    exit 1
}
