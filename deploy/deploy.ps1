<#
Build, commit and push - the server installs what it receives.

  powershell -ExecutionPolicy Bypass -File deploy\deploy.ps1 -Message "new users table"

  1. rebuilds doctor-dns.sh from templates/ (tools/build-installer.py)
  2. runs the quick tests named below; any failure stops here
  3. commits everything that changed
  4. pushes main to every deploy remote (-Remotes, default: all of them
     set up by setup-server.ps1), whose hook installs it

-SkipTests skips step 2. Nothing is pushed if the build fails. The server's
install runs inside the push, so its output scrolls by here; git cannot
report a failed install as a failed push, so read the last lines - the hook
ends with "installed: ..." or "install FAILED".
#>
param(
    [string]$Message = "",
    [string[]]$Remotes = @(),
    [switch]$SkipTests
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$py = (Get-Command python -ErrorAction SilentlyContinue).Source
if (-not $py) { $py = (Get-Command py -ErrorAction Stop).Source }

Write-Host "== building doctor-dns.sh"
& $py tools/build-installer.py
if ($LASTEXITCODE -ne 0) { throw "build failed - nothing deployed" }

if (-not $SkipTests) {
    $tests = "test-manual-ip.py", "test-devices.py", "test-websignup.py",
             "test-plans.py", "test-users-pages.py", "test-online.py"
    Push-Location tools
    try {
        foreach ($t in $tests) {
            $out = & $py $t 2>&1
            if ($LASTEXITCODE -ne 0) {
                $out | Select-Object -Last 15 | Write-Host
                throw "$t failed - nothing deployed"
            }
            Write-Host "   ok  $t"
        }
    } finally { Pop-Location }
}

git add -A
if (git status --porcelain) {
    if (-not $Message) { $Message = "deploy " + (Get-Date -Format "yyyy-MM-dd HH:mm") }
    git commit -q -m $Message
    Write-Host "== committed: $Message"
} else {
    Write-Host "== nothing new to commit - pushing what is there"
}

if (-not $Remotes) {
    $Remotes = git config --get-regexp '^remote\..*\.deploykey$' |
        ForEach-Object { ($_ -split ' ')[0] -replace '^remote\.(.*)\.deploykey$', '$1' }
}
if (-not $Remotes) { throw "no server set up - run deploy\setup-server.ps1 first" }

$failed = @()
foreach ($r in $Remotes) {
    Write-Host "== pushing to $r"
    # A deploy remote is only a copy of this repo for the server to install
    # from, so it always takes this main as it is - even after the history
    # here has been rewritten.
    git push $r +main:main
    if ($LASTEXITCODE -ne 0) { $failed += $r }
}
if ($failed) { throw "push or install failed on: $($failed -join ', ')" }
Write-Host "== deployed to: $($Remotes -join ', ')"
