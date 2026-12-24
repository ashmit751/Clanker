<#
.SYNOPSIS
  Adds a narrowly scoped Windows Firewall inbound rule allowing LAN devices
  on your PRIVATE Wi-Fi/Ethernet network to reach Clanker on TCP port 7842.

.NOTES
  - Does NOT disable Windows Firewall.
  - Does NOT allow Public networks.
  - Does NOT expose Ollama (11434), ComfyUI (8188), or n8n (5678).
  - Run from an elevated (Administrator) PowerShell prompt.
#>
param(
    [int]$Port = 7842,
    [string]$RuleName = "Clanker LAN Access (TCP 7842)"
)

$existing = Get-NetFirewallRule -DisplayName $RuleName -ErrorAction SilentlyContinue
if ($existing) {
    Write-Host "Firewall rule '$RuleName' already exists." -ForegroundColor Green
    $existing | Select-Object DisplayName,Direction,Action,Profile,Enabled | Format-Table -AutoSize
    exit 0
}

New-NetFirewallRule `
    -DisplayName $RuleName `
    -Direction Inbound `
    -Action Allow `
    -Protocol TCP `
    -LocalPort $Port `
    -Profile Private `
    -RemoteAddress LocalSubnet `
    -Description "Allow same-subnet LAN mobile devices on Private networks to connect to Clanker."

Write-Host "Created inbound rule '$RuleName' (TCP $Port, Private, LocalSubnet only)." -ForegroundColor Green
