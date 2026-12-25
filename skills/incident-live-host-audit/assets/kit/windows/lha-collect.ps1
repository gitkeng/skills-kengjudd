# lha-collect.ps1 - reads one Windows host for a post-attack audit. It changes no setting, starts and stops no
# service, opens no network connection and writes below the folder of -Out only.
# Windows PowerShell 4.0 or later, full language mode, elevated. ASCII, no byte-order mark.
#   powershell.exe -NoProfile -NonInteractive -File C:\lha\s0\kit\lha-collect.ps1 -Out C:\lha\out-s0
# What runs is fixed here. The spec names steps by template and shipped words; it can carry no command.
param([string]$Out = '')
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$Error.Clear()

#region start
$Sys = [Environment]::SystemDirectory
$env:PATH = "$Sys;$env:SystemRoot;$Sys\Wbem;$Sys\WindowsPowerShell\v1.0"
$env:PATHEXT = '.COM;.EXE'
$env:PSModulePath = "$Sys\WindowsPowerShell\v1.0\Modules"
$Inv = [Globalization.CultureInfo]::InvariantCulture
$Utf8 = New-Object Text.UTF8Encoding($false)
$Freq = [double][Diagnostics.Stopwatch]::Frequency

function Fail([string]$why) { [Console]::Out.WriteLine("FAILED: $why"); exit 1 }
function Up { ([Diagnostics.Stopwatch]::GetTimestamp() / $Freq).ToString('0.00', $Inv) }
function Iso([datetime]$t) { $t.ToUniversalTime().ToString("yyyy-MM-dd'T'HH:mm:ss'Z'", $Inv) }
function Esc([string]$s, [int]$most) {
  $b = New-Object Text.StringBuilder
  foreach ($c in $s.ToCharArray()) {
    if ($b.Length -ge $most) { break }
    if ($c -ge ' ' -and $c -le '~') { [void]$b.Append($c) } else { [void]$b.Append('\u' + ([int]$c).ToString('x4')) }
  }
  $b.ToString()
}
function HashOf([string]$path) {
  $h = New-Object Security.Cryptography.SHA256CryptoServiceProvider
  $f = New-Object IO.FileStream($path, 'Open', 'Read', 'ReadWrite,Delete')
  try { ([BitConverter]::ToString($h.ComputeHash($f)) -replace '-', '').ToLower() } finally { $f.Close() }
}
function HostClock {
  $n = [DateTimeOffset]::Now
  $o = $n.Offset; $sign = '+'; if ($o.Ticks -lt 0) { $sign = '-' }
  'HOSTCLOCK utc={0} local={1} zone={2} offset={3}{4} uptime={5}' -f (Iso $n.UtcDateTime), $n.DateTime.ToString("yyyy-MM-dd'T'HH:mm:ss", $Inv),
    (Esc ([TimeZoneInfo]::Local.Id) 64), $sign, $o.Duration().ToString('hhmm'), (Up)
}

if ($ExecutionContext.SessionState.LanguageMode -ne 'FullLanguage') { Write-Output "FAILED: language-mode $($ExecutionContext.SessionState.LanguageMode)"; exit 1 }
if ($PSVersionTable.PSVersion.Major -lt 4) { Fail 'engine-too-old' }
if ([Environment]::Is64BitOperatingSystem -and -not [Environment]::Is64BitProcess) { Fail 'bitness 32-bit shell; start the 64-bit powershell.exe' }
$me = [Security.Principal.WindowsIdentity]::GetCurrent()
if (-not (New-Object Security.Principal.WindowsPrincipal($me)).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { Fail 'not elevated' }

$Kit = Split-Path -Parent $MyInvocation.MyCommand.Path
$Pkg = Split-Path -Parent $Kit
foreach ($p in $Pkg, $Out) { if ($p -notmatch '\A[A-Za-z]:\\[A-Za-z0-9]{1,32}\\[A-Za-z0-9-]{1,32}\z') { Fail 'place: the package and -Out lie two folders below the root of a local disk' } }
if ((New-Object IO.DriveInfo($Out.Substring(0, 1))).DriveType -ne 'Fixed') { Fail 'place: not a local fixed disk' }
if (Test-Path -LiteralPath $Out) { Fail 'output: the folder exists; a package runs once' }

# ticket: every key once but the listed ones, in ASCII, nothing repaired
$T = @{}; $Many = @{ grant = @(); declared = @(); earlier = @(); withhold = @(); 'history-of' = @() }
$raw = [IO.File]::ReadAllText("$Pkg\ticket", [Text.Encoding]::ASCII)
if ($raw -notmatch '\A[\x20-\x7e\n]+\n\z') { Fail 'ticket form' }
foreach ($line in $raw.TrimEnd("`n").Split("`n")) {
  $at = $line.IndexOf('='); if ($at -lt 1) { Fail 'ticket line' }
  $k = $line.Substring(0, $at); $v = $line.Substring($at + 1)
  if ($Many.ContainsKey($k)) { $Many[$k] += $v } elseif ($T.ContainsKey($k)) { Fail "ticket $k twice" } else { $T[$k] = $v }
}
foreach ($k in 'format', 'nonce', 'expect-hostname', 'stage', 'mode', 'role', 'built', 'not-after', 'plan', 'spec', 'kit', 'kit-version', 'max-wall', 'max-out-kib', 'max-preserve-kib', 'preserve-since') {
  if (-not $T[$k]) { Fail "ticket $k missing" }
}
if ($T.format -ne 'lha-ticket/1' -or $T.nonce -notmatch '\A[0-9a-f]{32}\z' -or $T.stage -notmatch '\A(s0|s1|s2-[1-9][0-9]?)\z') { Fail 'ticket value' }
if ($Many.withhold.Count) { Fail 'ticket withhold is not supported on this system' }
$now = [DateTime]::UtcNow
if ((Iso $now) -gt $T['not-after']) { Fail 'ticket expired' }
if ((HashOf "$Pkg\spec") -ne $T.spec) { Fail 'spec hash' }
if ((HashOf "$Kit\SHA256SUMS") -ne $T.kit) { Fail 'kit hash' }
$KitList = @{}
foreach ($line in [IO.File]::ReadAllLines("$Kit\SHA256SUMS")) {
  if ($line -notmatch '\A([0-9a-f]{64})  ([A-Za-z0-9][A-Za-z0-9./-]*)\z') { Fail 'kit list' }
  $KitList[$Matches[2]] = $Matches[1]
}
foreach ($n in $KitList.Keys) { if ((HashOf ("$Kit\" + $n.Replace('/', '\'))) -ne $KitList[$n]) { Fail "kit file $n" } }

# spec: first line, then one step a line with fixed fields; values are shipped words, numbers or times
$Steps = @()
$rows = [IO.File]::ReadAllText("$Pkg\spec", $Utf8).TrimEnd("`n").Split("`n")
if ($rows[0] -notmatch "\Alha-spec/1\tstage=$([regex]::Escape($T.stage))\tsteps=(\d+)\z" -or [int]$Matches[1] -ne $rows.Count - 1) { Fail 'spec head' }
foreach ($line in $rows[1..($rows.Count - 1)]) {
  $s = @{ param = @{} }
  $c = $line.Split("`t"); if ($c[0] -ne 'step') { Fail 'spec line' }
  foreach ($w in $c[1..($c.Count - 1)]) {
    if ($w -cmatch '\Apath=([A-Za-z]:\\[^/:*?"<>|\x00-\x1f\x7f]{0,1000})\z') { $s.param.path = $Matches[1]; continue }
    if ($w -cnotmatch '\A([a-z]+)=([A-Za-z0-9][A-Za-z0-9.:-]{0,63})\z' -or $Matches[1] -eq 'path') { Fail 'spec value' }
    if ('id', 'template', 'serves', 'needs' -contains $Matches[1]) { $s[$Matches[1]] = $Matches[2] } else { $s.param[$Matches[1]] = $Matches[2] }
  }
  if (-not ($s.id -and $s.template -and $s.serves)) { Fail 'spec step' }
  $Steps += , $s
}
#endregion

#region library: what a step may do. Every function writes rows; the caller stores them as one JSON object a line.
$Library = {
  $ErrorActionPreference = 'Continue'; $ProgressPreference = 'SilentlyContinue'
  $Inv = [Globalization.CultureInfo]::InvariantCulture
  function Iso($t) { if ($null -eq $t) { return '' }; ([datetime]$t).ToUniversalTime().ToString("yyyy-MM-dd'T'HH:mm:ss'Z'", $Inv) }
  function Row($h) { New-Object PSObject -Property $h }
  function Stop-Step([string]$word) { throw "LHA:$word" }
  # A path of the host can point to another machine, and opening it would log on there. Only a fixed disk of this host is
  # read: every folder of the path is looked at from the root down, and a symbolic link ends it.
  $NearBy = @{}
  function Near([string]$path) {
    if ($path -notmatch '\A[A-Za-z]:\\') { return $false }
    $p = $path.TrimEnd('\'); $k = $p.ToLower(); if ($NearBy.ContainsKey($k)) { return $NearBy[$k] }
    if ($p.Length -eq 2) { $ok = (New-Object IO.DriveInfo($p)).DriveType -eq 'Fixed' }
    elseif (-not (Near $p.Substring(0, $p.LastIndexOf('\') + 1))) { $ok = $false }
    else {
      $ok = $true
      try { if ([IO.File]::GetAttributes($p) -band [IO.FileAttributes]::ReparsePoint) { $l = (Get-Item -LiteralPath $p -Force).PSObject.Properties['LinkType']; $ok = [bool]$l -and "$($l.Value)" -ne 'SymbolicLink' } } catch { }
    }
    $NearBy[$k] = $ok; $ok
  }
  function Here([string]$path) { (Near $path) -and (Test-Path -LiteralPath $path) }
  function Times([string]$path) { if (Near $path) { try { $i = New-Object IO.FileInfo($path); if ($i.Exists) { return @((Iso $i.LastWriteTimeUtc), (Iso $i.CreationTimeUtc)) } } catch { } }; @('', '') }
  # text of the host as XML, or nothing: a cast that fails would keep the value of the row before and quote the text
  function Xml([string]$text) {
    $x = New-Object Xml.XmlDocument; $x.XmlResolver = $null
    try { $x.LoadXml(($text -replace '&#(?:x0*(?:[0-8bcef]|1[0-9a-f])|0*(?:[0-8]|1[124-9]|2\d|3[01]));', '?' -replace '[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]', '?')); $x } catch { $null }
  }
  function Lines([string]$path) {
    if ((New-Object IO.FileInfo($path)).Length -gt 16777216) { Write-Error "too large to read: $path"; return }
    [IO.File]::ReadLines($path)
  }
  function HashOf([string]$path, [long]$most = 268435456) {
    if (-not (Near $path)) { return 'not-local' }
    try {
      $i = New-Object IO.FileInfo($path)
      if (-not $i.Exists) { return 'absent' }
      if ($i.Length -gt $most) { return 'too-large' }
      $h = New-Object Security.Cryptography.SHA256CryptoServiceProvider
      $f = New-Object IO.FileStream($path, 'Open', 'Read', 'ReadWrite,Delete')
      try { ([BitConverter]::ToString($h.ComputeHash($f)) -replace '-', '').ToLower() } finally { $f.Close() }
    } catch [UnauthorizedAccessException] { 'denied' } catch { 'unread' }
  }
  function FileRow([string]$path, [bool]$hash) {
    if (-not (Near $path)) { return Row @{ path = $path; state = 'not-local' } }
    $i = New-Object IO.FileInfo($path)
    if (-not $i.Exists) { return Row @{ path = $path; state = 'absent' } }
    $r = [ordered]@{ path = $path; state = 'present'; bytes = $i.Length; created = Iso $i.CreationTimeUtc; modified = Iso $i.LastWriteTimeUtc; accessed = Iso $i.LastAccessTimeUtc; attributes = "$($i.Attributes)" }
    if ($hash) { $r.sha256 = HashOf $path }
    try { $v = $i.PSObject.Properties['VersionInfo'].Value; if (-not $v) { $v = [Diagnostics.FileVersionInfo]::GetVersionInfo($path) }
      $r.version = '{0}.{1}.{2}.{3}' -f $v.FileMajorPart, $v.FileMinorPart, $v.FileBuildPart, $v.FilePrivatePart; $r.company = "$($v.CompanyName)" } catch { }
    New-Object PSObject -Property $r
  }
  # named values of a key, both views; a key that is not there gives one row that says so
  function RegValues([string]$hive, [string]$key, [string[]]$names, [string]$view = '64') {
    $rv = 'Registry64'; if ($view -eq '32') { $rv = 'Registry32' }
    $b = [Microsoft.Win32.RegistryKey]::OpenBaseKey($hive, $rv)
    try {
      $k = $b.OpenSubKey($key, $false)
      if (-not $k) { return Row @{ hive = $hive; view = $view; key = $key; state = 'no-key' } }
      $have = $k.GetValueNames()
      if (-not $names) { $names = $have }
      foreach ($n in $names) {
        if ($have -notcontains $n) { Row @{ hive = $hive; view = $view; key = $key; name = $n; state = 'no-value' }; continue }
        try { $kind = "$($k.GetValueKind($n))" } catch { Row @{ hive = $hive; view = $view; key = $key; name = '<hidden name>'; state = 'present'; type = ''; value = '<cannot be asked for by its name>' }; continue }
        $v = $k.GetValue($n, $null, 'DoNotExpandEnvironmentNames')
        if ($v -is [byte[]]) { $v = ([BitConverter]::ToString($v, 0, [Math]::Min($v.Length, 64)) -replace '-', '') }
        elseif ($v -is [string[]]) { $v = $v -join ' | ' }
        Row @{ hive = $hive; view = $view; key = $key; name = $n; state = 'present'; type = $kind; value = "$v" }
      }
      $k.Close()
    } finally { $b.Close() }
  }
  function SubKeys([string]$hive, [string]$key, [string]$view = '64') {
    $rv = 'Registry64'; if ($view -eq '32') { $rv = 'Registry32' }
    $b = [Microsoft.Win32.RegistryKey]::OpenBaseKey($hive, $rv); $k = $b.OpenSubKey($key, $false)
    if ($k) { $k.GetSubKeyNames(); $k.Close() }; $b.Close()
  }
  function UserHives { SubKeys 'Users' '' | Where-Object { $_ -notmatch '_Classes\z' } }
  function Profiles {
    $base = 'SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList'
    foreach ($sid in (SubKeys 'LocalMachine' $base)) {
      $p = (RegValues 'LocalMachine' "$base\$sid" @('ProfileImagePath')).value
      if ($p) { New-Object PSObject -Property @{ sid = $sid; path = [Environment]::ExpandEnvironmentVariables($p) } }
    }
  }
  function IsDomainController { (Get-CimInstance Win32_ComputerSystem -Property DomainRole).DomainRole -ge 4 }
  # program file of a command line, without running it
  function ImageOf([string]$line) {
    $l = [Environment]::ExpandEnvironmentVariables($line).Trim()
    if ($l -match '\A"([^"]+)"') { $p = $Matches[1] } elseif ($l -match '\A(.+?\.(?:exe|sys|dll|com|bat|cmd|ps1|vbs))(?:\s|,|\z)') { $p = $Matches[1] } else { $p = ($l -split '\s')[0] }
    $p = $p -replace '\A\\\?\?\\', '' -replace '\A\\SystemRoot\\', "$env:SystemRoot\" -replace '\A(?i)system32\\', "$env:SystemRoot\System32\"
    if ($p -and $p -notmatch '\\' ) { $q = "$env:SystemRoot\System32\$p"; if (Test-Path -LiteralPath $q) { $p = $q } }
    $p
  }
  # a listing that follows no junction; stops at a depth and at a number of rows. $like: only names that fit are rows and count.
  function Walk([string]$root, [int]$depth, [int]$most, [datetime]$since, [string]$like = '') {
    if (-not (Near $root)) { return Row @{ path = $root; state = 'not-local' } }
    $todo = New-Object Collections.Queue; $todo.Enqueue(@($root, 0)); $n = 0
    while ($todo.Count -and $n -lt $most) {
      $d = $todo.Dequeue()
      try { $items = (New-Object IO.DirectoryInfo($d[0])).GetFileSystemInfos() } catch { Row @{ path = $d[0]; state = 'unread' }; continue }
      foreach ($i in $items) {
        if ($i -is [IO.DirectoryInfo] -and $i.Attributes -band [IO.FileAttributes]::ReparsePoint) { Row @{ path = $i.FullName; state = 'link' }; continue }
        if ($i -is [IO.DirectoryInfo]) { if ($d[1] -lt $depth) { $todo.Enqueue(@($i.FullName, ($d[1] + 1))) } elseif ($like) { Row @{ path = $i.FullName; state = 'too-deep' } }; continue }
        if ($like -and $i.Name -notmatch $like) { continue }
        if ($i.CreationTimeUtc -lt $since -and $i.LastWriteTimeUtc -lt $since) { continue }
        $n++; if ($n -gt $most) { break }
        Row @{ path = $i.FullName; state = 'present'; bytes = $i.Length; created = Iso $i.CreationTimeUtc; modified = Iso $i.LastWriteTimeUtc; accessed = Iso $i.LastAccessTimeUtc; attributes = "$($i.Attributes)" }
      }
    }
    if ($n -ge $most) { Row @{ path = $root; state = 'cut'; rows = $most } }
  }
  function EventRows($filter, [int]$most, [string]$xpath = '') {
    $n = 0
    try {
      if ($xpath) { $how = @{ LogName = $filter; FilterXPath = $xpath } } else { $how = @{ FilterHashtable = $filter } }
      Get-WinEvent @how -MaxEvents $most -ErrorAction Stop | ForEach-Object {
        $e = $_; $n++
        $r = [ordered]@{ log = $e.LogName; id = $e.Id; record = $e.RecordId; time = $e.TimeCreated.ToUniversalTime().ToString("yyyy-MM-dd'T'HH:mm:ss.fff'Z'", $Inv); provider = $e.ProviderName; sid = "$($e.UserId)" }
        $x = Xml $e.ToXml(); $d = [ordered]@{}; $i = 0
        if (-not $x) { $r.data = 'unreadable' } else {
          foreach ($node in @($x.Event.EventData.Data) + @($x.Event.UserData.ChildNodes | ForEach-Object { $_.ChildNodes })) {
            if ($null -eq $node) { continue }
            $i++; $name = "$i"; if ($node -isnot [string]) { if ($node.Name -and $node.Name -ne 'Data' -and $node.Name -ne '#text') { $name = $node.Name }; $v = $node.InnerText } else { $v = $node }
            $d[$name] = "$v".Substring(0, [Math]::Min("$v".Length, 2000))
          }
          $r.data = New-Object PSObject -Property $d
        }
        New-Object PSObject -Property $r
      }
    } catch { if ($_.FullyQualifiedErrorId -match 'NoMatchingEventsFound') { return }; if ($_.FullyQualifiedErrorId -match 'NoMatchingLogsFound') { Stop-Step 'absent' }; throw }
    if ($n -ge $most) { Row @{ state = 'cut'; rows = $most } }
  }

  function win-ident {
    $o = Get-CimInstance Win32_OperatingSystem; $c = Get-CimInstance Win32_ComputerSystem; $p = Get-CimInstance Win32_ComputerSystemProduct
    $cv = 'SOFTWARE\Microsoft\Windows NT\CurrentVersion'; $v = @{}
    foreach ($r in (RegValues 'LocalMachine' $cv @('CurrentBuildNumber', 'UBR', 'EditionID', 'InstallationType', 'DisplayVersion', 'ReleaseId'))) { $v[$r.name] = $r.value }
    $guid = (RegValues 'LocalMachine' 'SOFTWARE\Microsoft\Cryptography' @('MachineGuid')).value
    New-Object PSObject -Property ([ordered]@{ kind = 'os'; hostname = [Environment]::MachineName; dns = [Net.Dns]::GetHostName(); caption = $o.Caption; build = $v.CurrentBuildNumber; ubr = $v.UBR; edition = $v.EditionID
      type = $v.InstallationType; display = "$($v.DisplayVersion)"; arch = $o.OSArchitecture; installed = Iso $o.InstallDate; boot = Iso $o.LastBootUpTime; machine_guid = $guid; domain = $c.Domain; domain_role = $c.DomainRole
      vendor = $c.Manufacturer; product = $c.Model; uuid = $p.UUID; hypervisor = $c.HypervisorPresent; language = "$((Get-WinSystemLocale -ErrorAction SilentlyContinue).Name)"; culture = "$((Get-Culture).Name)" })
    foreach ($n in (Get-CimInstance Win32_NetworkAdapterConfiguration -Filter 'IPEnabled=True')) { Row @{ kind = 'adapter'; mac = $n.MACAddress; addresses = ($n.IPAddress -join ' '); gateway = ($n.DefaultIPGateway -join ' '); dns_servers = ($n.DNSServerSearchOrder -join ' ') } }
  }
  function win-clock {
    Row @{ kind = 'clock'; utc = Iso ([datetime]::UtcNow); zone = [TimeZoneInfo]::Local.Id }
    RegValues 'LocalMachine' 'SYSTEM\CurrentControlSet\Services\W32Time\Parameters' @('Type', 'NtpServer')
    $s = Get-CimInstance Win32_Service -Filter "Name='W32Time'" -Property Name, State, StartMode; if ($s) { Row @{ kind = 'service'; name = $s.Name; state = $s.State; start = $s.StartMode } }
  }
  function win-net([string]$q) {
    $names = @{}; foreach ($p in (Get-CimInstance Win32_Process -Property ProcessId, Name, ExecutablePath)) { $names[[int]$p.ProcessId] = $p }
    function One($proto, $c, $state) {
      $p = $names[[int]$c.OwningProcess]
      Row @{ proto = $proto; address = "$($c.LocalAddress)"; port = $c.LocalPort; remote = "$($c.RemoteAddress)"; remote_port = $c.RemotePort; state = $state; pid = $c.OwningProcess; program = "$($p.Name)"; path = "$($p.ExecutablePath)"; since = Iso $c.CreationTime }
    }
    foreach ($c in (Get-NetTCPConnection)) { $l = "$($c.State)" -eq 'Listen'; if ($l -eq ($q -eq 'listen')) { One 'tcp' $c "$($c.State)" } }
    if ($q -eq 'listen') { foreach ($c in (Get-NetUDPEndpoint)) { One 'udp' $c 'Bound' } }
  }
  function win-proc([string]$q) {
    $svc = @{}; foreach ($s in (Get-CimInstance Win32_Service -Property Name, ProcessId -Filter 'ProcessId>0')) { $svc[[int]$s.ProcessId] = "$($svc[[int]$s.ProcessId]) $($s.Name)".Trim() }
    foreach ($p in (Get-CimInstance Win32_Process -Property ProcessId, ParentProcessId, Name, ExecutablePath, CommandLine, CreationDate, SessionId)) {
      $r = [ordered]@{ pid = $p.ProcessId; ppid = $p.ParentProcessId; name = $p.Name; start = Iso $p.CreationDate; session = $p.SessionId; services = "$($svc[[int]$p.ProcessId])" }
      if ($q -eq 'args') { $r.line = "$($p.CommandLine)" }
      else { $r.path = "$($p.ExecutablePath)"; $r.file = 'unknown'; if ($p.ExecutablePath -and -not (Near $p.ExecutablePath)) { $r.file = 'not-local' } elseif ($p.ExecutablePath) { $r.file = 'absent'; if ([IO.File]::Exists($p.ExecutablePath)) { $r.file = 'present' } } }
      New-Object PSObject -Property $r
    }
  }
  function win-prochash {
    $seen = @{}
    foreach ($p in (Get-CimInstance Win32_Process -Property ExecutablePath)) { if ($p.ExecutablePath -and -not $seen[$p.ExecutablePath]) { $seen[$p.ExecutablePath] = 1; FileRow $p.ExecutablePath $true } }
  }
  function win-session {
    $u = @{}; foreach ($a in (Get-CimInstance Win32_LoggedOnUser)) { $u["$($a.Dependent.LogonId)"] = "$($a.Antecedent.Domain)\$($a.Antecedent.Name)" }
    foreach ($s in (Get-CimInstance Win32_LogonSession)) { Row @{ session = "$($s.LogonId)"; type = $s.LogonType; start = Iso $s.StartTime; package = $s.AuthenticationPackage; account = "$($u["$($s.LogonId)"])" } }
  }
  function win-svc {
    foreach ($s in (Get-CimInstance Win32_Service)) {
      $dll = (RegValues 'LocalMachine' "SYSTEM\CurrentControlSet\Services\$($s.Name)\Parameters" @('ServiceDll')).value; if (-not $dll) { $dll = (RegValues 'LocalMachine' "SYSTEM\CurrentControlSet\Services\$($s.Name)" @('ServiceDll')).value }
      $image = ImageOf "$($s.PathName)"; $file = $image; if ($dll) { $file = [Environment]::ExpandEnvironmentVariables($dll) }
      $m, $c = Times $file; $fail = (RegValues 'LocalMachine' "SYSTEM\CurrentControlSet\Services\$($s.Name)" @('FailureCommand')).value
      New-Object PSObject -Property ([ordered]@{ name = $s.Name; display = $s.DisplayName; state = $s.State; start = $s.StartMode; account = "$($s.StartName)"; line = "$($s.PathName)"; image = $image; dll = "$dll"; failure = "$fail"; pid = $s.ProcessId; modified = $m; created = $c })
    }
    # a service the controller does not show, although its key is there
    $shown = @{}; Get-CimInstance Win32_Service -Property Name | ForEach-Object { $shown[$_.Name] = 1 }
    foreach ($k in (SubKeys 'LocalMachine' 'SYSTEM\CurrentControlSet\Services')) {
      if ($shown[$k]) { continue }
      $v = @{}; foreach ($r in (RegValues 'LocalMachine' "SYSTEM\CurrentControlSet\Services\$k" @('Type', 'ImagePath', 'Start'))) { $v["$($r.name)"] = $r.value }
      if ($v.Type -match '\A\d+\z' -and ([int]$v.Type -band 0x30) -and -not ([int]$v.Type -band 0x40)) { New-Object PSObject -Property ([ordered]@{ name = $k; state = 'registry-only'; start = "$($v.Start)"; line = "$($v.ImagePath)"; image = (ImageOf "$($v.ImagePath)") }) }
    }
  }
  function win-driver { foreach ($d in (Get-CimInstance Win32_SystemDriver)) { $p = ImageOf "$($d.PathName)"; $m = (Times $p)[0]; Row @{ name = $d.Name; state = $d.State; start = $d.StartMode; path = $p; modified = $m } } }
  function win-acct {
    if (IsDomainController) { Stop-Step 'refused (role)' }
    foreach ($u in (Get-CimInstance Win32_UserAccount -Filter "LocalAccount=True AND Domain='$env:COMPUTERNAME'")) {
      $age = ''; $last = ''
      try { $a = [ADSI]"WinNT://./$($u.Name),user"; $age = Iso ([datetime]::UtcNow.AddSeconds(-[double]$a.PasswordAge.Value)); if ($a.LastLogin.Value) { $last = Iso $a.LastLogin.Value } } catch { }
      New-Object PSObject -Property ([ordered]@{ kind = 'account'; name = $u.Name; sid = $u.SID; disabled = $u.Disabled; lockout = $u.Lockout; password_required = $u.PasswordRequired; password_expires = $u.PasswordExpires; password_set = $age; last_logon = $last; full_name = "$($u.FullName)"; description = "$($u.Description)" })
    }
    foreach ($g in (Get-CimInstance Win32_Group -Filter "LocalAccount=True AND Domain='$env:COMPUTERNAME'")) {
      $n = 0
      try {
        foreach ($m in ([ADSI]"WinNT://./$($g.Name),group").psbase.Invoke('Members')) {
          $n++; $t = $m.GetType(); $path = $t.InvokeMember('AdsPath', 'GetProperty', $null, $m, $null)
          $sid = ''; try { $sid = (New-Object Security.Principal.SecurityIdentifier($t.InvokeMember('objectSid', 'GetProperty', $null, $m, $null), 0)).Value } catch { }
          Row @{ kind = 'member'; group = $g.Name; group_sid = $g.SID; member = ($path -replace '\AWinNT://', ''); sid = $sid }
        }
      } catch { Row @{ kind = 'group'; group = $g.Name; group_sid = $g.SID; state = 'unread' }; continue }
      Row @{ kind = 'group'; group = $g.Name; group_sid = $g.SID; state = 'read'; members = $n }
    }
  }
  function win-reg([string]$q) {
    $lm = 'LocalMachine'; $cv = 'SOFTWARE\Microsoft\Windows\CurrentVersion'; $nt = 'SOFTWARE\Microsoft\Windows NT\CurrentVersion'; $cs = 'SYSTEM\CurrentControlSet'
    switch ($q) {
      'autorun' {
        foreach ($k in "$cv\Run", "$cv\RunOnce", "$cv\RunOnceEx", "$cv\RunServices", "$cv\RunServicesOnce", "$cv\Policies\Explorer\Run") {
          foreach ($v in '64', '32') { RegValues $lm $k $null $v }
          foreach ($s in (UserHives)) { RegValues 'Users' "$s\$k" $null }
        }
        $on = @(UserHives); foreach ($p in (Profiles)) { if ($on -notcontains $p.sid) { Row @{ kind = 'profile'; path = $p.path; state = 'hive-not-loaded' } } }
        foreach ($p in (@(Profiles | ForEach-Object { "$($_.path)\AppData\Roaming\Microsoft\Windows\Start Menu\Programs\Startup" }) + "$env:ProgramData\Microsoft\Windows\Start Menu\Programs\Startup")) {
          if (Here $p) { foreach ($f in (Walk $p 1 500 ([datetime]::MinValue))) { $f | Add-Member NoteProperty kind 'startup-folder' -PassThru } }
        }
      }
      'hijack' {
        foreach ($s in (UserHives | Where-Object { $_ -match '\AS-1-(?:5-21|12-1)-' })) { foreach ($k in (SubKeys 'Users' "${s}_Classes\CLSID")) { foreach ($n in 'InprocServer32', 'LocalServer32') { RegValues 'Users' "${s}_Classes\CLSID\$k\$n" $null | Where-Object { $_.state -eq 'present' -and $_.name -eq '' } } } }
        RegValues $lm "$nt\Winlogon" @('Shell', 'Userinit', 'Taskman', 'System', 'VmApplet', 'AppSetup', 'AutoAdminLogon', 'DefaultUserName')
        $pw = RegValues $lm "$nt\Winlogon" @('DefaultPassword'); Row @{ hive = $lm; key = "$nt\Winlogon"; name = 'DefaultPassword'; state = $pw.state; value = '<not read>' }
        foreach ($v in '64', '32') {
          RegValues $lm "$nt\Windows" @('AppInit_DLLs', 'LoadAppInit_DLLs') $v
          $io = "$nt\Image File Execution Options"
          foreach ($k in (SubKeys $lm $io $v)) { RegValues $lm "$io\$k" @('Debugger', 'GlobalFlag') $v | Where-Object { $_.state -eq 'present' } }
          foreach ($k in (SubKeys $lm "$nt\SilentProcessExit" $v)) { RegValues $lm "$nt\SilentProcessExit\$k" @('MonitorProcess', 'ReportingMode') $v }
        }
        RegValues $lm "$cs\Control\Session Manager" @('BootExecute', 'SetupExecute', 'Execute', 'S0InitialCommand', 'PendingFileRenameOperations') | Where-Object { $_.name -ne 'PendingFileRenameOperations' }
        RegValues $lm "$cs\Control\Session Manager\AppCertDLLs" $null
        RegValues $lm 'SOFTWARE\Microsoft\Command Processor' @('AutoRun')
        foreach ($s in (UserHives)) { RegValues 'Users' "$s\SOFTWARE\Microsoft\Command Processor" @('AutoRun'); RegValues 'Users' "$s\Environment" @('UserInitMprLogonScript') }
        RegValues $lm 'SOFTWARE\Microsoft\Netsh' $null
        foreach ($k in (SubKeys $lm "$cs\Control\Print\Monitors")) { RegValues $lm "$cs\Control\Print\Monitors\$k" @('Driver') }
        foreach ($k in (SubKeys $lm "$cs\Services\W32Time\TimeProviders")) { RegValues $lm "$cs\Services\W32Time\TimeProviders\$k" @('DllName', 'Enabled') }
        foreach ($f in 'sethc.exe', 'utilman.exe', 'osk.exe', 'magnify.exe', 'narrator.exe', 'displayswitch.exe', 'atbroker.exe') { $r = FileRow "$env:SystemRoot\System32\$f" $true; $r | Add-Member NoteProperty kind 'logon-screen-program' -PassThru }
      }
      'lsa' {
        RegValues $lm "$cs\Control\Lsa" @('Authentication Packages', 'Notification Packages', 'Security Packages', 'RunAsPPL', 'LsaCfgFlags', 'LimitBlankPasswordUse', 'LmCompatibilityLevel', 'NoLMHash', 'RestrictAnonymous', 'RestrictAnonymousSAM', 'DisableRestrictedAdmin', 'CrashOnAuditFail', 'SCENoApplyLegacyAuditPolicy')
        RegValues $lm "$cs\Control\Lsa\OSConfig" @('Security Packages')
        RegValues $lm "$cs\Control\SecurityProviders" @('SecurityProviders')
        RegValues $lm "$cs\Control\SecurityProviders\WDigest" @('UseLogonCredential')
        $o = RegValues $lm "$cs\Control\NetworkProvider\Order" @('ProviderOrder'); $o
        foreach ($n in "$($o.value)".Split(',')) { if ($n) { RegValues $lm "$cs\Services\$n\NetworkProvider" @('ProviderPath') } }
        RegValues $lm "$cv\Policies\System" @('EnableLUA', 'ConsentPromptBehaviorAdmin', 'LocalAccountTokenFilterPolicy', 'FilterAdministratorToken')
        RegValues $lm "$nt\Winlogon\SpecialAccounts\UserList" $null
      }
      'remote' {
        RegValues $lm "$cs\Control\Terminal Server" @('fDenyTSConnections', 'fSingleSessionPerUser')
        RegValues $lm "$cs\Control\Terminal Server\WinStations\RDP-Tcp" @('PortNumber', 'UserAuthentication', 'SecurityLayer', 'MinEncryptionLevel')
        RegValues $lm 'SOFTWARE\Policies\Microsoft\Windows NT\Terminal Services' @('fDenyTSConnections', 'UserAuthentication', 'SecurityLayer')
        RegValues $lm "$cs\Services\LanmanServer\Parameters" @('SMB1', 'RequireSecuritySignature', 'EnableSecuritySignature', 'NullSessionShares', 'NullSessionPipes', 'AutoShareServer')
        RegValues $lm "$cs\Services\PortProxy\v4tov4\tcp" $null
        foreach ($n in 'TermService', 'WinRM', 'RemoteRegistry', 'sshd', 'LanmanServer') { $s = Get-CimInstance Win32_Service -Filter "Name='$n'" -Property Name, State, StartMode; if ($s) { Row @{ kind = 'service'; name = $n; state = $s.State; start = $s.StartMode } } else { Row @{ kind = 'service'; name = $n; state = 'absent' } } }
        $p = "$env:ProgramData\ssh\sshd_config"; if (Here $p) { $n = 0; foreach ($l in (Lines $p)) { $n++; if ($l -match '\A\s*[A-Za-z]') { Row @{ kind = 'sshd'; path = $p; line = $n; setting = $l.Trim() } } } }
      }
      'logging' {
        foreach ($k in 'ScriptBlockLogging', 'ModuleLogging', 'Transcription') { RegValues $lm "SOFTWARE\Policies\Microsoft\Windows\PowerShell\$k" $null }
        RegValues $lm "$cv\Policies\System\Audit" @('ProcessCreationIncludeCmdLine_Enabled')
        RegValues $lm 'SOFTWARE\Policies\Microsoft\Windows\EventLog\EventForwarding\SubscriptionManager' $null
        foreach ($n in 'EventLog', 'Wecsvc', 'WinRM', 'Sysmon', 'Sysmon64', 'nxlog', 'winlogbeat', 'SplunkForwarder', 'OssecSvc', 'WazuhSvc', 'filebeat', 'zabbix agent') { $s = Get-CimInstance Win32_Service -Filter "Name='$n'" -Property Name, State, StartMode; if ($s) { Row @{ kind = 'service'; name = $n; state = $s.State; start = $s.StartMode } } }
      }
      'reboot' {
        foreach ($k in "$cv\Component Based Servicing\RebootPending", "$cv\WindowsUpdate\Auto Update\RebootRequired") {
          $b = [Microsoft.Win32.RegistryKey]::OpenBaseKey($lm, 'Registry64'); $x = $b.OpenSubKey($k); $st = 'no-key'; if ($x) { $st = 'present'; $x.Close() }; $b.Close(); Row @{ hive = $lm; key = $k; state = $st }
        }
        $r = RegValues $lm "$cs\Control\Session Manager" @('PendingFileRenameOperations'); Row @{ hive = $lm; key = $r.key; name = $r.name; state = $r.state }
        Row @{ kind = 'boot'; time = Iso (Get-CimInstance Win32_OperatingSystem -Property LastBootUpTime).LastBootUpTime }
      }
    }
  }
  function win-task {
    $s = New-Object -ComObject Schedule.Service; $s.Connect(); $todo = New-Object Collections.Queue; $todo.Enqueue($s.GetFolder('\')); $seen = @{}
    while ($todo.Count) {
      $d = $todo.Dequeue(); foreach ($x in $d.GetFolders(1)) { $todo.Enqueue($x) }
      foreach ($t in $d.GetTasks(1)) {
        $seen[$t.Path.ToLower()] = 1; $x = Xml $t.Xml; if (-not $x) { Write-Error "task cannot be read: $($t.Path)"; Row @{ path = $t.Path; state = 'unreadable' }; continue }; $p = $x.Task.Principals.Principal
        $acts = @(); foreach ($a in $x.Task.Actions.ChildNodes) { if ($a.LocalName -eq 'Exec') { $acts += ("$($a.Command) $($a.Arguments)").Trim() } elseif ($a.LocalName -eq 'ComHandler') { $acts += "com $($a.ClassId)" } else { $acts += $a.LocalName } }
        $f = "$env:SystemRoot\System32\Tasks$($t.Path)"; $m = ''; $c = ''; $h = ''
        $m, $c = Times $f; if ($m) { $h = HashOf $f }
        $last = ''; if ($t.LastRunTime -gt [datetime]'2000-01-01') { $last = Iso $t.LastRunTime }
        New-Object PSObject -Property ([ordered]@{ path = $t.Path; enabled = $t.Enabled; state = $t.State; account = "$($p.UserId)$($p.GroupId)"; level = "$($p.RunLevel)"; author = "$($x.Task.RegistrationInfo.Author)"; actions = ($acts -join ' ; '); triggers = (@($x.Task.Triggers.ChildNodes | ForEach-Object { $_.LocalName }) -join ' '); hidden = "$($x.Task.Settings.Hidden)"; last_run = $last; file_modified = $m; file_created = $c; sha256 = $h })
      }
    }
    # a definition file, or an entry of the task cache, that the service does not show
    foreach ($f in (Walk "$env:SystemRoot\System32\Tasks" 8 5000 ([datetime]::MinValue))) { if ($f.state -ne 'present') { $f; continue }; $n = $f.path.Substring("$env:SystemRoot\System32\Tasks".Length); if ($f.state -eq 'present' -and -not $seen[$n.ToLower()]) { Row @{ path = $n; state = 'file-only'; file_modified = $f.modified; file_created = $f.created; sha256 = (HashOf $f.path) } } }
    $tree = 'SOFTWARE\Microsoft\Windows NT\CurrentVersion\Schedule\TaskCache\Tree'; $todo.Enqueue('')
    while ($todo.Count) {
      $k = $todo.Dequeue(); foreach ($x in (SubKeys 'LocalMachine' "$tree$k")) { $todo.Enqueue("$k\$x") }
      if ($k) { $v = @{}; foreach ($r in (RegValues 'LocalMachine' "$tree$k" @('Id', 'SD'))) { $v["$($r.name)"] = $r.state }; if ($v.Id -eq 'present' -and -not $seen[$k.ToLower()]) { Row @{ path = $k; state = 'cache-only'; descriptor = $v.SD } } elseif ($v.Id -eq 'present' -and $v.SD -ne 'present') { Row @{ path = $k; state = 'no-descriptor' } } }
    }
  }
  function win-wmi {
    foreach ($ns in 'root/subscription', 'root/default', 'root/cimv2') {
      foreach ($c in '__EventFilter', '__EventConsumer', '__FilterToConsumerBinding') {
        try { $all = Get-CimInstance -Namespace $ns -ClassName $c -ErrorAction Stop } catch { if ("$($_.Exception.NativeErrorCode)" -notmatch 'InvalidClass|InvalidNamespace|NotFound') { Write-Error $_ }; continue }
        foreach ($i in $all) { Row @{ namespace = $ns; class = "$($i.CimClass.CimClassName)"; name = "$($i.Name)"; query = "$($i.Query)"; command = "$($i.CommandLineTemplate)$($i.ExecutablePath)"; script = "$($i.ScriptText)$($i.ScriptFileName)"; filter = "$($i.Filter.Name)"; consumer = "$($i.Consumer.Name)" } }
      }
    }
  }
  function win-fw([string]$q) {
    if ($q -eq 'state') {
      foreach ($p in (Get-NetFirewallProfile -PolicyStore ActiveStore)) { Row @{ kind = 'profile'; name = "$($p.Name)"; enabled = "$($p.Enabled)"; inbound = "$($p.DefaultInboundAction)"; outbound = "$($p.DefaultOutboundAction)"; local_rules = "$($p.AllowLocalFirewallRules)"; log_blocked = "$($p.LogBlocked)"; log_file = "$($p.LogFileName)" } }
      if ("$((Get-CimInstance Win32_Service -Filter "Name='netprofm'" -Property State).State)" -eq 'Running') { foreach ($p in (Get-NetConnectionProfile)) { Row @{ kind = 'network'; name = "$($p.InterfaceAlias)"; category = "$($p.NetworkCategory)" } } }        # the question would start that service
      foreach ($n in 'MpsSvc', 'BFE') { $s = Get-CimInstance Win32_Service -Filter "Name='$n'" -Property Name, State, StartMode; Row @{ kind = 'service'; name = $n; state = "$($s.State)"; start = "$($s.StartMode)" } }
    } else {
      # both stores as they are kept: one value a rule, without a query for each rule
      foreach ($k in 'SYSTEM\CurrentControlSet\Services\SharedAccess\Parameters\FirewallPolicy\FirewallRules', 'SOFTWARE\Policies\Microsoft\WindowsFirewall\FirewallRules') { RegValues 'LocalMachine' $k $null }
    }
  }
  function win-defender([string]$q) {
    # Asked by class: where Defender was taken off, its commands may still be there and fail in words of the language of the host.
    $c = 'MSFT_MpPreference'; if ($q -eq 'state') { $c = 'MSFT_MpComputerStatus' }
    try { $s = Get-CimInstance -Namespace root/Microsoft/Windows/Defender -ClassName $c -ErrorAction Stop } catch { if ("$($_.Exception.NativeErrorCode)" -match 'InvalidClass|InvalidNamespace|NotFound') { Stop-Step 'absent' }; throw }
    if ($q -eq 'state') {
      Row @{ kind = 'defender'; mode = "$($s.AMRunningMode)"; service = $s.AMServiceEnabled; realtime = $s.RealTimeProtectionEnabled; behaviour = $s.BehaviorMonitorEnabled; tamper = "$($s.IsTamperProtected)"; signatures = Iso $s.AntivirusSignatureLastUpdated; version = "$($s.AMProductVersion)" }
      try { foreach ($p in (Get-CimInstance -Namespace root/SecurityCenter2 -ClassName AntiVirusProduct -ErrorAction Stop)) { Row @{ kind = 'product'; name = $p.displayName; state = $p.productState } } } catch { }
    } else {
      $p = $s
      foreach ($k in 'ExclusionPath', 'ExclusionExtension', 'ExclusionProcess', 'ExclusionIpAddress') { foreach ($v in @($p.$k)) { if ($v) { Row @{ kind = $k; value = "$v" } } } }
      foreach ($k in 'DisableRealtimeMonitoring', 'DisableBehaviorMonitoring', 'DisableIOAVProtection', 'DisableScriptScanning', 'MAPSReporting', 'SubmitSamplesConsent') { Row @{ kind = 'setting'; name = $k; value = "$($p.$k)" } }
    }
  }
  function win-hotfix {
    # from the servicing records in the registry: the class Win32_QuickFixEngineering starts the servicing service
    $k = 'SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\Packages'; $seen = @{}
    foreach ($n in (SubKeys 'LocalMachine' $k)) {
      if ($n -notmatch '\APackage_(?:\d+_)?for_(KB\d+|RollupFix)~[^~]*~[^~]*~[^~]*~(.+)\z') { continue }
      $id = $Matches[1]; $v = $Matches[2]; if ($seen["$id $v"]) { continue }; $seen["$id $v"] = 1
      $x = @{}; foreach ($r in (RegValues 'LocalMachine' "$k\$n" @('CurrentState', 'InstallTimeHigh', 'InstallTimeLow'))) { $x["$($r.name)"] = $r.value }
      $t = ''; try { $t = Iso ([datetime]::FromFileTimeUtc(([long]$x.InstallTimeHigh -shl 32) -bor ([long]$x.InstallTimeLow -band 4294967295L))) } catch { }
      Row @{ id = $id; version = $v; state = "$($x.CurrentState)"; installed = $t }
    }
  }
  function win-program {
    $k = 'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall'
    foreach ($v in '64', '32') { foreach ($s in (SubKeys 'LocalMachine' $k $v)) { $x = @{}; foreach ($r in (RegValues 'LocalMachine' "$k\$s" @('DisplayName', 'DisplayVersion', 'Publisher', 'InstallDate', 'InstallLocation') $v)) { $x["$($r.name)"] = $r.value }; if ($x.DisplayName) { New-Object PSObject -Property ([ordered]@{ name = $x.DisplayName; version = "$($x.DisplayVersion)"; publisher = "$($x.Publisher)"; installed = "$($x.InstallDate)"; place = "$($x.InstallLocation)"; view = $v }) } } }
  }
  function win-volume {
    foreach ($d in (Get-CimInstance Win32_LogicalDisk)) { Row @{ kind = 'volume'; name = $d.DeviceID; type = $d.DriveType; filesystem = "$($d.FileSystem)"; serial = "$($d.VolumeSerialNumber)"; bytes = $d.Size; free = $d.FreeSpace; label = "$($d.VolumeName)" } }
    # asking for shadow copies starts the service that keeps them: asked only where it runs already
    if (@(Get-CimInstance Win32_Service -Filter "(Name='VSS' OR Name='swprv') AND State='Running'" -Property Name).Count -lt 2) { Row @{ kind = 'shadow-copy'; state = 'not-read'; why = 'service not running' }; return }        # with one of the two at rest the question would start it
    foreach ($s in (Get-CimInstance Win32_ShadowCopy -ErrorAction SilentlyContinue)) { Row @{ kind = 'shadow-copy'; name = $s.ID; created = Iso $s.InstallDate; volume = $s.VolumeName } }
  }
  function win-share { foreach ($s in (Get-CimInstance Win32_Share)) { Row @{ kind = 'share'; name = $s.Name; path = "$($s.Path)"; type = "$($s.Type)" } } }
  function win-resolve {
    foreach ($r in (Get-DnsClientCache)) { Row @{ kind = 'dns-cache'; name = $r.Entry; type = "$($r.Type)"; data = "$($r.Data)" } }
  }
  function win-route {
    foreach ($r in (Get-NetRoute)) { Row @{ kind = 'route'; to = $r.DestinationPrefix; via = $r.NextHop; interface = $r.InterfaceAlias } }
    foreach ($n in (Get-NetNeighbor | Where-Object { "$($_.State)" -ne 'Unreachable' -and "$($_.State)" -ne 'Permanent' })) { Row @{ kind = 'neighbour'; address = $n.IPAddress; mac = $n.LinkLayerAddress; state = "$($n.State)" } }
  }
  function win-hosts {
    $p = "$env:SystemRoot\System32\drivers\etc\hosts"; FileRow $p $true
    foreach ($l in (Lines $p)) { if ($l -match '\A\s*[^#\s]') { Row @{ kind = 'entry'; path = $p; setting = $l.Trim() } } }
    foreach ($st in 'Root', 'AuthRoot', 'CA') { foreach ($c in (Get-ChildItem "Cert:\LocalMachine\$st")) { if ($c.Thumbprint) { Row @{ kind = 'certificate'; store = $st; thumbprint = $c.Thumbprint; subject = $c.Subject; issuer = $c.Issuer; from = Iso $c.NotBefore; to = Iso $c.NotAfter } } } }
  }
  function win-temp {
    $since = [datetime]::MinValue
    foreach ($d in @("$env:SystemRoot\Temp", "$env:PUBLIC", "$env:SystemDrive\PerfLogs") + @(Profiles | ForEach-Object { "$($_.path)\AppData\Local\Temp"; "$($_.path)\Downloads" })) { if (Here $d) { Walk $d 2 1500 $since } }
    if (Test-Path -LiteralPath $env:ProgramData) { Walk $env:ProgramData 0 500 $since }
  }
  function win-history {
    foreach ($p in (Profiles)) {
      foreach ($f in 'ConsoleHost_history.txt', 'Windows PowerShell ISE Host_history.txt') {
        $h = "$($p.path)\AppData\Roaming\Microsoft\Windows\PowerShell\PSReadLine\$f"
        if (-not (Here $h)) { continue }
        $r = FileRow $h $false; $r | Add-Member NoteProperty kind 'file'; $r | Add-Member NoteProperty sid $p.sid; $r
        $n = 0; foreach ($l in (Lines $h)) { $n++; if ($n -gt 20000) { Row @{ path = $h; state = 'cut'; rows = 20000 }; break }; Row @{ kind = 'line'; path = $h; line = $n; text = $l } }
      }
    }
  }
  function win-sshkey {
    $all = @("$env:ProgramData\ssh\administrators_authorized_keys") + @(Profiles | ForEach-Object { "$($_.path)\.ssh\authorized_keys" })
    foreach ($p in $all) {
      if (-not (Here $p)) { continue }
      $r = FileRow $p $true; $r | Add-Member NoteProperty kind 'file'; $r
      foreach ($l in (Lines $p)) {
        if ($l -match '(?:\A|\s)(ssh-\S+|ecdsa-\S+|sk-\S+)\s+([A-Za-z0-9+/=]+)') {
          $type = $Matches[1]; $h = New-Object Security.Cryptography.SHA256CryptoServiceProvider
          try { Row @{ kind = 'key'; path = $p; type = $type; fingerprint = 'SHA256:' + ([Convert]::ToBase64String($h.ComputeHash([Convert]::FromBase64String($Matches[2]))).TrimEnd('=')) } } catch { }
        }
      }
    }
  }
  function win-log {
    foreach ($n in 'Security', 'System', 'Application', 'Setup', 'Windows PowerShell', 'Microsoft-Windows-PowerShell/Operational', 'Microsoft-Windows-Sysmon/Operational', 'Microsoft-Windows-TaskScheduler/Operational', 'Microsoft-Windows-TerminalServices-LocalSessionManager/Operational',
      'Microsoft-Windows-TerminalServices-RemoteConnectionManager/Operational', 'Microsoft-Windows-Windows Defender/Operational', 'Microsoft-Windows-Windows Firewall With Advanced Security/Firewall', 'Microsoft-Windows-WMI-Activity/Operational', 'Microsoft-Windows-Bits-Client/Operational', 'Microsoft-Windows-WinRM/Operational', 'OpenSSH/Operational') {
      try { $l = Get-WinEvent -ListLog $n -ErrorAction Stop } catch { if ($_.FullyQualifiedErrorId -match 'NoMatchingLogsFound') { Row @{ log = $n; state = 'absent' } } else { Write-Error $_; Row @{ log = $n; state = 'unreadable' } }; continue }
      $o = ''; $w = ''
      try { $o = Iso (Get-WinEvent -LogName $n -MaxEvents 1 -Oldest -ErrorAction Stop).TimeCreated; $w = Iso (Get-WinEvent -LogName $n -MaxEvents 1 -ErrorAction Stop).TimeCreated } catch { }
      New-Object PSObject -Property ([ordered]@{ log = $n; state = 'present'; enabled = $l.IsEnabled; mode = "$($l.LogMode)"; bytes = $l.FileSize; most = $l.MaximumSizeInBytes; records = $l.RecordCount; full = "$($l.IsLogFull)"; oldest = $o; newest = $w; path = [Environment]::ExpandEnvironmentVariables($l.LogFilePath) })
    }
    foreach ($f in (Walk "$env:SystemRoot\System32\winevt\Logs" 0 2000 ([datetime]::MinValue))) { if ($f.path -match '\\Archive-') { $f | Add-Member NoteProperty kind 'archived' -PassThru } }
  }
  function win-event([string]$q, [datetime]$since) {
    switch ($q) {
      'logon' {
        # filtered by the log itself: service and system logons are most of a Security log and say little here
        $t = "TimeCreated[@SystemTime>='$($since.ToString("yyyy-MM-dd'T'HH:mm:ss'.000Z'", $Inv))']"
        # failed and explicit logons first: a busy server has far more of the others
        EventRows 'Security' 8000 "*[System[(EventID=4625 or EventID=4648) and $t]]"
        EventRows 'Security' 8000 "*[System[EventID=4624 and $t] and EventData[Data[@Name='LogonType']!='5' and Data[@Name='LogonType']!='0']]"
      }
      'change' { EventRows @{ LogName = 'Security'; Id = 1102, 4697, 4698, 4699, 4700, 4702, 4719, 4720, 4722, 4724, 4725, 4726, 4728, 4732, 4738, 4740, 4756, 4781, 4946, 4947, 4948, 4950; StartTime = $since } 20000 }
      'system' { EventRows @{ LogName = 'System'; ProviderName = 'Service Control Manager'; Id = 7045, 7040; StartTime = $since } 5000; EventRows @{ LogName = 'System'; Id = 104, 6005, 6006, 6008, 1074; StartTime = $since } 2000 }
      'clock' { EventRows @{ LogName = 'System'; ProviderName = 'Microsoft-Windows-Kernel-General'; Id = 1; StartTime = $since } 2000 }
      'rdp' { EventRows @{ LogName = 'Microsoft-Windows-TerminalServices-LocalSessionManager/Operational'; Id = 21, 22, 24, 25; StartTime = $since } 5000
        try { EventRows @{ LogName = 'Microsoft-Windows-TerminalServices-RemoteConnectionManager/Operational'; Id = 1149; StartTime = $since } 5000 } catch { if ("$_" -notmatch 'LHA:absent') { throw } } }
      'malware' { EventRows @{ LogName = 'Microsoft-Windows-Windows Defender/Operational'; Id = 1006, 1007, 1013, 1116, 1117, 5001, 5007, 5010, 5012; StartTime = $since } 5000 }
      'script' { EventRows @{ LogName = 'Microsoft-Windows-PowerShell/Operational'; Id = 4104; StartTime = $since } 3000 }
    }
  }
  function win-changed([datetime]$since) {
    foreach ($d in "$env:SystemRoot\System32", "$env:SystemRoot\SysWOW64", $env:SystemRoot) { $deep = 0; if ($d -match 'System32\z') { $deep = 1 }; if (Here $d) { Walk $d $deep 5000 $since } }
    foreach ($d in $env:ProgramFiles, ${env:ProgramFiles(x86)}, $env:ProgramData) { if ($d -and (Here $d)) { Walk $d 4 5000 $since } }
    foreach ($p in (Profiles)) { if (Here $p.path) { Walk $p.path 3 3000 $since } }
  }
  # one named file, or a folder and what lies in it: times, owner, rights and hash; the content is never read out
  function win-path([string]$path) {
    if (-not (Near $path)) { Stop-Step 'refused (not-local)' }
    function Rights([string]$p, [bool]$dir) { try { if ($dir) { $a = [IO.Directory]::GetAccessControl($p) } else { $a = [IO.File]::GetAccessControl($p) }; Row @{ kind = 'rights'; path = $p; owner = $a.GetOwner([Security.Principal.SecurityIdentifier]).Value; access = $a.GetSecurityDescriptorSddlForm('Access') } } catch { Row @{ kind = 'rights'; path = $p; state = 'unread' } } }
    $d = New-Object IO.DirectoryInfo($path)
    if (-not $d.Exists) { $r = FileRow $path $true; $r | Add-Member NoteProperty kind 'file'; $r; if ($r.state -eq 'present') { Rights $path $false }; return }
    Row @{ kind = 'folder'; path = $path; state = 'present'; created = Iso $d.CreationTimeUtc; modified = Iso $d.LastWriteTimeUtc; attributes = "$($d.Attributes)" }; Rights $path $true
    if ($d.Attributes -band [IO.FileAttributes]::ReparsePoint) { return }
    $n = 0; foreach ($f in (Walk $path 2 3000 ([datetime]::MinValue))) { $n++; if ($f.state -eq 'present' -and $n -le 400) { $f | Add-Member NoteProperty sha256 (HashOf $f.path 16777216) }; $f }
  }
  function win-iis([string]$q, [datetime]$since) {
    $conf = "$env:SystemRoot\System32\inetsrv\config\applicationHost.config"
    if (-not (Test-Path -LiteralPath $conf)) { Stop-Step 'absent' }
    $x = New-Object Xml.XmlDocument; $x.XmlResolver = $null; $r = "$env:SystemRoot\System32\inetsrv\config\redirection.config"
    if (Test-Path -LiteralPath $r) { $x.Load($r); if ("$($x.configuration.configurationRedirection.enabled)" -eq 'true') { Stop-Step 'refused (not-local)' } }
    $x.Load($conf); $h = $x.configuration.'system.applicationHost'; $sites = @($h.sites.site)
    $def = "$($h.sites.siteDefaults.logFile.directory)"
    $roots = @(); foreach ($s in $sites) { foreach ($a in @($s.application)) { foreach ($v in @($a.virtualDirectory)) { if ($v.physicalPath) { $roots += New-Object PSObject -Property @{ site = $s.name; app = $a.path; pool = "$($a.applicationPool)"; vdir = $v.path; path = [Environment]::ExpandEnvironmentVariables($v.physicalPath) } } } } }
    switch ($q) {
      'config' {
        FileRow $conf $true
        foreach ($s in $sites) { foreach ($b in @($s.bindings.binding)) { Row @{ kind = 'binding'; site = $s.name; protocol = $b.protocol; binding = $b.bindingInformation } }; $l = "$($s.logFile.directory)"; if (-not $l) { $l = $def }; Row @{ kind = 'site'; site = $s.name; number = $s.id; log = [Environment]::ExpandEnvironmentVariables($l) } }
        foreach ($r in $roots) { Row @{ kind = 'root'; site = $r.site; app = $r.app; pool = $r.pool; vdir = $r.vdir; path = $r.path } }
        foreach ($p in @($h.applicationPools.add)) { if ($p.name) { Row @{ kind = 'pool'; name = $p.name; identity = "$($p.processModel.identityType)"; account = "$($p.processModel.userName)"; runtime = "$($p.managedRuntimeVersion)" } } }
        foreach ($m in @($x.SelectNodes('//globalModules/add'))) { Row @{ kind = 'module'; name = $m.name; image = $m.image; sha256 = (HashOf ([Environment]::ExpandEnvironmentVariables($m.image))) } }
        foreach ($m in @($x.SelectNodes('//isapiFilters/filter'))) { Row @{ kind = 'filter'; name = $m.name; image = $m.path } }
        foreach ($m in @($x.SelectNodes('//handlers/add'))) { Row @{ kind = 'handler'; name = $m.name; path = $m.path; image = "$($m.scriptProcessor)"; type = "$($m.type)" } }
      }
      'content' {
        $seen = @{}
        foreach ($r in $roots) {
          if ($seen[$r.path] -or (Near $r.path) -and -not (Test-Path -LiteralPath $r.path)) { continue }; $seen[$r.path] = 1
          foreach ($f in (Walk $r.path 12 20000 ([datetime]::MinValue) '\.(aspx?|ashx|asmx|asax|ascx|asa|cer|cdx|php\d?|phtml|jspx?|pl|pm|cgi|exe|dll|ps1|bat|cmd|vbs|js|hta|config|soap|svc|shtml?|stm)\z')) { if ($f.state) { if ($f.state -eq 'present') { $f | Add-Member NoteProperty sha256 (HashOf $f.path 16777216) }; $f | Add-Member NoteProperty site $r.site -PassThru }
            if ($f.state -eq 'present' -and $f.path -match '\\web\.config\z' -and $f.bytes -lt 1048576) {
              # only what names a program: a settings file also holds passwords
              $c = $null; try { $c = Xml ([IO.File]::ReadAllText($f.path)) } catch { }; if (-not $c) { Write-Error "cannot be read as XML: $($f.path)"; continue }
              foreach ($n in @($c.SelectNodes('//handlers/add')) + @($c.SelectNodes('//modules/add')) + @($c.SelectNodes('//httpHandlers/add')) + @($c.SelectNodes('//httpModules/add'))) { Row @{ kind = 'webconfig'; file = $f.path; part = $n.ParentNode.LocalName; name = "$($n.GetAttribute('name'))"; path = "$($n.GetAttribute('path'))"; type = "$($n.GetAttribute('type'))"; image = "$($n.GetAttribute('scriptProcessor'))" } }
            } }
        }
        foreach ($d in (Get-ChildItem -Path "$env:SystemRoot\Microsoft.NET\Framework*\v*\Temporary ASP.NET Files" -ErrorAction SilentlyContinue)) { foreach ($f in (Walk $d.FullName 5 3000 ([datetime]::MinValue))) { $f | Add-Member NoteProperty kind 'compiled' -PassThru } }
      }
      'logs' { $seen = @{}; foreach ($s in $sites) { $l = "$($s.logFile.directory)"; if (-not $l) { $l = $def }; $d = [Environment]::ExpandEnvironmentVariables($l); foreach ($n in "$d\W3SVC$($s.id)") { if (-not $seen[$n] -and (Here $n)) { $seen[$n] = 1; foreach ($f in (Walk $n 0 3000 ([datetime]::MinValue))) { $f | Add-Member NoteProperty site $s.name -PassThru } } } } }
      'requests' {
        # who asked for what, counted: one row for a method, a path and a status. The query is not kept, only whether it looks like an attack.
        $odd = New-Object Text.RegularExpressions.Regex('\.\./|\.\.\\|%2e%2e|%00|union[+%\s].*select|cmd(\.exe|=)|powershell|xp_cmdshell|/etc/passwd|<script|%3cscript|base64', 'IgnoreCase,Compiled'); $left = 268435456; $seen = @{}
        foreach ($s in $sites) {
          $l = "$($s.logFile.directory)"; if (-not $l) { $l = $def }; $d = "$([Environment]::ExpandEnvironmentVariables($l))\W3SVC$($s.id)"
          if ($seen[$d] -or -not (Here $d)) { continue }; $seen[$d] = 1; $g = @{}; $gone = 0
          foreach ($f in (Walk $d 0 3000 $since '\.log\z' | Sort-Object modified -Descending)) {
            if ($f.state -ne 'present') { $f; continue }
            if ($f.bytes -gt $left) { Row @{ kind = 'left-out'; site = $s.name; path = $f.path; bytes = $f.bytes }; continue }; $left -= $f.bytes
            $r = New-Object IO.StreamReader((New-Object IO.FileStream($f.path, 'Open', 'Read', 'ReadWrite,Delete'))); $c = @{}
            while ($null -ne ($t = $r.ReadLine())) {
              if ($t.StartsWith('#')) { if ($t.StartsWith('#Fields: ')) { $c = @{}; $i = 0; foreach ($n in $t.Substring(9).Split(' ')) { $c[$n] = $i; $i++ } }; continue }
              $v = $t.Split(' '); if ($null -eq $c['cs-uri-stem'] -or $v.Count -lt $c.Count) { continue }
              $stem = $v[$c['cs-uri-stem']]; $st = ''; if ($null -ne $c['sc-status']) { $st = $v[$c['sc-status']] }; $m = $v[$c['cs-method']]
              $k = "$m $($stem.ToLower()) $st"; $o = $g[$k]
              if (-not $o) { if ($st -eq '404') { $gone++ }; if ($g.Count -ge 8000 -or $st -eq '404' -and $gone -gt 2000) { $k = "$m (other) $st"; $stem = '(other)'; $o = $g[$k] }; if (-not $o) { $o = @{ kind = 'request'; site = $s.name; method = $m; path = $stem; status = $st; count = 0; first = ''; last = ''; odd = 0; clients = @{}; odd_clients = @{}; odd_first = ''; odd_last = '' }; $g[$k] = $o } }
              $o.count++; $at = "$($v[$c['date']])T$($v[$c['time']])Z"; if (-not $o.first -or $at -lt $o.first) { $o.first = $at }; if ($at -gt $o.last) { $o.last = $at }
              $ask = $v[$c['cs-uri-stem']]; if ($null -ne $c['cs-uri-query']) { $ask += '?' + $v[$c['cs-uri-query']] }; $ip = ''; if ($null -ne $c['c-ip']) { $ip = $v[$c['c-ip']] }; if ($ip -and $o.clients.Count -lt 50) { $o.clients[$ip] = 1 }
              if ($odd.IsMatch($ask)) { $o.odd++; if (-not $o.odd_first -or $at -lt $o.odd_first) { $o.odd_first = $at }; if ($at -gt $o.odd_last) { $o.odd_last = $at }; if ($ip -and ($o.odd_clients[$ip] -or $o.odd_clients.Count -lt 50)) { $o.odd_clients[$ip]++ } }
            }
            $r.Close()
          }
          foreach ($o in $g.Values) { $o.clients = ($o.clients.Keys | Sort-Object) -join ' '; $o.odd_clients = ($o.odd_clients.Keys | Sort-Object | ForEach-Object { "$_=$($o.odd_clients[$_])" }) -join ' '; Row $o }
        }
      }
      'run' { foreach ($p in (Get-CimInstance Win32_Process -Filter "Name='w3wp.exe'" -Property ProcessId, CommandLine, CreationDate)) { $pool = ''; if ("$($p.CommandLine)" -match '-ap "([^"]+)"') { $pool = $Matches[1] }; Row @{ kind = 'worker'; pid = $p.ProcessId; pool = $pool; start = Iso $p.CreationDate }
          foreach ($c in (Get-CimInstance Win32_Process -Filter "ParentProcessId=$($p.ProcessId)" -Property ProcessId, Name, CreationDate)) { if ($c.CreationDate -ge $p.CreationDate) { Row @{ kind = 'child'; pid = $c.ProcessId; ppid = $p.ProcessId; name = $c.Name; start = Iso $c.CreationDate } } } } }
    }
  }
}
#endregion

#region output
$Top = 'b' + $T.nonce.Substring(0, 8) + '-' + $T.stage
$B = "$Out\$Top"
function OnlyAdmins([string]$dir) {
  $acl = [IO.Directory]::GetAccessControl($dir); $bad = @()
  foreach ($r in $acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier])) {
    if ("$($r.AccessControlType)" -eq 'Allow' -and 'S-1-5-32-544', 'S-1-5-18' -notcontains $r.IdentityReference.Value) { $bad += $r.IdentityReference.Value }
  }
  if ('S-1-5-32-544', 'S-1-5-18' -notcontains $acl.GetOwner([Security.Principal.SecurityIdentifier]).Value) { $bad += 'owner' }
  ($bad | Select-Object -Unique) -join ','
}
$Work = Split-Path -Parent $Out
$others = OnlyAdmins $Work
if ($others) { Fail "place: $Work is open to $others; make it with the lines of the step card" }
$sec = New-Object Security.AccessControl.DirectorySecurity
$sec.SetSecurityDescriptorSddlForm('O:BAD:P(A;OICI;FA;;;BA)(A;OICI;FA;;;SY)')
$drive = New-Object IO.DriveInfo($Out.Substring(0, 1))
$need = ([long]$T['max-out-kib'] + [long]$T['max-preserve-kib']) * 2048 + 209715200
if ($drive.AvailableFreeSpace -lt $need) { Fail "space: $([Math]::Floor($drive.AvailableFreeSpace / 1048576)) MiB free, $([Math]::Ceiling($need / 1048576)) MiB needed" }
foreach ($d in $Out, $B, "$B\raw", "$B\logs", "$Out\tmp") { [void][IO.Directory]::CreateDirectory($d, $sec) }
$env:TEMP = "$Out\tmp"; $env:TMP = "$Out\tmp"
$Info = New-Object IO.StreamWriter("$B\RUNINFO.txt", $false, [Text.Encoding]::ASCII); $Info.NewLine = "`n"; $Info.AutoFlush = $true
$Rec = New-Object IO.StreamWriter("$B\STEPS.tsv", $false, [Text.Encoding]::ASCII); $Rec.NewLine = "`n"; $Rec.AutoFlush = $true
function Note([string]$l) { $script:Info.WriteLine($l) }
function Say([string]$l) { [Console]::Out.WriteLine($l); $script:Info.WriteLine($l) }
#endregion

#region gates
$Table = @{}
$head = $null
foreach ($line in [IO.File]::ReadAllLines("$Kit\templates.tsv")) {
  $c = $line.Split("`t"); if (-not $head) { $head = $c; continue }
  $r = @{}; for ($i = 0; $i -lt $c.Count; $i++) { $r[$head[$i]] = $c[$i] }; $Table[$r.id] = $r
}
foreach ($s in $Steps) {
  if (-not $Table[$s.template]) { Fail "spec template $($s.template)" }
  foreach ($k in $s.param.Keys) { if ($k -eq 'path') { if ($Table[$s.template].params -ne 'target:path' -or $s.param.path -match '\\\.{1,2}(\\|\z)') { Fail "spec path of $($s.id)" }; continue }; if ($k -ne 'q' -or $Table[$s.template].params -notmatch ('\Aq:enum:(.*,)?' + [regex]::Escape($s.param[$k]) + '(,|\z)')) { Fail "spec value of $($s.id)" } }
}
$Clock = New-Object Diagnostics.Stopwatch; $Clock.Start()
Note "format=lha-bundle/1"
Note "kit-version=$($T['kit-version'])"; Note "runner-sha256=$(HashOf "$Kit\lha-collect.ps1")"; Note "kit-sha256=$($T.kit)"; Note "spec-sha256=$($T.spec)"; Note "plan=$($T.plan)"; Note "nonce=$($T.nonce)"; Note "stage=$($T.stage)"; Note "mode=$($T.mode)"
Note "pid=$PID"; Note "account=$(Esc $me.Name 100)"; Note "interpreter=powershell $($PSVersionTable.PSVersion) clr $($PSVersionTable.CLRVersion)"; Note "hash=sha256"
$hostName = [Environment]::MachineName; $dns = [Net.Dns]::GetHostName()
$same = 'no'; if ($T['expect-hostname'] -ieq $hostName -or $T['expect-hostname'] -ieq $dns) { $same = 'yes'; if ($T['expect-hostname'] -ieq $dns) { $hostName = $dns } }
Say "GATE hostname host=$(Esc $hostName 64) ticket=$($T['expect-hostname']) match=$same"
if ($same -ne 'yes') { Fail 'hostname' }
Say "GATE elevation elevated=yes sid=$($me.User.Value) account=$(Esc $me.Name 100)"
$pol = 'unknown'; try { $pol = "$(Get-ExecutionPolicy)" } catch { }
Say "GATE engine version=$($PSVersionTable.PSVersion) mode=FullLanguage policy=$pol"
$L = [Microsoft.Win32.RegistryKey]::OpenBaseKey('LocalMachine', 'Registry64')
function Val([string]$k, [string]$n) { $x = $script:L.OpenSubKey($k); if ($x) { $v = $x.GetValue($n); $x.Close(); $v } }
$halt = 'no'; $c = Val 'SYSTEM\CurrentControlSet\Control\Lsa' 'CrashOnAuditFail'; if ($c -and [int]$c -gt 0) { $halt = 'yes' }
Say "GATE audit-fail halt=$halt"
if ($halt -eq 'yes' -and $Many.declared -notcontains 'audit-halt:yes') { Fail 'audit-fail: this host stops when it cannot write its Security log' }
$ar = 0; if (Val 'SOFTWARE\Microsoft\Command Processor' 'AutoRun') { $ar = 1 }
$dbg = 0; foreach ($p in 'powershell.exe', 'wevtutil.exe', 'auditpol.exe', 'conhost.exe', 'cmd.exe') { if (Val "SOFTWARE\Microsoft\Windows NT\CurrentVersion\Image File Execution Options\$p" 'Debugger') { $dbg++ } }
$ai = 0; if ((Val 'SOFTWARE\Microsoft\Windows NT\CurrentVersion\Windows' 'AppInit_DLLs') -and [int](Val 'SOFTWARE\Microsoft\Windows NT\CurrentVersion\Windows' 'LoadAppInit_DLLs')) { $ai = 1 }
$ac = 0; $x = $L.OpenSubKey('SYSTEM\CurrentControlSet\Control\Session Manager\AppCertDLLs'); if ($x) { $ac = $x.ValueCount; $x.Close() }
Say "GATE inject autorun=$ar debugger=$dbg appinit=$ai appcert=$ac"
$n = 'unknown'; try { $n = @(Get-CimInstance Win32_LogonSession -Filter 'LogonType=2 or LogonType=10 or LogonType=11' -OperationTimeoutSec 30).Count } catch { }
Say "GATE sessions total=$n other=unknown waiting=unknown"
$cpus = [Environment]::ProcessorCount
function Load {
  # from the time the idle process had in one second; the classes for performance figures can start a service
  try {
    $q = { [double](Get-CimInstance Win32_Process -Filter 'ProcessId=0' -Property KernelModeTime -OperationTimeoutSec 15).KernelModeTime }
    $a = & $q; $w = [Diagnostics.Stopwatch]::StartNew(); Start-Sleep -Milliseconds 1000; $b = & $q; $s = $w.Elapsed.TotalSeconds
    $o = Get-CimInstance Win32_OperatingSystem -Property FreePhysicalMemory, TotalVisibleMemorySize -OperationTimeoutSec 15
    @{ pct = [Math]::Max(0, [Math]::Min(100, [int](100 - ($b - $a) / ($s * 100000 * $cpus)))); free = [long]$o.FreePhysicalMemory; total = [long]$o.TotalVisibleMemorySize }
  } catch { $null }
}
function Over($l) {
  $a = $l.pct -gt [int]$script:T['max-load-pct']; $m = ($l.free * 100 / $l.total) -lt [int]$script:T['min-mem-avail-pct'] -and $l.free -lt 1048576
  if ($a -and $m) { 'both' } elseif ($a) { 'load' } elseif ($m) { 'mem' } else { 'none' }
}
$l = Load
if (-not $l) { Say 'GATE load not-measured' } else { Say ("GATE load cpus={0} load1={1} load-pct={2} mem-avail-kib={3} mem-total-kib={4} over={5}" -f $cpus, ($l.pct * $cpus / 100).ToString('0.00', $Inv), $l.pct, $l.free, $l.total, (Over $l)) }
if ($l -and [int]$T['stop-load-pct'] -gt 0 -and $l.pct -gt [int]$T['stop-load-pct']) { Fail 'host-busy' }
Say "GATE place dir=$Work others=none type=$($drive.DriveFormat)"
$proc = [Diagnostics.Process]::GetCurrentProcess(); $low = 'not-lowered'; try { $proc.PriorityClass = 'BelowNormal'; $low = 'lowered' } catch { }
Note "priority cpu=$low io=not-lowered nice-back=not-due"
Say (HostClock)
Say "END BY: $(Iso ([DateTime]::UtcNow)) + $([int]$T['max-wall'] + 420) s"
$at = Iso ([DateTime]::UtcNow); $br = 'outside'; if ($at -ge $T.built -and $at -le $T['not-after']) { $br = 'inside' }
Say "GATE clock bracket=$br host=$at uptime=$([Math]::Floor([Diagnostics.Stopwatch]::GetTimestamp() / $Freq))"
#endregion

#region engine
$Seq = 0; $OutKib = 0; $KeepKib = 0; $Starts = 0; $Waited = 0; $Skipped = @(); $LeftOut = @(); $Tally = [ordered]@{}; $Runs = $null; $Seen = @{}
$Since = [datetime]::ParseExact($T['preserve-since'], "yyyy-MM-dd'T'HH:mm:ss'Z'", $Inv, 'AssumeUniversal,AdjustToUniversal')
function Fresh {
  $script:Runs = [RunspaceFactory]::CreateRunspace(); $script:Runs.Open()
  $p = [PowerShell]::Create(); $p.Runspace = $script:Runs; [void]$p.AddScript($script:Library.ToString(), $false); [void]$p.Invoke(); $p.Dispose()
}
function Begin1($id, $part, $tpl, $serves, $limit) { $script:Rec.WriteLine("B`t$script:Seq`t$id`t$part`t$tpl`t$serves`t$(Up)`t$([Math]::Floor($script:Clock.Elapsed.TotalSeconds))`t-`t-`t$limit") }
function End1($id, $part, $status, $code, $note) {
  if (-not $note) { $note = '-' }
  $script:Rec.WriteLine("E`t$script:Seq`t$id`t$part`t$status`t$code`t-`t-`t-`t-`t$(Up)`t$([Math]::Floor($script:Clock.Elapsed.TotalSeconds))`t$note`tutf-8")
  $script:Tally[$status] = 1 + [int]$script:Tally[$status]
}
function Left { [int]$script:T['max-wall'] - $script:Clock.Elapsed.TotalSeconds }
# a step that can be heavy waits for a quieter host, for as long as the ticket allows in all
function Quiet {
  while ($true) {
    $l = Load; if (-not $l) { return $true }; $o = Over $l; if ($o -eq 'none') { return $true }
    if ($script:Waited -ge [int]$script:T['max-load-wait'] -or (Left) -lt 60) { return $false }
    [Console]::Out.WriteLine("WAIT load $o load-pct=$($l.pct)"); Start-Sleep -Seconds 10; $script:Waited += 10
  }
}
function Run-Step($s) {
  $script:Seq++; $id = $s.id; $row = $script:Table[$s.template]; $cap = [int]$row.cap_kib; $most = [int]$row.deadline
  $room = [int]$script:T['max-out-kib'] - $script:OutKib
  if ((Left) -lt 15 -or $room -lt 64) { Begin1 $id 0 $s.template $s.serves '-'; End1 $id 0 'skipped (budget)' '-' ''; return }
  if ($row.heavy -ne 'no' -and -not (Quiet)) { Begin1 $id 0 $s.template $s.serves '-'; End1 $id 0 'skipped (load)' '-' ''; $script:Skipped += $id; return }
  if ($cap -gt $room) { $cap = $room }; if ($most -gt (Left)) { $most = [int](Left) }
  Begin1 $id 0 $s.template $s.serves $cap
  $p = [PowerShell]::Create(); $p.Runspace = $script:Runs; [void]$p.AddCommand($s.template)
  foreach ($k in $s.param.Keys) { [void]$p.AddParameter($k, $s.param[$k]) }
  $from = ''; if ('win-event', 'win-changed' -contains $s.template -or $s.param.q -eq 'requests') { [void]$p.AddParameter('since', $script:Since); $from = "since=$($script:T['preserve-since'].Substring(0, 10))" }
  $status = 'collected'; $note = ''; $err = ''; $size = 0; $rows = 0; $n = 0; $short = 0; $keep = New-Object Collections.ArrayList; $wants = $id -match '\A(pre|epi)-(svc|drivers|net)\z'
  $f = New-Object IO.StreamWriter("$script:B\raw\$id.out", $false, $script:Utf8); $f.NewLine = "`n"
  $in = New-Object 'Management.Automation.PSDataCollection[psobject]'; $in.Complete(); $all = New-Object 'Management.Automation.PSDataCollection[psobject]'
  # rows are written while the step runs: what came before a timeout or an error is kept, and memory stays small
  $h = $p.BeginInvoke($in, $all); $end = $script:Clock.Elapsed.TotalSeconds + $most; $halt = ''
  while ($true) {
    $last = $h.AsyncWaitHandle.WaitOne(100)
    foreach ($o in $all.ReadAll()) {
      if ($null -eq $o -or $halt) { continue }
      $j = ConvertTo-Json -InputObject $o -Compress -Depth 3; $k = $script:Utf8.GetByteCount($j) + 1
      if ($size + $k -gt $cap * 1024 - 1) { $halt = 'truncated'; continue }
      $f.WriteLine($j); $size += $k; $rows++; if ($wants) { [void]$keep.Add($o) }
      if ('cut', 'too-deep' -contains "$($o.state)" -or "$($o.kind)" -eq 'left-out' -or $s.template -eq 'win-iis' -and 'link', 'not-local' -contains "$($o.state)") { $short++ } elseif ("$($o.state)" -eq 'unread') { $n++ }
    }
    if ($last -or $halt) { break }
    if ($script:Clock.Elapsed.TotalSeconds -ge $end) { $halt = 'timeout' }
  }
  if ($halt) { $status = $halt; $stop = $p.BeginStop($null, $null); if (-not $stop.AsyncWaitHandle.WaitOne(10000)) { $note = "left-running pid=$PID"; $status = 'timeout' } }
  else {
    try { [void]$p.EndInvoke($h) } catch {
      $e = $_.Exception; while ($e.InnerException) { $e = $e.InnerException }
      if ($e.Message -match '\ALHA:(.+)\z') { $status = $Matches[1] }
      elseif ($e -is [UnauthorizedAccessException] -or $e.HResult -eq -2147024891) { $status = 'denied'; $err = $e.Message }
      elseif ($e -is [Management.Automation.CommandNotFoundException]) { $status = 'skipped (no-tool)'; $err = $e.Message }
      else { $status = 'failed'; $err = "$($e.GetType().Name): $($e.Message)" }
      if ($rows) { $status = 'truncated' }
    }
  }
  foreach ($x in $p.Streams.Error) { $n++; if ($n -le 50) { $m = "$($x.Exception.Message)"; $err += "`n" + $m.Substring(0, [Math]::Min($m.Length, 300)) } }
  $f.Close(); $script:OutKib += [int][Math]::Ceiling($size / 1024)
  if ($rows) { try { [void](HashOf "$script:B\raw\$id.out") } catch { $status = 'failed'; $err += "`nthe output was taken away or locked: $($_.Exception.Message)" } }
  if ($short) { $from = "$from runner-limit".Trim() }
  if ($status -eq 'collected') { if ($rows -eq 0) { $status = 'empty'; if ($n) { $status = 'failed' } } elseif ($n) { $note = "errors=$n" } }
  if ($from) { $note = "$from $note".Trim() }
  if ($rows -eq 0) { [IO.File]::Delete("$script:B\raw\$id.out") }
  if ($err) { [IO.File]::WriteAllText("$script:B\raw\$id.err", $err.Trim() + "`n", $script:Utf8) }
  End1 $id 0 $status '-' $note
  if ($status -eq 'timeout') { Fresh } else { $p.Dispose() }
  if ($wants) { $script:Seen[$id] = $keep }
}
# the two programs this file starts, by full path and with fixed words
function Run-Tool($s, [string]$program, [string[]]$words, [int]$part, [string]$to, [int]$most, [int]$cap) {
  $id = $s.id; $name = $id; if ($part) { $name = "$id-$part" }
  Begin1 $id $part $s.template $s.serves $cap; $script:Starts++
  [IO.File]::WriteAllText("$script:B\raw\$name.cmd", ((@("$script:Sys\$program") + $words) -join "`n") + "`n", $script:Utf8)
  $i = New-Object Diagnostics.ProcessStartInfo("$script:Sys\$program", (($words | ForEach-Object { if ($_ -match '[\s]') { '"' + $_ + '"' } else { $_ } }) -join ' '))
  $i.UseShellExecute = $false; $i.RedirectStandardOutput = $true; $i.RedirectStandardError = $true; $i.CreateNoWindow = $true; $i.WorkingDirectory = $script:Sys
  $p = [Diagnostics.Process]::Start($i); $o = $p.StandardOutput.ReadToEndAsync(); $e = $p.StandardError.ReadToEndAsync()
  if (-not $p.WaitForExit($most * 1000)) { try { $p.Kill() } catch { }; End1 $id $part 'timeout' '-' ''; return }
  $status = 'collected'; if ($p.ExitCode -ne 0) { $status = 'failed' }
  if ($to) { $size = 0; if ([IO.File]::Exists($to)) { $size = (New-Object IO.FileInfo($to)).Length } elseif ($status -eq 'collected') { $status = 'failed' }; $script:KeepKib += [int][Math]::Ceiling($size / 1024) }
  else { [IO.File]::WriteAllText("$script:B\raw\$name.out", $o.Result, $script:Utf8); $script:OutKib += [int][Math]::Ceiling($o.Result.Length / 1024) }
  if ($e.Result.Trim()) { [IO.File]::WriteAllText("$script:B\raw\$name.err", $e.Result, $script:Utf8) }
  End1 $id $part $status $p.ExitCode ''
}
# event logs are copied whole by the event log's own tool: first those this run writes into, then the others
function Keep-Logs($s) {
  $script:Seq++; $part = 0
  if ($script:T['central-logs'] -eq 'yes') { Begin1 $s.id 0 $s.template $s.serves '-'; End1 $s.id 0 'absent' '-' ''; return }
  foreach ($n in 'Security', 'Microsoft-Windows-PowerShell/Operational', 'Windows PowerShell', 'Microsoft-Windows-Windows Defender/Operational', 'System', 'Microsoft-Windows-TerminalServices-LocalSessionManager/Operational',
    'Microsoft-Windows-TerminalServices-RemoteConnectionManager/Operational', 'Microsoft-Windows-TaskScheduler/Operational', 'Microsoft-Windows-Sysmon/Operational', 'Microsoft-Windows-WMI-Activity/Operational', 'Application', 'Microsoft-Windows-WinRM/Operational', 'OpenSSH/Operational') {
    try { $l = Get-WinEvent -ListLog $n -ErrorAction Stop } catch { continue }
    if (-not $l.RecordCount) { continue }
    $part++; $kib = [int][Math]::Ceiling($l.FileSize / 1024)
    if ($kib -gt [int]$script:T['max-log-kib'] -or $kib -gt [int]$script:T['max-preserve-kib'] - $script:KeepKib -or (Left) -lt 60) {
      $why = 'budget'; if ($kib -gt [int]$script:T['max-log-kib']) { $why = 'over-max-log-kib' }
      $script:LeftOut += "LOG LEFT OUT: log=$n files=1 kib=$kib cause=$why"
      Begin1 $s.id $part $s.template $s.serves '-'; End1 $s.id $part 'skipped (budget)' '-' ''; continue
    }
    if (-not (Quiet)) { $script:LeftOut += "LOG LEFT OUT: log=$n files=1 kib=$kib cause=load"; Begin1 $s.id $part $s.template $s.serves '-'; End1 $s.id $part 'skipped (load)' '-' ''; $script:Skipped += $s.id; continue }
    Run-Tool $s 'wevtutil.exe' @('epl', $n, "$script:B\logs\$($s.id)-$part.evtx") $part "$script:B\logs\$($s.id)-$part.evtx" 300 ($kib + 1024)
  }
  if (-not $part) { Begin1 $s.id 0 $s.template $s.serves '-'; End1 $s.id 0 'absent' '-' '' }
}
function Fixed([string]$text) { foreach ($l in $text.Trim() -split "`r?`n") { $w = $l.Trim() -split ' '; $s = @{ id = $w[0]; template = $w[1]; serves = $w[2]; param = @{} }; if ($w[3]) { $s.param.q = $w[3].Substring(2) }; , $s } }
#endregion

#region run
$done = $false
try {
  $Seq++; Begin1 'run-kit-hash' 0 'win-self' 'B-01' 64
  [IO.File]::WriteAllText("$B\raw\run-kit-hash.out", (($KitList.Keys | Sort-Object | ForEach-Object { '{"path":"' + $_ + '","sha256":"' + $KitList[$_] + '"}' }) -join "`n") + "`n", $Utf8)
  End1 'run-kit-hash' 0 'collected' '-' ''
  Fresh
  $pre = Fixed @'
pre-clock win-clock B-02
pre-net win-net B-06 q=listen
pre-sessions win-session B-10
pre-ps win-proc B-12 q=list
pre-logs win-log B-63
pre-svc win-svc B-47
pre-drivers win-driver B-19
pre-accounts win-acct B-38
pre-autorun win-reg B-48 q=autorun
pre-agent win-defender B-55 q=state
'@
  foreach ($s in $pre) { Run-Step $s }
  $Seq++; Run-Tool @{ id = 'pre-audit'; template = 'win-audit'; serves = 'B-05' } 'auditpol.exe' @('/get', '/category:*', '/r') 0 '' 60 1024
  if ($T.mode -eq 'probe') { Keep-Logs @{ id = 'keep-logs'; template = 'win-export'; serves = 'B-65' } }
  foreach ($s in $Steps) { Run-Step $s }
  foreach ($s in (Fixed @'
epi-svc win-svc B-47
epi-drivers win-driver B-19
epi-net win-net B-06 q=listen
epi-clock win-clock B-02
'@)) { Run-Step $s }
  foreach ($k in 'svc', 'drivers') {
    $a = @{}; foreach ($o in $Seen["pre-$k"]) { $a["$($o.name)"] = "$($o.state)" }
    foreach ($o in $Seen["epi-$k"]) { $was = "$($a["$($o.name)"])"; if ($was -ne 'Running' -and "$($o.state)" -eq 'Running') { Say "side effect: epi-$k $(Esc $o.name 80) was=$was now=$($o.state)" } }
  }
  $done = $true
} catch { Say "INCOMPLETE: $(Esc "$($_.Exception.Message) line $($_.InvocationInfo.ScriptLineNumber)" 200)" }
if ($Runs) { $Runs.Close() }
foreach ($x in [IO.Directory]::GetFiles($B, '*', 'AllDirectories')) { if ($x -notmatch '\\(RUNINFO\.txt|STEPS\.tsv)\z') { try { [void](HashOf $x) } catch { $done = $false; Say "INCOMPLETE: a file of the output cannot be read, a security product may hold it: $(Esc $x.Substring($B.Length + 1) 80)" } } }
Say (HostClock)
Note "starts=$Starts"; Note "timer-starts=0"; Note "preserve-starts=0"; Note "out-kib=$($OutKib + $KeepKib)"; Note "load-waited=$Waited"
foreach ($k in $Tally.Keys) { Note "steps=$k $($Tally[$k])" }
foreach ($l in $LeftOut) { Say $l }
$line = "skipped (load): $($Skipped.Count)"; if ($Skipped.Count) { $line += ' ' + ($Skipped -join ',') }; Say $line
$end = 'incomplete'; if ($done) { $end = 'complete' }; Note "run=$end"
#endregion

#region pack
function List-Files { foreach ($f in [IO.Directory]::GetFiles($script:B, '*', 'AllDirectories')) { if ($f -notmatch '\\(RUNINFO\.txt|STEPS\.tsv)\z') { try { [void](HashOf $f) } catch { continue } };  $f.Substring($script:B.Length + 1).Replace('\', '/') } }
function Manifest([string]$name, [string[]]$not) {
  $t = New-Object Text.StringBuilder
  foreach ($f in (List-Files | Sort-Object)) { if ($not -notcontains $f) { [void]$t.Append((HashOf ("$script:B\" + $f.Replace('/', '\'))) + "  $f`n") } }
  [IO.File]::WriteAllText("$script:B\$name", $t.ToString(), [Text.Encoding]::ASCII)
  '{0} sha256={1} bytes={2}' -f $name.Split('.')[0], (HashOf "$script:B\$name"), $t.Length
}
function Tar-Head([string]$name, [long]$size, [string]$type) {
  $b = New-Object byte[] 512; $a = [Text.Encoding]::ASCII
  $put = { param($s, $at) $x = $a.GetBytes($s); [Array]::Copy($x, 0, $b, $at, $x.Length) }
  $mode = '0000600'; if ($type -eq '5') { $mode = '0000700' }
  & $put $name 0; & $put "$mode`0" 100; & $put "0000000`0" 108; & $put "0000000`0" 116; & $put ([Convert]::ToString($size, 8).PadLeft(11, '0') + "`0") 124
  & $put ([Convert]::ToString([long]([DateTime]::UtcNow - [datetime]'1970-01-01').TotalSeconds, 8).PadLeft(11, '0') + "`0") 136
  & $put '        ' 148; & $put $type 156; & $put "ustar`000" 257
  $sum = 0; foreach ($x in $b) { $sum += $x }; & $put ([Convert]::ToString($sum, 8).PadLeft(6, '0') + "`0 ") 148
  , $b
}
$Rec.Close()
$Info.WriteLine((Manifest 'MANIFEST0.sha256' @('RUNINFO.txt', 'STEPS.tsv')))
$Info.Close()
$last = Manifest 'MANIFEST.sha256' @('MANIFEST.sha256')
$tar = "$Out\$Top.tar.gz"
$fs = New-Object IO.FileStream($tar, 'CreateNew'); $gz = New-Object IO.Compression.GZipStream($fs, [IO.Compression.CompressionMode]::Compress)
$h = Tar-Head "$Top/" 0 '5'; $gz.Write($h, 0, 512)
foreach ($d in 'raw', 'logs') { $h = Tar-Head "$Top/$d/" 0 '5'; $gz.Write($h, 0, 512) }
foreach ($f in (List-Files | Sort-Object)) {
  $i = New-Object IO.FileInfo("$B\" + $f.Replace('/', '\')); $h = Tar-Head "$Top/$f" $i.Length '0'; $gz.Write($h, 0, 512)
  $r = $i.OpenRead(); $r.CopyTo($gz); $r.Close()
  $pad = (512 - $i.Length % 512) % 512; if ($pad) { $gz.Write((New-Object byte[] 512), 0, [int]$pad) }
}
$gz.Write((New-Object byte[] 1024), 0, 1024); $gz.Close(); $fs.Close()
[IO.Directory]::Delete("$Out\tmp", $true)
[Console]::Out.WriteLine($last)
[Console]::Out.WriteLine("ARCHIVE $tar bytes=$((New-Object IO.FileInfo($tar)).Length)")
if (-not $done) { exit 3 }
exit 0
#endregion
