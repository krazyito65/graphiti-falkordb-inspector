<#
.SYNOPSIS
    Starts the WSL2 keepalive process, FalkorDB, Graphiti MCP server, and Visual Graph Inspector.
#>
[CmdletBinding()]
param(
    [string]$Distro = 'Ubuntu-24.04',
    [string]$McpHealthUrl = 'http://127.0.0.1:8000/health',
    [string]$InspectorUrl = 'http://127.0.0.1:3000',
    [int]$TimeoutSeconds = 30
)

$ErrorActionPreference = 'Stop'

function Get-KeepaliveProcesses {
    Get-CimInstance Win32_Process -Filter "Name = 'wsl.exe'" -ErrorAction SilentlyContinue |
        Where-Object {
            $_.CommandLine -and
            $_.CommandLine -match [regex]::Escape($Distro) -and
            $_.CommandLine -match 'sleep\s+infinity'
        }
}

$existing = @(Get-KeepaliveProcesses)
if ($existing.Count -eq 0) {
    Write-Host "Starting hidden WSL2 keepalive for $Distro..."
    Start-Process -FilePath 'wsl.exe' `
        -ArgumentList '-d', $Distro, '--', 'sleep', 'infinity' `
        -WindowStyle Hidden | Out-Null
    Start-Sleep -Seconds 1
} else {
    Write-Host "WSL2 keepalive already running (PID: $(($existing | Select-Object -ExpandProperty ProcessId) -join ', '))."
}

Write-Host "Starting falkordb.service, graphiti-mcp.service, and graphiti-inspector.service in $Distro..."
& wsl.exe -d $Distro -- systemctl --user start falkordb.service graphiti-mcp.service graphiti-inspector.service
if ($LASTEXITCODE -ne 0) {
    throw "Failed to start systemd user services in $Distro (exit code $LASTEXITCODE)."
}

$deadline = (Get-Date).AddSeconds($TimeoutSeconds)
$healthy = $false
while ((Get-Date) -lt $deadline) {
    try {
        $resp = Invoke-RestMethod -Uri $McpHealthUrl -TimeoutSec 2
        if ($resp.status -eq 'healthy') {
            $healthy = $true
            break
        }
    } catch {
        Start-Sleep -Milliseconds 500
    }
}

if (-not $healthy) {
    throw "Graphiti MCP server did not become healthy at $McpHealthUrl within $TimeoutSeconds seconds. Check logs with: wsl -d $Distro -- journalctl --user -u graphiti-mcp.service -n 50 --no-pager"
}

Write-Host ""
Write-Host "Graphiti MCP stack is running:" -ForegroundColor Green
Write-Host "  MCP Endpoint    : http://127.0.0.1:8000/mcp"
Write-Host "  Health Check    : $McpHealthUrl"
Write-Host "  Graph Inspector : $InspectorUrl"
Write-Host "  FalkorDB        : redis://127.0.0.1:6379 (WSL2)"
