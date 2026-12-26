<#
.SYNOPSIS
  Install or update the turbo-mode Antigravity (agy) plugin on Windows.
.EXAMPLE
  # From a cloned repository (separate from the target plugin directory):
  .\install.ps1

  # Or directly from the GitHub repository URL:
  .\install.ps1 -RepoUrl https://github.com/NotTheOrange21/agy-turbo-mode.git
#>
[CmdletBinding()]
param(
  [string]$RepoUrl = ""
)

$ErrorActionPreference = "Stop"

function Get-CanonicalPath {
  param([Parameter(Mandatory = $true)][string]$Path)
  $full = [System.IO.Path]::GetFullPath($Path)
  if ($full -notmatch '^[A-Za-z]:\\$') {
    $full = $full.TrimEnd("\", "/")
  }
  if (-not $full) {
    return $Path
  }
  $tail = New-Object System.Collections.Generic.List[string]
  $curr = $full
  $depth = 0
  while ($curr -and $depth -lt 32) {
    $depth++
    if (Test-Path -LiteralPath $curr) {
      $item = Get-Item -LiteralPath $curr -Force -ErrorAction SilentlyContinue
      if ($item -and $item.LinkType -and $item.Target) {
        $target = if ($item.Target -is [array]) { [string]$item.Target[0] } else { [string]$item.Target }
        if ($target) {
          if ($target -match '^(\\\\\?\\|\\\?\?\\)([A-Za-z]:\\.*)$') {
            $target = $Matches[2]
          }
          if (-not [System.IO.Path]::IsPathRooted($target)) {
            $parentDir = [System.IO.Path]::GetDirectoryName($curr)
            if ($parentDir) {
              $target = Join-Path $parentDir $target
            }
          }
          $curr = [System.IO.Path]::GetFullPath($target)
          if ($curr -notmatch '^[A-Za-z]:\\$') {
            $curr = $curr.TrimEnd("\", "/")
          }
          continue
        }
      }
    }
    $parent = [System.IO.Path]::GetDirectoryName($curr)
    if (-not $parent -or [string]::Equals($parent, $curr, [System.StringComparison]::OrdinalIgnoreCase)) {
      break
    }
    $leaf = [System.IO.Path]::GetFileName($curr)
    if ($leaf) {
      $tail.Insert(0, $leaf)
    }
    $curr = $parent
  }
  $resolved = $curr
  foreach ($part in $tail) {
    $resolved = Join-Path $resolved $part
  }
  $resolved = [System.IO.Path]::GetFullPath($resolved)
  if ($resolved -notmatch '^[A-Za-z]:\\$') {
    $resolved = $resolved.TrimEnd("\", "/")
  }
  return $resolved
}

function Find-AppCommand {
  param(
    [Parameter(Mandatory = $true)][string]$Name,
    [string[]]$CommandType = @("Application")
  )
  try {
    return Get-Command $Name -CommandType $CommandType -ErrorAction SilentlyContinue | Select-Object -First 1
  } catch {
    return $null
  }
}

function Resolve-Python3 {
  $prevEap = $ErrorActionPreference
  $ErrorActionPreference = "Continue"
  try {
    $candidates = @(
      @{ Exe = "py"; Prefix = @("-3") },
      @{ Exe = "python"; Prefix = @() },
      @{ Exe = "python3"; Prefix = @() }
    )
    foreach ($cand in $candidates) {
      $cmd = Find-AppCommand -Name $cand.Exe
      if (-not $cmd -or -not $cmd.Source) {
        continue
      }
      try {
        & $cmd.Source @($cand.Prefix) -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 8) else 1)" 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) {
          return @{ Exe = $cmd.Source; Prefix = $cand.Prefix }
        }
      } catch {
        continue
      }
    }
    return $null
  } finally {
    $ErrorActionPreference = $prevEap
  }
}

function Write-FileUtf8Atomic {
  param(
    [Parameter(Mandatory = $true)][string]$Path,
    [Parameter(Mandatory = $true)][AllowEmptyString()][string]$Content
  )
  $dir = Split-Path -Parent $Path
  if ($dir -and -not (Test-Path -LiteralPath $dir -PathType Container)) {
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
  }
  $leaf = Split-Path -Leaf $Path
  $tmp = Join-Path $dir (".{0}.tmp.{1}" -f $leaf, [Guid]::NewGuid().ToString("N"))
  $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
  try {
    [System.IO.File]::WriteAllText($tmp, $Content, $utf8NoBom)
    if (Test-Path -LiteralPath $Path -PathType Leaf) {
      [System.IO.File]::Replace($tmp, $Path, [NullString]::Value)
    } else {
      [System.IO.File]::Move($tmp, $Path)
    }
  } finally {
    if (Test-Path -LiteralPath $tmp) {
      Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue
    }
  }
}

$UserHome = if ($env:USERPROFILE) { $env:USERPROFILE } else { [Environment]::GetFolderPath("UserProfile") }
if (-not $UserHome) {
  throw "Unable to determine user profile directory."
}

$PluginsRoot = Join-Path $UserHome ".gemini\config\plugins"
$TargetDir = Join-Path $PluginsRoot "turbo-mode"
$TempDir = $null

try {
  $SourceDir = if ($PSScriptRoot -and (Test-Path -LiteralPath (Join-Path $PSScriptRoot "plugin.json") -PathType Leaf)) {
    $PSScriptRoot
  } else {
    $null
  }

  if ($RepoUrl -or -not $SourceDir) {
    if (-not $RepoUrl) {
      throw "plugin.json not found locally. Clone the repository and run .\install.ps1, or invoke from PowerShell: & ([scriptblock]::Create((irm https://raw.githubusercontent.com/NotTheOrange21/agy-turbo-mode/main/install.ps1))) -RepoUrl https://github.com/NotTheOrange21/agy-turbo-mode.git"
    }
    $GitCmd = Find-AppCommand -Name "git"
    if (-not $GitCmd -or -not $GitCmd.Source) {
      throw "git is required to clone $RepoUrl, but was not found on PATH."
    }
    $TempDir = Join-Path ([System.IO.Path]::GetTempPath()) ("turbo-mode-install-" + [Guid]::NewGuid().ToString("N"))
    Write-Host "[turbo-mode] Cloning $RepoUrl ..."
    & $GitCmd.Source clone --depth 1 -- $RepoUrl $TempDir | Out-Null
    if ($LASTEXITCODE -ne 0) {
      throw "git clone failed with exit code $LASTEXITCODE"
    }
    $SourceDir = $TempDir
  }

  if (-not (Test-Path -LiteralPath (Join-Path $SourceDir "plugin.json") -PathType Leaf)) {
    throw "Invalid plugin source directory (plugin.json not found): $SourceDir"
  }

  New-Item -ItemType Directory -Force -Path $PluginsRoot | Out-Null

  $CanonicalSource = Get-CanonicalPath -Path $SourceDir
  $CanonicalTarget = Get-CanonicalPath -Path $TargetDir
  $IsSelfInstall = [string]::Equals($CanonicalSource, $CanonicalTarget, [System.StringComparison]::OrdinalIgnoreCase)

  $StateFile = Join-Path $TargetDir "state.json"
  $RulesFile = Join-Path (Join-Path $TargetDir "rules") "AGENTS.md"
  $ExistingState = $null
  $ExistingRule = $null

  if (-not $IsSelfInstall) {
    # Preserve existing runtime state and active rule file if upgrading
    if (Test-Path -LiteralPath $StateFile -PathType Leaf) {
      $ExistingState = [System.IO.File]::ReadAllText($StateFile, [System.Text.Encoding]::UTF8)
    }
    if (Test-Path -LiteralPath $RulesFile -PathType Leaf) {
      $ExistingRule = [System.IO.File]::ReadAllText($RulesFile, [System.Text.Encoding]::UTF8)
    }
  }

  # Prefer native `agy plugin install` if available; otherwise install directly
  $AgyCmd = Find-AppCommand -Name "agy" -CommandType @("Application", "ExternalScript")
  if ($IsSelfInstall) {
    Write-Host "[turbo-mode] Source is already at $TargetDir; skipping reinstall."
  } elseif ($AgyCmd) {
    Write-Host "[turbo-mode] Installing via agy plugin install ..."
    & $AgyCmd.Source plugin install $SourceDir
    if ($LASTEXITCODE -ne 0) {
      throw "agy plugin install failed with exit code $LASTEXITCODE"
    }
  } else {
    Write-Host "[turbo-mode] Installing to $TargetDir ..."
    New-Item -ItemType Directory -Force -Path $TargetDir | Out-Null
    foreach ($item in @("plugin.json", "hooks.json", "README.md", "README.zh-CN.md", "LICENSE", "assets", "scripts", "skills")) {
      $src = Join-Path $SourceDir $item
      $dst = Join-Path $TargetDir $item
      if (Test-Path -LiteralPath $src) {
        if (Test-Path -LiteralPath $dst) {
          Remove-Item -LiteralPath $dst -Recurse -Force
        }
        Copy-Item -LiteralPath $src -Destination $dst -Recurse -Force
        if ($item -eq "scripts") {
          Get-ChildItem -LiteralPath $dst -Recurse -Force -Directory -ErrorAction SilentlyContinue |
            Where-Object { $_.Name -eq "__pycache__" } |
            Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
          Get-ChildItem -LiteralPath $dst -Recurse -Force -File -ErrorAction SilentlyContinue |
            Where-Object { $_.Extension -in @(".pyc", ".pyo") } |
            Remove-Item -Force -ErrorAction SilentlyContinue
        }
      }
    }
  }

  if (-not $IsSelfInstall -and (Test-Path -LiteralPath $TargetDir -PathType Container)) {
    if ($null -ne $ExistingState) {
      Write-FileUtf8Atomic -Path $StateFile -Content $ExistingState
    }
    if ($null -ne $ExistingRule) {
      Write-FileUtf8Atomic -Path $RulesFile -Content $ExistingRule
    }
  }

  if ($AgyCmd -and (Test-Path -LiteralPath $TargetDir -PathType Container)) {
    Write-Host "[turbo-mode] Validating plugin ..."
    & $AgyCmd.Source plugin validate --strict $TargetDir
    if ($LASTEXITCODE -ne 0) {
      [Console]::Error.WriteLine("[turbo-mode] Warning: 'agy plugin validate --strict' failed with exit code $LASTEXITCODE.")
    }
  }

  $InstalledCtl = Join-Path $TargetDir "scripts\turbo_ctl.py"
  if (Test-Path -LiteralPath $InstalledCtl -PathType Leaf) {
    $Python = Resolve-Python3
    if ($Python) {
      $pyExe = $Python.Exe
      $pyPrefix = $Python.Prefix
      if ((Test-Path -LiteralPath $StateFile -PathType Leaf) -and -not (Test-Path -LiteralPath $RulesFile -PathType Leaf)) {
        & $pyExe @pyPrefix $InstalledCtl sync
        if ($LASTEXITCODE -ne 0) {
          [Console]::Error.WriteLine("[turbo-mode] Warning: 'turbo_ctl.py sync' failed with exit code $LASTEXITCODE.")
        }
      }
      & $pyExe @pyPrefix $InstalledCtl status
      if ($LASTEXITCODE -ne 0) {
        [Console]::Error.WriteLine("[turbo-mode] Warning: 'turbo_ctl.py status' failed with exit code $LASTEXITCODE.")
      }
    } else {
      [Console]::Error.WriteLine("[turbo-mode] Warning: Python 3.8+ not found (checked py -3, python, python3). Install Python 3.8+ for /turbo commands and PreInvocation hooks.")
    }
  }

  Write-Host "[turbo-mode] Done! Use /turbo eco|fast|max|nuke, /turbo-<preset>, /turbo limit <N>, /turbo lang <en|zh>, /turbo status, or /turbo off."
}
finally {
  if ($TempDir -and (Test-Path -LiteralPath $TempDir)) {
    Remove-Item -LiteralPath $TempDir -Recurse -Force -ErrorAction SilentlyContinue
  }
}
