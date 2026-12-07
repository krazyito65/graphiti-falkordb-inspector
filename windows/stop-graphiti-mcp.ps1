<#
.SYNOPSIS
    Stops the Graphiti Inspector, Graphiti MCP server, FalkorDB, and the WSL2 keepalive process.
#>
[CmdletBinding()]
param(
    [string]$Distro = 'Ubuntu-24.04'
)

$ErrorActionPreference = 'Stop'

$runningRaw = ((& wsl.exe --list --running 2>$null) -join "`n") -replace "`0", ""
if ($runningRaw -match [regex]::Escape($Distro)) {
    Write-Host "Stopping graphiti-inspector.service, graphiti-mcp.service, and falkordb.service in $Distro..."
    & wsl.exe -d $Distro -- systemctl --user stop graphiti-inspector.service graphiti-mcp.service falkordb.service
    if ($LASTEXITCODE -ne 0) {
        Write-Warning "systemctl stop returned exit code $LASTEXITCODE."
    }
} else {
    Write-Host "$Distro is not currently running."
}

$keepalives = @(
    Get-CimInstance Win32_Process -Filter "Name = 'wsl.exe'" -ErrorAction SilentlyContinue |
        Where-Object {
            $_.CommandLine -and
            $_.CommandLine -match [regex]::Escape($Distro) -and
            $_.CommandLine -match 'sleep\s+infinity'
        }
)

if ($keepalives.Count -gt 0) {
    foreach ($proc in $keepalives) {
        Write-Host "Stopping WSL2 keepalive process (PID: $($proc.ProcessId))..."
        Stop-Process -Id $proc.ProcessId -Force -ErrorAction SilentlyContinue
    }
} else {
    Write-Host "No active WSL2 keepalive process found."
}

Write-Host "Graphiti MCP stack stopped." -ForegroundColor Yellow
