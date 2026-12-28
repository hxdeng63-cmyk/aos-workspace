<#
.SYNOPSIS
  Archive DSH sessions that have been idle for N days, through the RUNNING dsh web host.
.DESCRIPTION
  Uses DSH's native archive (Remote RPC workspace/archiveSession): archived sessions disappear
  from the GUI workspace lists but stay on disk and can be restored (unarchiveSession / GUI).
  Nothing is deleted. Authentication: reads the authenticated launch URL that `dsh web` printed
  to its stdout log and exchanges it for the session cookie, exactly like the browser does.
  The token is never printed.
  Default is a DRY RUN: only lists candidates. Pass -Apply to archive them.
.PARAMETER Days
  Idle threshold in days (default 15). A session is a candidate when its last activity
  (updatedAt) is older than now - Days.
.PARAMETER Apply
  Actually archive the candidates. Without it nothing changes.
.PARAMETER Limit
  Archive at most N sessions in this run (0 = no limit).
.PARAMETER BaseUrl
  DSH web base URL (default http://127.0.0.1:3080).
.PARAMETER LogPath
  dsh web stdout log that holds the last 'dsh web: http://.../?token=...' line.
  Default: %TEMP%\dsh_web_<port>.out.log (how this machine launches dsh web).
.PARAMETER LogFile
  Markdown log to append one ASCII summary line per applied run.
.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\dsh_archive_sessions.ps1
.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\dsh_archive_sessions.ps1 -Apply
#>
[CmdletBinding()]
param(
  [int]$Days = 15,
  [switch]$Apply,
  [int]$Limit = 0,
  [string]$BaseUrl = 'http://127.0.0.1:3080',
  [string]$LogPath,
  [string]$LogFile = (Join-Path (Split-Path -Parent $PSScriptRoot) '06_LOGS\aos\dsh_session_archive.md')
)

$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$BaseUrl = $BaseUrl.TrimEnd('/')
$port = ([Uri]$BaseUrl).Port
if (-not $LogPath) { $LogPath = Join-Path $env:TEMP ('dsh_web_{0}.out.log' -f $port) }
$epoch = [DateTime]'1970-01-01T00:00:00Z'
$cut = [DateTime]::UtcNow.AddDays(-$Days)

function Read-LaunchUrl {
  if (-not (Test-Path -LiteralPath $LogPath)) { throw "dsh web log not found: $LogPath (pass -LogPath)" }
  $fs = [IO.File]::Open($LogPath, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::ReadWrite -bor [IO.FileShare]::Delete)
  try { $sr = New-Object IO.StreamReader($fs, [Text.Encoding]::UTF8); $text = $sr.ReadToEnd(); $sr.Close() } finally { $fs.Close() }
  $ms = [regex]::Matches($text, 'dsh web:\s*(https?://\S+)')
  if ($ms.Count -eq 0) { throw "no 'dsh web: <url>' line in $LogPath" }
  return $ms[$ms.Count - 1].Groups[1].Value.Trim()
}

function Invoke-Rpc {
  param([string]$Method, [hashtable]$RpcArgs)
  $body = @{ type = 'client-request'; rpcId = [guid]::NewGuid().ToString('N'); method = $Method; payload = @{ args = $RpcArgs } } | ConvertTo-Json -Depth 8 -Compress
  $resp = Invoke-WebRequest -Uri ($BaseUrl + '/api/' + $Method) -Method POST -WebSession $script:ws -ContentType 'application/json' -Body $body -UseBasicParsing
  $json = [Text.Encoding]::UTF8.GetString($resp.RawContentStream.ToArray()) | ConvertFrom-Json
  if (-not $json.result.ok) {
    $err = $json.result.error
    $ex = New-Object Exception ('RPC ' + $Method + ' failed: ' + $err.code + ' - ' + $err.message)
    $ex.Data['code'] = $err.code
    throw $ex
  }
  return $json.result.value
}

# 1. authenticate (launch token -> cookie), 2. list all sessions
$launchUrl = Read-LaunchUrl
$null = Invoke-WebRequest -Uri $launchUrl -SessionVariable ws -UseBasicParsing
$items = New-Object System.Collections.ArrayList
$cursor = $null
do {
  $req = @{}; if ($cursor) { $req['cursor'] = $cursor }
  $page = Invoke-Rpc 'session/list' @{ _request = $req }
  foreach ($it in $page.items) { [void]$items.Add($it) }
  $cursor = $page.cursor
} while ($cursor)

# 3. candidates: top-level (not subagent), idle >= Days, not running, not archived yet
$archived = @()
$regPath = Join-Path $env:USERPROFILE '.dsh\storages\workspace.json'
if (Test-Path -LiteralPath $regPath) { try { $archived = @(([IO.File]::ReadAllText($regPath) | ConvertFrom-Json).global.archivedSessionIds) } catch { $archived = @() } }
$all = @($items)
$subagents = @($all | Where-Object { $_.origin -eq 'subagent' }).Count
$top = @($all | Where-Object { -not $_.origin })
$idle = @($top | Where-Object { $epoch.AddMilliseconds([double]$_.updatedAt).ToUniversalTime() -lt $cut })
$running = @($idle | Where-Object { $_.running }).Count
$cands = @($idle | Where-Object { -not $_.running -and ($archived -notcontains $_.sessionId) })
$alreadyArchived = @($top | Where-Object { $archived -contains $_.sessionId }).Count
if ($Limit -gt 0 -and $cands.Count -gt $Limit) { $cands = @($cands | Sort-Object updatedAt | Select-Object -First $Limit) }

Write-Output ('sessions total={0} (top-level {1}, subagent {2}); already archived {3}; idle >= {4} d: {5} (running skipped {6}); candidates this run: {7}' -f $all.Count, $top.Count, $subagents, $alreadyArchived, $Days, $idle.Count, $running, $cands.Count)
$cands | Group-Object cwd | Sort-Object Count -Descending | ForEach-Object { Write-Output ('  {0,4}  {1}' -f $_.Count, $_.Name) }

if (-not $Apply) { Write-Output 'DRY RUN - nothing archived (pass -Apply to archive the candidates above).'; exit 0 }

# 4. archive
$ok = 0; $failed = New-Object System.Collections.ArrayList; $skipped = 0
foreach ($c in ($cands | Sort-Object updatedAt)) {
  try { $null = Invoke-Rpc 'workspace/archiveSession' @{ request = @{ sessionId = $c.sessionId } }; $ok++ }
  catch {
    $code = $_.Exception.Data['code']
    if ($code -eq 'workspace/session-active' -or $code -eq 'workspace/not-found') { $skipped++ } else { [void]$failed.Add($c.sessionId.Substring(0, 16) + ' ' + $code) }
  }
}
$line = '{0} | archive | days={1} | candidates={2} archived={3} failed={4} skipped={5} | total={6} subagents_untouched={7} limit={8}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm'), $Days, $cands.Count, $ok, $failed.Count, $skipped, $all.Count, $subagents, $Limit
if ($failed.Count -gt 0) { $line += ' | failed: ' + ($failed -join '; ') }
$logDir = Split-Path -Parent $LogFile
if ($logDir -and -not (Test-Path -LiteralPath $logDir)) { New-Item -ItemType Directory -Force -Path $logDir | Out-Null }
Add-Content -LiteralPath $LogFile -Value $line -Encoding UTF8
Write-Output $line
if ($failed.Count -gt 0) { exit 2 }
exit 0
