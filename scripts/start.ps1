$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$pythonPath = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonPath)) { throw 'Run scripts\install.ps1 first.' }
$backendLog = Join-Path $projectRoot 'logs\backend.log'
$backendErrorLog = Join-Path $projectRoot 'logs\backend-error.log'
$frontendLog = Join-Path $projectRoot 'logs\frontend.log'
$frontendErrorLog = Join-Path $projectRoot 'logs\frontend-error.log'
New-Item -ItemType Directory -Force -Path (Join-Path $projectRoot 'logs') | Out-Null
$backend = $null
$frontend = $null
try {
    $used = Get-NetTCPConnection -State Listen -LocalPort 8000,5173 -ErrorAction SilentlyContinue
    if ($used) { throw 'Port 8000 or 5173 is already in use. Close the existing server or use its dashboard.' }
    $backend = Start-Process -FilePath $pythonPath -ArgumentList @('-m','uvicorn','app.main:app','--host','127.0.0.1','--port','8000') -WorkingDirectory (Join-Path $projectRoot 'backend') -RedirectStandardOutput $backendLog -RedirectStandardError $backendErrorLog -WindowStyle Hidden -PassThru
    Get-Command npm.cmd -ErrorAction Stop | Out-Null
    $shellPath = (Get-Command powershell.exe -ErrorAction Stop).Source
    $frontend = Start-Process -FilePath $shellPath -ArgumentList @('-NoProfile','-Command','npm.cmd run dev') -WorkingDirectory (Join-Path $projectRoot 'frontend') -RedirectStandardOutput $frontendLog -RedirectStandardError $frontendErrorLog -WindowStyle Hidden -PassThru
    Write-Host 'Dashboard: http://127.0.0.1:5173'
    Write-Host 'API docs:  http://127.0.0.1:8000/docs'
    Write-Host 'Bot starts STOPPED. Press Ctrl+C to stop the servers. Protective exits require the backend to stay running.'
    while (-not $backend.HasExited -and -not $frontend.HasExited) { Start-Sleep -Seconds 1 }
    throw 'A server exited. See logs\backend-error.log and logs\frontend-error.log.'
} finally {
    # Terminate only process trees created by this script (including npm's child server).
    foreach ($process in @($backend, $frontend)) {
        if ($process -and -not $process.HasExited) { & taskkill.exe /PID $process.Id /T /F | Out-Null }
    }
}
