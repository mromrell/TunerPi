[CmdletBinding()]
param(
    # Tailscale name works from anywhere on the tailnet; use 192.168.68.80 at home or 10.42.0.1 on the TunerPi-AA hotspot.
    [string]$PiHost = 'tunerpi.taila595a0.ts.net',
    [string]$IdentityFile = "$env:USERPROFILE\.ssh\tunerpi_ed25519",
    [switch]$Reboot,
    [switch]$Rollback
)
# Copies tunerpi\ to the Pi and runs install-tunerpi-apps.sh (backs up everything it replaces).
# Run from anywhere:  & <folder>\tools\Deploy-TunerPiApps.ps1      (add -Rollback to undo)
$ErrorActionPreference = 'Stop'
$ssh = 'C:\Windows\System32\OpenSSH\ssh.exe'
$scp = 'C:\Windows\System32\OpenSSH\scp.exe'
if (-not (Test-Path -LiteralPath $IdentityFile)) { throw "TunerPi SSH key not found: $IdentityFile" }
$common = @('-i', $IdentityFile, '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=accept-new', '-o', 'ConnectTimeout=10')
$target = "tuner@$PiHost"

function Invoke-PiScript([string]$Script) {
    # Send the script on stdin with LF endings: no CRLF breakage, and pkill can't match our own command line.
    ($Script -replace "`r", '') | & $ssh @common $target 'bash -s'
    if ($LASTEXITCODE) { throw "remote step failed (exit $LASTEXITCODE)" }
}

Write-Host "Checking SSH to $target ..."
& $ssh @common $target 'echo connected as $(whoami) on $(hostname)'
if ($LASTEXITCODE) { throw "SSH to $target failed. Try -PiHost 192.168.68.80" }

if ($Rollback) {
    Invoke-PiScript 'set -e; sudo bash /opt/tunerpi-src/install-tunerpi-apps.sh --rollback; sudo systemctl daemon-reload'
    exit 0
}

$src = Join-Path $PSScriptRoot '..\tunerpi'
if (-not (Test-Path -LiteralPath (Join-Path $src 'install-tunerpi-apps.sh'))) { throw "tunerpi folder not found next to tools\: $src" }
Invoke-PiScript 'rm -rf /tmp/tunerpi-src && mkdir -p /tmp/tunerpi-src'
$files = Get-ChildItem -LiteralPath $src -File | ForEach-Object FullName
& $scp @common $files "${target}:/tmp/tunerpi-src/"
if ($LASTEXITCODE) { throw 'copy failed' }

Invoke-PiScript @'
set -e
sudo sed -i 's/\r$//' /tmp/tunerpi-src/*.sh /tmp/tunerpi-src/*.py
sudo rm -rf /opt/tunerpi-src && sudo cp -a /tmp/tunerpi-src /opt/tunerpi-src
sudo bash /opt/tunerpi-src/install-tunerpi-apps.sh
sudo systemctl restart tunerpi-ecud.service
sleep 3
echo "logger: $(systemctl is-active tunerpi-ecud.service)"
sudo journalctl -u tunerpi-ecud -n 8 --no-pager || true
pkill -f '[u]sr/local/bin/tunerpi-touch|[o]pt/tunerpi/home.py' || true
sleep 1
nohup env DISPLAY=:1 /usr/local/bin/tunerpi-touch >/tmp/tunerpi-touch.log 2>&1 </dev/null &
sleep 3
pgrep -f '[o]pt/tunerpi/home.py' >/dev/null && echo "home screen: running" || { echo "home screen did not start:"; tail -5 /tmp/tunerpi-touch.log; }
echo deployed
'@
if ($Reboot) { & $ssh @common $target 'sudo systemctl reboot' }
