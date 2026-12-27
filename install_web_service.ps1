# One-time setup: keeps the Nasdaq web UI reachable from the local network
# across reboots. Run from an elevated (Administrator) PowerShell:
#
#   powershell -ExecutionPolicy Bypass -File .\install_web_service.ps1
#   powershell -ExecutionPolicy Bypass -File .\install_web_service.ps1 -Port 9000
#   powershell -ExecutionPolicy Bypass -File .\install_web_service.ps1 -Remove
#
# It creates:
#   1. a Windows Firewall rule allowing inbound TCP <Port> from the local subnet only
#   2. a scheduled task that starts "analyze.py --web --lan --no-browser" at boot
#      (as SYSTEM, restarted automatically if it stops)
param(
    [int]$Port = 8081,
    [switch]$Remove
)

$ErrorActionPreference = "Stop"
$TaskName = "Nasdaq Web UI"
$RuleName = "Nasdaq Web UI (TCP $Port)"
$Here     = Split-Path -Parent $MyInvocation.MyCommand.Path

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
           ).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) { throw "Run this script from an elevated PowerShell (Run as administrator)." }

# remove old versions (also makes the script safe to re-run)
Get-NetFirewallRule -DisplayName "Nasdaq Web UI*" -ErrorAction SilentlyContinue | Remove-NetFirewallRule
if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
    Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
}
if ($Remove) { Write-Host "Removed firewall rule and scheduled task."; return }

$python = (Get-Command python -ErrorAction Stop).Source
$db     = Join-Path $Here "nasdaq.duckdb"

# The task runs as SYSTEM, which does not see the per-user site-packages (duckdb, pandas
# are usually installed there). A small launcher script points PYTHONPATH at them and logs.
$userSite = (& $python -m site --user-site).Trim()
$launcher = Join-Path $Here "run_web.cmd"
@(
    "@echo off",
    "cd /d `"$Here`"",
    "set `"PYTHONPATH=$userSite`"",
    "`"$python`" analyze.py --web --lan --no-browser --port $Port --db `"$db`" >> web_server.log 2>&1"
) | Set-Content -Path $launcher -Encoding ASCII

# stop a manually started server that still holds the port
Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
    ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }

# 1. firewall: local subnet only, every network profile (Public/Private/Domain)
New-NetFirewallRule -DisplayName $RuleName -Direction Inbound -Action Allow `
    -Protocol TCP -LocalPort $Port -RemoteAddress LocalSubnet -Profile Any | Out-Null

# 2. scheduled task at startup
$action   = New-ScheduledTaskAction -Execute $launcher -WorkingDirectory $Here
$trigger  = New-ScheduledTaskTrigger -AtStartup
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -StartWhenAvailable -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit (New-TimeSpan -Seconds 0) -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger `
    -Settings $settings -Principal $principal `
    -Description "Nasdaq analysis web UI on port $Port (LAN)" | Out-Null
Start-ScheduledTask -TaskName $TaskName

Start-Sleep -Seconds 3
$listen = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($listen) {
    Write-Host "Running. Listening on: $(($listen.LocalAddress | Sort-Object -Unique) -join ', ') port $Port"
    Get-NetIPAddress -AddressFamily IPv4 |
        Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254.*" } |
        ForEach-Object { Write-Host "  http://$($_.IPAddress):$Port/" }
} else {
    Write-Warning "The task was created but nothing listens on port $Port yet. Check: Get-ScheduledTaskInfo -TaskName '$TaskName'"
}
