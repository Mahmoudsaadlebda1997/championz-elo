# Continue (not Stop): native git/python stderr lines must not abort the run;
# every step checks $LASTEXITCODE explicitly and throws on real failures.
$ErrorActionPreference = "Continue"

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

$logDir = Join-Path $root "data\logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir "monitor.log"

function Log($msg) {
    "[ $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') ] $msg" | Out-File -FilePath $log -Append -Encoding utf8
}

$pythonCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $pythonCmd) {
    Log "ERROR: python not found in PATH"
    exit 1
}

$env:PYTHONIOENCODING = "utf-8"
$env:GIT_TERMINAL_PROMPT = "0"

function Sync-FromRemote {
    git fetch origin main 2>&1 | Out-File -FilePath $log -Append -Encoding utf8
    if ($LASTEXITCODE -ne 0) { throw "git fetch failed with exit code $LASTEXITCODE" }
    git reset --hard origin/main 2>&1 | Out-File -FilePath $log -Append -Encoding utf8
    if ($LASTEXITCODE -ne 0) { throw "git reset failed with exit code $LASTEXITCODE" }
}

function Collect-And-Build {
    & $pythonCmd.Source (Join-Path $root "monitor.py") collect --no-dashboard 2>&1 |
        Out-File -FilePath $log -Append -Encoding utf8
    if ($LASTEXITCODE -ne 0) { throw "collect failed with exit code $LASTEXITCODE" }
    & $pythonCmd.Source (Join-Path $root "monitor.py") build-site 2>&1 |
        Out-File -FilePath $log -Append -Encoding utf8
    if ($LASTEXITCODE -ne 0) { throw "build-site failed with exit code $LASTEXITCODE" }
}

function Publish {
    git add data/elo.db docs 2>&1 | Out-File -FilePath $log -Append -Encoding utf8
    if ($LASTEXITCODE -ne 0) { throw "git add failed with exit code $LASTEXITCODE" }
    git diff --cached --quiet
    if ($LASTEXITCODE -eq 0) {
        Log "No changes to publish."
        return $true
    }
    $stamp = Get-Date -Format "yyyy-MM-dd HH:mm"
    git commit -m "chore: Elo check $stamp Cairo" 2>&1 | Out-File -FilePath $log -Append -Encoding utf8
    if ($LASTEXITCODE -ne 0) { throw "git commit failed with exit code $LASTEXITCODE" }
    git push origin main 2>&1 | Out-File -FilePath $log -Append -Encoding utf8
    return ($LASTEXITCODE -eq 0)
}

try {
    Log "Starting collect + publish (every 31 minutes)"
    Sync-FromRemote
    Collect-And-Build
    if (-not (Publish)) {
        Log "Push rejected, re-syncing from remote and retrying once..."
        Sync-FromRemote
        Collect-And-Build
        if (-not (Publish)) { throw "git push failed after retry" }
    }
    Log "Done - site published"
} catch {
    Log "ERROR: $_"
    exit 1
}
