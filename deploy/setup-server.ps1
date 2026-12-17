<#
One-time setup: makes a server something this repo can `git push` to.

  * copies the SSH key into ~/.ssh with permissions only you can read
    (Windows' ssh refuses a key others can read)
  * on the server: git if it is missing, and a bare repo ~/doctor-dns.git
    with the post-receive hook from this folder
  * here: a git remote for that server, and its key added to the ones git
    uses for this repo

Run it once per server, from the project folder:

  powershell -ExecutionPolicy Bypass -File deploy\setup-server.ps1 -Server SERVER_IP -User ubuntu -Key "C:\path\to\key.pem"

The remote is named after -Name (default "production"); give each extra
server (a relay, a node) its own name, e.g. -Name relay1.
#>
param(
    [Parameter(Mandatory = $true)][string]$Server,
    [string]$User = "ubuntu",
    [Parameter(Mandatory = $true)][string]$Key,
    [string]$Name = "production"
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

# The key, somewhere only this user can read it.
$sshDir = Join-Path $HOME ".ssh"
New-Item -ItemType Directory -Force $sshDir | Out-Null
$keyCopy = Join-Path $sshDir "doctor-dns-$Name.pem"
# A copy from an earlier run is read-only; make it writable to replace it.
if (Test-Path $keyCopy) { icacls $keyCopy /grant:r "$($env:USERNAME):(F)" | Out-Null }
Copy-Item -LiteralPath $Key -Destination $keyCopy -Force
icacls $keyCopy /inheritance:r /grant:r "$($env:USERNAME):(R)" | Out-Null
$keyUnix = $keyCopy -replace '\\', '/'
$target = "$User@$Server"

# Everything the server needs, as one script on ssh's stdin - no quoting
# of multi-line arguments, and \r stripped on arrival.
$hook = (Get-Content -Raw (Join-Path $PSScriptRoot "post-receive")) -replace "`r", ""
$script = @"
set -e
command -v git >/dev/null || { sudo apt-get update -qq </dev/null && sudo apt-get install -y -qq git </dev/null; }
[ -d ~/doctor-dns.git ] || git init --bare -q -b main ~/doctor-dns.git
cat > ~/doctor-dns.git/hooks/post-receive <<'DOCTOR_DNS_HOOK'
$hook
DOCTOR_DNS_HOOK
chmod +x ~/doctor-dns.git/hooks/post-receive
echo "server ready: `$(git --version)"
"@ -replace "`r", ""

Write-Host "== preparing $target"
# Windows PowerShell would start the stream with a byte-order mark, which
# bash reads as part of the first command.
$OutputEncoding = New-Object System.Text.UTF8Encoding $false
$script | & ssh -i $keyCopy -o StrictHostKeyChecking=accept-new $target "tr -d '\r' | sed '1s/^\xEF\xBB\xBF//' | bash -s"
if ($LASTEXITCODE -ne 0) { throw "could not prepare the server" }

# This repo: a remote for the server, and its key among the ones git offers.
if (-not (Test-Path (Join-Path $root ".git"))) { git init -q -b main }
$url = "${target}:doctor-dns.git"
if ((git remote) -contains $Name) { git remote set-url $Name $url } else { git remote add $Name $url }
git config "remote.$Name.deploykey" $keyUnix
$keys = @(git config --get-regexp '^remote\..*\.deploykey$' | ForEach-Object { ($_ -split ' ', 2)[1] })
$ssh = "ssh -o StrictHostKeyChecking=accept-new -o IdentitiesOnly=yes " +
       (($keys | Sort-Object -Unique | ForEach-Object { "-i `"$_`"" }) -join " ")
git config core.sshCommand $ssh
Write-Host "== done. Deploy with:  powershell -ExecutionPolicy Bypass -File deploy\deploy.ps1"
