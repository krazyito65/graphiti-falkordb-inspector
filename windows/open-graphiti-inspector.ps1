<#
.SYNOPSIS
    Opens the local Graphiti FalkorDB Visual Graph Inspector in your browser (starting the WSL2 stack if needed).
#>
[CmdletBinding()]
param(
    [string]$Distro = 'Ubuntu-24.04',
    [string]$InspectorUrl = 'http://127.0.0.1:3000',
    [string]$HealthUrl = 'http://127.0.0.1:3000/health'
)

$ErrorActionPreference = 'Stop'
$startScript = Join-Path $PSScriptRoot 'start-graphiti-mcp.ps1'

$isUp = $false
try {
    $resp = Invoke-RestMethod -Uri $HealthUrl -TimeoutSec 2
    if ($resp.status -eq 'healthy') {
        $isUp = $true
    }
} catch {
    $isUp = $false
}

if (-not $isUp) {
    Write-Host "Graph Inspector is not running yet; starting Graphiti stack..."
    & $startScript -Distro $Distro -InspectorUrl $InspectorUrl
}

Write-Host "Opening Graph Inspector at $InspectorUrl..." -ForegroundColor Green
Start-Process $InspectorUrl
