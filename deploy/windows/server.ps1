# Runs the steps in GO-LIVE.txt. Use the numbered .bat files; they call this.
param(
  [Parameter(Mandatory)][ValidateSet('check','setup','golive','status','backup')][string]$Step,
  [string]$Domain,
  [switch]$NoTasks   # for testing: set everything up but add nothing to Windows
)
$ErrorActionPreference = 'Stop'
# Windows Server 2016 still offers old encryption first, which most sites refuse.
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
$Base = $PSScriptRoot
$Py = Join-Path $Base 'app\backend\.venv\Scripts\python.exe'
$Conf = Join-Path $Base 'config.env'
$Caddy = Join-Path $Base 'caddy\caddy.exe'
$Caddyfile = Join-Path $Base 'caddy\Caddyfile'

function Good($t) { Write-Host "  OK    $t" -ForegroundColor Green }
function Bad($t) { Write-Host "  FIX   $t" -ForegroundColor Red; $script:problems++ }
function Note($t) { Write-Host "  NOTE  $t" -ForegroundColor Yellow }
$problems = 0

function Test-Admin {
  $id = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
  $id.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}
function Assert-Admin {
  if (-not $NoTasks -and -not (Test-Admin)) { throw 'Right-click the .bat file and choose "Run as administrator".' }
}
function Find-Python {
  foreach ($v in '3.12','3.13','3.11','3.14') {
    try { $p = & py "-$v" -c 'import sys; print(sys.executable)' 2>$null } catch { $p = $null }
    if ($LASTEXITCODE -eq 0 -and $p) { return "$p".Trim() }
  }
  $null
}
function Get-Setting($name) {
  if (-not (Test-Path $Conf)) { return $null }
  $line = Get-Content $Conf | Where-Object { $_ -match "^$name=" } | Select-Object -Last 1
  if ($line) { ($line -split '=', 2)[1].Trim() }
}
function Get-Port { $p = Get-Setting 'SITE_PORT'; if ($p) { [int]$p } else { 8000 } }
function Test-Site([int]$seconds = 0) {
  $until = (Get-Date).AddSeconds($seconds)
  do {
    try { if ((Invoke-RestMethod "http://127.0.0.1:$(Get-Port)/api/health" -TimeoutSec 5).ok) { return $true } } catch { }
    if ((Get-Date) -lt $until) { Start-Sleep 1 }
  } while ((Get-Date) -lt $until)
  $false
}
function Get-Listeners([int[]]$ports) {
  Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object { $ports -contains $_.LocalPort } |
    Select-Object -Unique LocalPort, @{ n = 'Program'; e = { (Get-Process -Id $_.OwningProcess -ErrorAction SilentlyContinue).ProcessName } }
}
# 'System' holding a web port is nearly always IIS, the web server built into Windows Server.
function Get-PortAdvice($listener) {
  if ($listener.Program -eq 'System') {
    'Windows itself, usually IIS. If IIS hosts another website, stop and ask. If not, see "If IIS is using the ports" in GO-LIVE.txt'
  } else { "'$($listener.Program)'. Caddy needs it" }
}
function Get-LocalAddress {
  $c = Get-NetIPConfiguration | Where-Object { $_.IPv4DefaultGateway -and $_.NetAdapter.Status -eq 'Up' } | Select-Object -First 1
  if ($c) { [pscustomobject]@{ Address = $c.IPv4Address[0].IPAddress; Router = $c.IPv4DefaultGateway[0].NextHop; Mac = $c.NetAdapter.MacAddress } }
}
function Get-PublicAddress { try { (Invoke-RestMethod 'https://api.ipify.org' -TimeoutSec 15).Trim() } catch { $null } }

# Runs at Windows start, before anyone signs in, as this user without administrator rights.
function Add-Job($name, $exe, $arguments, $trigger, [switch]$Forever) {
  $action = New-ScheduledTaskAction -Execute $exe -Argument $arguments -WorkingDirectory $Base
  $limit = if ($Forever) { [TimeSpan]::Zero } else { New-TimeSpan -Hours 6 }
  $set = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
    -ExecutionTimeLimit $limit -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew
  $who = New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType S4U -RunLevel Limited
  $task = New-ScheduledTask -Action $action -Trigger $trigger -Settings $set -Principal $who
  if ($NoTasks) { Note "Test run: '$name' was not added to Windows"; return }
  Register-ScheduledTask -TaskName $name -InputObject $task -Force | Out-Null
  Good "'$name' is set to run by itself"
}

function Invoke-Check {
  Write-Host "`nChecking this PC`n"
  $os = Get-CimInstance Win32_OperatingSystem
  if ([int]$os.BuildNumber -ge 14393) { Good "$($os.Caption)" } else { Bad "$($os.Caption) is too old. Use Windows Server 2016 or newer" }
  if ($os.ProductType -eq 2) { Note 'This server is a domain controller. Do not host a public website on it; use another server' }
  $p = Find-Python
  if ($p) { Good "Python: $p" } else { Bad 'Python 3.12 is missing. Install it from python.org (see GO-LIVE.txt)' }
  $free = [math]::Round((Get-PSDrive $Base.Substring(0, 1)).Free / 1GB)
  if ($free -ge 20) { Good "$free GB free on this drive" } else { Note "Only $free GB free. Every image is kept in full size plus 3 smaller copies, and again in the backup" }
  $busy = Get-Listeners 80, 443 | Where-Object Program -ne 'caddy'
  if ($busy) { $busy | ForEach-Object { Bad "Port $($_.LocalPort) is used by $(Get-PortAdvice $_)" } } else { Good 'Ports 80 and 443 are free' }
  if (Test-Path $Caddy) { Good 'Caddy is in place' } else { Note 'caddy\caddy.exe is not there yet (GO-LIVE.txt, step 6)' }
  $l = Get-LocalAddress
  if ($l) {
    Good "This PC's address: $($l.Address)   MAC: $($l.Mac)   Router page: http://$($l.Router)"
  } else { Bad 'No network connection found' }
  $public = Get-PublicAddress
  if ($public -and $l -and $l.Address -eq $public) {
    Good "Your public address: $public"
    Write-Host "`n  This server has the public address itself, so there is no router: skip steps 3 and 4 in GO-LIVE.txt."
  } elseif ($public) {
    Good "Your public address: $public"
    Write-Host "`n  A rented server (VPS or cloud): compare this with the public IP in your provider's panel."
    Write-Host "  Your own server:"
    Write-Host "`n  Now open the router page and find its WAN (Internet) IP address."
    Write-Host "  It must be exactly $public. If it is different, stop: see 'If the addresses do not match' in GO-LIVE.txt."
  } else { Bad 'Could not find the public address. Is the internet working?' }
}

function Invoke-Setup {
  Assert-Admin
  Write-Host "`nSetting up the website`n"
  $p = Find-Python
  if (-not $p) { throw 'Python 3.12 is missing. Install it from python.org first.' }
  if (-not $NoTasks) { Get-ScheduledTask 'AiBazar Website' -ErrorAction SilentlyContinue | Stop-ScheduledTask }

  if (-not (Test-Path $Conf)) {
    $bytes = New-Object byte[] 32
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $token = -join ($bytes | ForEach-Object { $_.ToString('x2') })
    $text = (Get-Content (Join-Path $Base 'config.example.env') -Raw).Replace('__TOKEN__', $token).Replace('__BASE__', $Base.Replace('\', '/'))
    [IO.File]::WriteAllText($Conf, $text)
    Good 'config.env was made, with a new secret ADMIN_TOKEN'
  } else { Good 'config.env is kept as it is' }

  if (-not (Test-Path $Py)) {
    & $p -m venv (Join-Path $Base 'app\backend\.venv')
    if ($LASTEXITCODE) { throw 'Python could not make its environment.' }
  }
  Write-Host '  Installing the parts the website needs (a few minutes the first time)...'
  & $Py -m pip install --quiet --disable-pip-version-check -r (Join-Path $Base 'app\backend\requirements.txt') -c (Join-Path $Base 'app\constraints.txt')
  if ($LASTEXITCODE) { throw 'The install did not finish. Check the internet and run this again.' }
  Good 'Everything is installed'

  foreach ($d in 'data', 'backups', 'logs', 'caddy') { New-Item -ItemType Directory -Force (Join-Path $Base $d) | Out-Null }
  # Only you, administrators and Windows itself may read the secrets, accounts and originals.
  $me = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
  & icacls $Base /inheritance:r /grant:r "*${me}:(OI)(CI)F" '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' /Q | Out-Null
  if ($LASTEXITCODE) { throw 'Could not protect the folder.' }
  Good 'The folder is private to you and administrators'

  Add-Job 'AiBazar Website' $Py "`"$Base\serve.py`"" (New-ScheduledTaskTrigger -AtStartup) -Forever
  Add-Job 'AiBazar Backup' $Py "`"$Base\backup.py`"" (New-ScheduledTaskTrigger -Daily -At '03:00')
  if ($NoTasks) { return }
  Start-ScheduledTask 'AiBazar Website'
  if (-not (Test-Site 90)) { throw "The website did not start. Look at $Base\logs\website.log" }
  $url = "http://localhost:$(Get-Port)"
  Good "The website is running: $url"
  Write-Host "`n  Next: open $url/admin and create your owner account."
  Write-Host '  It asks for the ADMIN_TOKEN. It is in config.env (opened for you now). Never share it.'
  try { Start-Process notepad.exe $Conf; Start-Process "$url/admin" } catch { Note "Open $Conf and $url/admin yourself" }
}

function Invoke-GoLive {
  Assert-Admin
  Write-Host "`nPutting the website on the internet`n"
  if (-not (Test-Path $Caddy)) { throw 'caddy\caddy.exe is missing (GO-LIVE.txt, step 6).' }
  if (-not $NoTasks) {
    if (-not (Test-Site 5)) { throw 'The website is not running. Run 2-Setup.bat first.' }
    if ((Invoke-RestMethod "http://127.0.0.1:$(Get-Port)/api/admin/session").needs_setup) {
      throw "Create your owner account first: http://localhost:$(Get-Port)/admin"
    }
  }
  if (-not $Domain) { $Domain = Read-Host '  Your domain, for example mysite.com (without www)' }
  $Domain = $Domain.Trim().ToLower() -replace '^https?://', '' -replace '/.*$', '' -replace '^www\.', ''
  if ($Domain -notmatch '^([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}$') { throw "'$Domain' is not a domain name." }

  if (-not $NoTasks) {
    $public = Get-PublicAddress
    foreach ($name in $Domain, "www.$Domain") {
      try { $found = @(Resolve-DnsName $name -Type A -Server 8.8.8.8 -ErrorAction Stop | Where-Object Type -eq 'A' | ForEach-Object IPAddress) } catch { $found = @() }
      if ($found.Count -eq 1 -and $found[0] -eq $public) { Good "$name points to this connection ($public)" }
      else { throw "$name points to '$($found -join ', ')' but should point only to $public. Fix the DNS (GO-LIVE.txt, step 5), wait, and run this again." }
    }
    $busy = Get-Listeners 80, 443 | Where-Object Program -ne 'caddy'
    if ($busy) { throw "Port $(@($busy)[0].LocalPort) is used by $(Get-PortAdvice @($busy)[0])" }
    Get-ScheduledTask 'AiBazar Caddy' -ErrorAction SilentlyContinue | Stop-ScheduledTask
  }

  $text = (Get-Content (Join-Path $Base 'Caddyfile.example') -Raw).Replace('__DOMAIN__', $Domain).Replace('__PORT__', "$(Get-Port)").Replace('__BASE__', $Base.Replace('\', '/'))
  [IO.File]::WriteAllText($Caddyfile, $text)
  if ($NoTasks) { Note 'Test run: the Caddyfile was written and nothing else'; return }
  $ErrorActionPreference = 'Continue'   # Caddy writes its messages to the error stream
  & $Caddy validate --config $Caddyfile --adapter caddyfile 2>&1 | Out-File (Join-Path $Base 'logs\caddy-check.log')
  $valid = $LASTEXITCODE -eq 0
  $ErrorActionPreference = 'Stop'
  if (-not $valid) { throw "Caddy does not accept its settings. See $Base\logs\caddy-check.log" }
  Good 'Caddy accepts its settings'

  if (-not (Get-NetFirewallRule -DisplayName 'AiBazar Website' -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -DisplayName 'AiBazar Website' -Direction Inbound -Protocol TCP -LocalPort 80, 443 -Program $Caddy -Action Allow | Out-Null
  }
  Good 'Windows Firewall lets visitors reach Caddy'
  & powercfg /change standby-timeout-ac 0
  & powercfg /change hibernate-timeout-ac 0
  Good 'The PC will not sleep while plugged in'
  Add-Job 'AiBazar Caddy' $Caddy "run --config `"$Caddyfile`" --adapter caddyfile" (New-ScheduledTaskTrigger -AtStartup) -Forever
  Start-ScheduledTask 'AiBazar Caddy'

  Write-Host '  Waiting for the HTTPS certificate (up to 2 minutes)...'
  $cert = $null
  for ($i = 0; $i -lt 60 -and -not $cert; $i++) {
    Start-Sleep 2
    $cert = Get-ChildItem (Join-Path $Base 'caddy\data\certificates') -Recurse -Filter "$Domain.crt" -ErrorAction SilentlyContinue
  }
  if ($cert) { Good 'The HTTPS certificate is here' }
  else { Bad "No certificate yet. Usually the router is not sending ports 80 and 443 to this PC (step 4). See $Base\logs\caddy.log" }
  Write-Host "`n  Now test on your phone with Wi-Fi OFF: https://$Domain"
}

function Invoke-Status {
  Write-Host "`nStatus`n"
  if (Test-Site) { Good 'The website is running' } else { Bad "The website is not running. See $Base\logs\website.log" }
  foreach ($n in 'AiBazar Website', 'AiBazar Caddy', 'AiBazar Backup') {
    $t = Get-ScheduledTask $n -ErrorAction SilentlyContinue
    if ($t) { Good "'$n' task: $($t.State)" } else { Bad "'$n' is not set up" }
  }
  $dir = Get-Setting 'BACKUP_DIR'; if (-not $dir) { $dir = Join-Path $Base 'backups' }
  $last = Get-ChildItem (Join-Path $dir 'database') -Filter '*.db' -ErrorAction SilentlyContinue | Sort-Object LastWriteTime | Select-Object -Last 1
  if (-not $last) { Bad 'There is no backup yet. Run Backup-Now.bat' }
  elseif ($last.LastWriteTime -lt (Get-Date).AddDays(-2)) { Bad "The last backup is old: $($last.LastWriteTime)" }
  else { Good "Last backup: $($last.LastWriteTime)" }
  if (Test-Path $Caddyfile) {
    $name = [regex]::Match((Get-Content $Caddyfile -Raw), '(?m)^www\.(\S+) \{').Groups[1].Value
    $public = Get-PublicAddress
    try { $found = @(Resolve-DnsName $name -Type A -Server 8.8.8.8 -ErrorAction Stop | Where-Object Type -eq 'A' | ForEach-Object IPAddress) } catch { $found = @() }
    if ($public -and $found -contains $public) { Good "$name points to this connection" }
    else { Bad "$name points to '$($found -join ', ')' but your public address is now '$public'. Update the A record at GoDaddy" }
  }
}

$code = 0
try {
  switch ($Step) {
    'check' { Invoke-Check }
    'setup' { Invoke-Setup }
    'golive' { Invoke-GoLive }
    'status' { Invoke-Status }
    'backup' { & $Py (Join-Path $Base 'backup.py'); if ($LASTEXITCODE) { throw 'The backup did not finish.' } }
  }
  if ($problems) { $code = 1; Write-Host "`n  $problems to fix, marked FIX above.`n" -ForegroundColor Red }
} catch {
  $code = 1
  Write-Host "`n  STOPPED: $($_.Exception.Message)`n" -ForegroundColor Red
}
exit $code
