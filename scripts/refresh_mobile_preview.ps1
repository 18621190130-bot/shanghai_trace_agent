# Refresh only the preview recorded by this project. Keep this window open;
# Ctrl+C stops the Python launcher and its server/tunnel children.
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot
$record = Join-Path $projectRoot '.runtime/mobile-preview/preview.json'
if (Test-Path -LiteralPath $record) {
    $info = Get-Content -LiteralPath $record -Raw | ConvertFrom-Json
    $checks = @(
        @{ Id = $info.launcher_pid; Name = 'python.exe'; Pattern = 'start_mobile_preview\.py'; Child = $false },
        @{ Id = $info.server_pid; Name = 'python.exe'; Pattern = ('web_server\.py --port ' + [int]$info.port + '(\s|$)'); Child = $true },
        @{ Id = $info.tunnel_pid; Name = 'cloudflared.exe'; Pattern = ('--url http://127\.0\.0\.1:' + [int]$info.port + '(\s|$)'); Child = $true }
    )
    $verified = @()
    foreach ($check in $checks) {
        $process = Get-CimInstance Win32_Process -Filter "ProcessId = $([int]$check.Id)"
        if (-not $process) { continue }
        if ($process.Name -ne $check.Name -or $process.CommandLine -notmatch $check.Pattern -or
            ($check.Child -and $process.ParentProcessId -ne $info.launcher_pid)) {
            throw "Preview process identity changed (PID $($check.Id)); nothing has been stopped."
        }
        $verified += [int]$process.ProcessId
    }
    # Stop the launcher first so it cannot write into the next preview's files.
    foreach ($previewPid in $verified) {
        $process = Get-Process -Id $previewPid -ErrorAction SilentlyContinue
        if ($process) { $process | Stop-Process; $process.WaitForExit() }
    }
}
Write-Host 'Starting a new public preview. Keep this window open. Press Ctrl+C to stop.'
& python (Join-Path $PSScriptRoot 'start_mobile_preview.py')
exit $LASTEXITCODE
