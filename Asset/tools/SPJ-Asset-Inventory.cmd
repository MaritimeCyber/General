@echo off
rem ShipPaulJobs Asset Inventory - double-click to run. Read-only; the report stays on this computer.
rem Source and checksums: https://www.shippauljobs.com/p/visitor-intel.html#spj-inventory
set "SPJ_SELF=%~f0"
powershell -NoProfile -ExecutionPolicy Bypass -Command "$s=[IO.File]::ReadAllText($env:SPJ_SELF); $i=$s.IndexOf([char]10+[char]35+'PS-START'); & ([scriptblock]::Create($s.Substring($i+1))) %*"
exit /b
#PS-START
<#
 ShipPaulJobs Asset Inventory (Windows)                    version 1.0
 https://www.shippauljobs.com/p/visitor-intel.html

 Builds a local asset list of THIS computer and the devices it already knows
 on the same network. Read-only: it changes nothing, installs nothing and
 sends nothing anywhere. The report stays on your computer.

 Run (PowerShell, no admin needed; admin shows a few more security items):
   powershell -ExecutionPolicy Bypass -File .\spj-inventory.ps1
   powershell -ExecutionPolicy Bypass -File .\spj-inventory.ps1 -Sweep     # also ping the local /24 first (only on networks you manage)
   powershell -ExecutionPolicy Bypass -File .\spj-inventory.ps1 -Out C:\Temp -NoOpen
 Output: spj-inventory-<host>-<date>.html and .csv (Desktop by default)
#>
[CmdletBinding()]
param([switch]$Sweep, [string]$Out = "", [switch]$NoOpen)
$ErrorActionPreference = 'SilentlyContinue'
$Version = '1.0'
$HostName = $env:COMPUTERNAME
$Stamp = Get-Date -Format 'yyyyMMdd-HHmm'
if (-not $Out) { $Out = [Environment]::GetFolderPath('Desktop'); if (-not $Out -or -not (Test-Path $Out)) { $Out = (Get-Location).Path } }
New-Item -ItemType Directory -Force -Path $Out | Out-Null
$Base = Join-Path $Out ("spj-inventory-{0}-{1}" -f $HostName, $Stamp)
function Say($t) { Write-Host "  $t" }
function H($s) { if ($null -eq $s) { return '' }; [System.Net.WebUtility]::HtmlEncode([string]$s) }
$System = [ordered]@{}; $Security = [ordered]@{}; $NetSum = [ordered]@{}

Write-Host "ShipPaulJobs Asset Inventory $Version (windows)"
Say 'Read-only. Nothing is sent anywhere.'

# ------------------------------------------------------------ system
Say 'Reading this computer...'
$os = Get-CimInstance Win32_OperatingSystem
$cs = Get-CimInstance Win32_ComputerSystem
$cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
$disk = Get-CimInstance Win32_LogicalDisk -Filter "DeviceID='$($env:SystemDrive)'"
$System['Host name'] = $HostName
$System['Operating system'] = "$($os.Caption) $($os.Version) (build $($os.BuildNumber))"
$System['Model'] = "$($cs.Manufacturer) $($cs.Model)"
$System['Processor'] = "$($cpu.Name.Trim()) - $($cpu.NumberOfLogicalProcessors) threads - $env:PROCESSOR_ARCHITECTURE"
$System['Memory'] = "{0} GB" -f [math]::Round($cs.TotalPhysicalMemory / 1GB)
if ($disk) { $System['Disk (system drive)'] = "{0} GB total, {1} GB free" -f [math]::Round($disk.Size / 1GB), [math]::Round($disk.FreeSpace / 1GB) }
$System['Last boot'] = "$($os.LastBootUpTime)"
$System['Domain / workgroup'] = if ($cs.PartOfDomain) { "Domain: $($cs.Domain)" } else { "Workgroup: $($cs.Workgroup)" }
$System['Signed-in user'] = "$env:USERDOMAIN\$env:USERNAME"
$hf = Get-HotFix | Where-Object { $_.InstalledOn } | Sort-Object InstalledOn -Descending | Select-Object -First 1
if ($hf) { $System['Latest Windows update'] = "$($hf.HotFixID) on $($hf.InstalledOn.ToString('yyyy-MM-dd'))" }

# ------------------------------------------------------------ security
Say 'Reading security settings...'
$mp = Get-MpComputerStatus
if ($mp) {
  $Security['Microsoft Defender real-time'] = if ($mp.RealTimeProtectionEnabled) { 'On' } else { 'Off' }
  $Security['Defender signatures'] = "$($mp.AntivirusSignatureVersion) ($($mp.AntivirusSignatureLastUpdated))"
} else {
  $av = Get-CimInstance -Namespace root/SecurityCenter2 -ClassName AntiVirusProduct
  $Security['Antivirus'] = if ($av) { ($av | ForEach-Object { $_.displayName }) -join ', ' } else { 'n/a' }
}
$fw = Get-NetFirewallProfile
if ($fw) { $Security['Firewall'] = ($fw | ForEach-Object { "$($_.Name): $(if ($_.Enabled) {'On'} else {'Off'})" }) -join ', ' }
$bl = Get-BitLockerVolume -MountPoint $env:SystemDrive
$Security['Disk encryption (BitLocker)'] = if ($bl) { "$($bl.ProtectionStatus) ($($bl.VolumeStatus))" } else { 'needs admin to read, or not available' }
$rdp = (Get-ItemProperty 'HKLM:\System\CurrentControlSet\Control\Terminal Server').fDenyTSConnections
$Security['Remote Desktop'] = if ($rdp -eq 0) { 'Allowed' } elseif ($rdp -eq 1) { 'Blocked' } else { 'n/a' }
$uac = (Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System').EnableLUA
$Security['User Account Control'] = if ($uac -eq 1) { 'On' } else { 'Off or n/a' }
$smb1 = Get-WindowsOptionalFeature -Online -FeatureName SMB1Protocol
if ($smb1) { $Security['SMBv1 (old file sharing)'] = "$($smb1.State)" }

# ------------------------------------------------------------ network
Say 'Reading network adapters...'
$Nics = @()
foreach ($a in (Get-NetAdapter | Sort-Object Name)) {
  $ip = (Get-NetIPAddress -InterfaceIndex $a.ifIndex -AddressFamily IPv4 | Select-Object -First 1).IPAddress
  $Nics += [pscustomobject]@{ Interface = $a.Name; 'IP address' = $(if ($ip) { $ip } else { '-' }); 'MAC address' = ($a.MacAddress -replace '-', ':').ToLower(); Status = "$($a.Status)" }
}
$route = Get-NetRoute -DestinationPrefix '0.0.0.0/0' | Sort-Object RouteMetric | Select-Object -First 1
$Gw = $route.NextHop
$MyIp = if ($route) { (Get-NetIPAddress -InterfaceIndex $route.ifIndex -AddressFamily IPv4 | Select-Object -First 1).IPAddress } else { '' }
$NetSum['Default gateway (router)'] = if ($Gw) { $Gw } else { 'none' }
$NetSum['Active interface'] = if ($route) { "$($route.InterfaceAlias) ($MyIp)" } else { 'none' }
$NetSum['DNS servers'] = ((Get-DnsClientServerAddress -AddressFamily IPv4 | ForEach-Object { $_.ServerAddresses }) | Select-Object -Unique) -join ' '

# ------------------------------------------------------------ neighbours
if ($Sweep -and $MyIp) {
  $net = ($MyIp -split '\.')[0..2] -join '.'
  Say "Sweep: pinging $net.1-254 once each (about 5 s)..."
  $tasks = @()
  foreach ($i in 1..254) { $p = New-Object System.Net.NetworkInformation.Ping; $tasks += $p.SendPingAsync("$net.$i", 700) }
  try { [void][System.Threading.Tasks.Task]::WaitAll([System.Threading.Tasks.Task[]]$tasks, 8000) } catch {}
}
Say 'Reading devices this computer already knows on the network...'
$Devs = @()
$seen = @{}
foreach ($n in (Get-NetNeighbor -AddressFamily IPv4 | Where-Object { $_.State -ne 'Unreachable' -and $_.State -ne 'Incomplete' -and $_.State -ne 'Permanent' -and $_.LinkLayerAddress -and $_.LinkLayerAddress -ne '00-00-00-00-00-00' -and $_.LinkLayerAddress -ne 'FF-FF-FF-FF-FF-FF' })) {
  $ip = $n.IPAddress
  if ($ip -match '^(224|239|255)\.' -or $ip -match '\.255$' -or $seen.ContainsKey($ip)) { continue }
  $seen[$ip] = 1
  $mac = ($n.LinkLayerAddress -replace '-', ':').ToLower()
  $note = @()
  if ($ip -eq $Gw) { $note += 'Router / gateway' }
  if ('26ae' -match $mac.Substring(1, 1)) { $note += 'Private (randomised) MAC - phone or laptop privacy mode' }
  $Devs += [pscustomobject]@{ 'IP address' = $ip; Name = '-'; 'MAC address' = $mac; Interface = $n.InterfaceAlias; Note = $(if ($note) { $note -join '; ' } else { '-' }) }
  if ($Devs.Count -ge 512) { break }
}
# names: all reverse lookups at once, wait at most 3 s in total
$look = @{}
foreach ($d in $Devs) { try { $look[$d.'IP address'] = [System.Net.Dns]::GetHostEntryAsync($d.'IP address') } catch {} }
if ($look.Count) { try { [void][System.Threading.Tasks.Task]::WaitAll([System.Threading.Tasks.Task[]]@($look.Values), 3000) } catch {} }
foreach ($d in $Devs) {
  $t = $look[$d.'IP address']
  if ($t -and $t.Status -eq 'RanToCompletion' -and $t.Result.HostName -ne $d.'IP address') { $d.Name = $t.Result.HostName }
}
$Devs = $Devs | Sort-Object { [version]$_.'IP address' }

# ------------------------------------------------------------ software
Say 'Listing installed software...'
$keys = 'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*', 'HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*', 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*'
$Sw = Get-ItemProperty $keys | Where-Object { $_.DisplayName -and -not $_.SystemComponent } |
  Sort-Object DisplayName -Unique |
  ForEach-Object { [pscustomobject]@{ Name = $_.DisplayName; Version = $(if ($_.DisplayVersion) { $_.DisplayVersion } else { '-' }); Source = $(if ($_.Publisher) { $_.Publisher } else { '-' }) } }

# ------------------------------------------------------------ report
Say 'Writing report...'
function KvTable($d) { $r = '<table class="kv">'; foreach ($k in $d.Keys) { $r += "<tr><th>$(H $k)</th><td>$(H $d[$k])</td></tr>" }; $r + '</table>' }
function Grid($rows, $cols) {
  $r = '<table class="g"><tr>' + (($cols | ForEach-Object { "<th>$(H $_)</th>" }) -join '') + '</tr>'
  foreach ($x in $rows) { $r += '<tr>' + (($cols | ForEach-Object { "<td>$(H $x.$_)</td>" }) -join '') + '</tr>' }
  $r + '</table>'
}
$nD = @($Devs).Count; $nS = @($Sw).Count; $nN = @($Nics).Count
$sweepNote = if ($Sweep) { 'A ping sweep of the local /24 ran first.' } else { 'Run with -Sweep on a network you manage to find quiet devices too.' }
$html = @"
<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Asset inventory - $(H $HostName)</title>
<style>
body{font:14px/1.55 'Segoe UI',Arial,sans-serif;color:#1f2d3d;background:#f4f7fb;margin:0;padding:24px}
.w{max-width:1000px;margin:auto}.hd{background:linear-gradient(135deg,#0a2342,#154f7a,#1a9e82);color:#fff;border-radius:14px;padding:22px 24px;margin-bottom:18px}
.hd h1{margin:0 0 6px;font-size:22px}.hd p{margin:0;color:#cfe3f1;font-size:13px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px;margin:0 0 18px}
.c{background:#fff;border:1px solid #d8e4ef;border-radius:10px;padding:12px 14px}.c b{display:block;font-size:22px;color:#0a2342}.c span{font-size:12px;color:#5a7088}
section{background:#fff;border:1px solid #d8e4ef;border-radius:12px;padding:6px 18px 16px;margin-bottom:16px}
h2{font-size:16px;color:#0a2342;border-left:4px solid #1a9e82;padding-left:10px;margin:14px 0 10px}
table{border-collapse:collapse;width:100%;font-size:13px}.kv th{text-align:left;width:34%;color:#5a7088;font-weight:600;padding:6px 8px;vertical-align:top}.kv td{padding:6px 8px}
.kv tr,.g tr{border-top:1px solid #edf2f7}.g th{text-align:left;background:#eef4f9;color:#154f7a;padding:7px 8px;font-size:12px}.g td{padding:6px 8px;font-family:Consolas,monospace;font-size:12px}
.note{font-size:12px;color:#5a7088}.ft{font-size:12px;color:#7a8ea3;text-align:center;margin-top:20px}
</style></head><body><div class="w">
<div class="hd"><h1>Asset inventory &middot; $(H $HostName)</h1><p>Created $(Get-Date -Format 'yyyy-MM-dd HH:mm') by ShipPaulJobs Asset Inventory $Version (windows). Read-only scan; this file never left your computer.</p></div>
<div class="cards"><div class="c"><b>1</b><span>this computer</span></div><div class="c"><b>$nD</b><span>other devices seen on the network</span></div><div class="c"><b>$nS</b><span>software items installed</span></div><div class="c"><b>$nN</b><span>network adapters</span></div></div>
<section><h2>This computer</h2>$(KvTable $System)</section>
<section><h2>Security settings</h2>$(KvTable $Security)<p class="note">Check these against your company or fleet policy. On ships, IACS UR E26 expects them to be documented for every computer-based system.</p></section>
<section><h2>Network</h2>$(KvTable $NetSum)<h2>Network adapters</h2>$(Grid $Nics @('Interface','IP address','MAC address','Status'))</section>
<section><h2>Other devices on the same network ($nD)</h2>$(Grid $Devs @('IP address','Name','MAC address','Interface','Note'))<p class="note">From this computer's neighbour (ARP) table: devices it has talked to recently. $sweepNote Devices that never answer, or sit behind another router, do not appear.</p></section>
<section><h2>Installed software ($nS)</h2>$(Grid $Sw @('Name','Version','Source'))</section>
<p class="ft">ShipPaulJobs &middot; shippauljobs.com/p/visitor-intel.html &middot; Keep this report private: it lists addresses and software that help an attacker plan.</p>
</div></body></html>
"@
[System.IO.File]::WriteAllText("$Base.html", $html, (New-Object System.Text.UTF8Encoding $false))

$csv = @()
foreach ($k in $System.Keys) { $csv += [pscustomobject]@{ section = 'system'; field1 = $k; field2 = $System[$k]; field3 = ''; field4 = ''; field5 = '' } }
foreach ($k in $Security.Keys) { $csv += [pscustomobject]@{ section = 'security'; field1 = $k; field2 = $Security[$k]; field3 = ''; field4 = ''; field5 = '' } }
foreach ($k in $NetSum.Keys) { $csv += [pscustomobject]@{ section = 'netsum'; field1 = $k; field2 = $NetSum[$k]; field3 = ''; field4 = ''; field5 = '' } }
foreach ($x in $Nics) { $csv += [pscustomobject]@{ section = 'adapter'; field1 = $x.Interface; field2 = $x.'IP address'; field3 = $x.'MAC address'; field4 = $x.Status; field5 = '' } }
foreach ($x in $Devs) { $csv += [pscustomobject]@{ section = 'device'; field1 = $x.'IP address'; field2 = $x.Name; field3 = $x.'MAC address'; field4 = $x.Interface; field5 = $x.Note } }
foreach ($x in $Sw) { $csv += [pscustomobject]@{ section = 'software'; field1 = $x.Name; field2 = $x.Version; field3 = $x.Source; field4 = ''; field5 = '' } }
$csv | Export-Csv -NoTypeInformation -Encoding UTF8 -Path "$Base.csv"

Write-Host ''
Write-Host "Done: 1 computer, $nD other devices, $nS software items."
Write-Host "Report: $Base.html"
Write-Host "CSV:    $Base.csv"
if (-not $NoOpen) { Start-Process "$Base.html" }
if ($env:SPJ_SELF -and -not $env:CI) { Write-Host ''; Write-Host 'The report is open in your browser. You can close this window.'; Read-Host 'Press Enter to close' | Out-Null }
