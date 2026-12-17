<#
.SYNOPSIS
  Install or update the turbo-mode Antigravity (agy) plugin on Windows.
.EXAMPLE
  # From a cloned repository:
  .\install.ps1

  # Or directly from the GitHub repository URL:
  .\install.ps1 -RepoUrl https://github.com/NotTheOrange21/agy-turbo-mode.git
#>
[CmdletBinding()]
param(
  [string]$RepoUrl = ""
)

$ErrorActionPreference = "Stop"

$PluginsRoot = Join-Path $env:USERPROFILE ".gemini\config\plugins"
$TargetDir = Join-Path $PluginsRoot "turbo-mode"
$TempDir = $null

try {
  $SourceDir = if ($PSScriptRoot -and (Test-Path (Join-Path $PSScriptRoot "plugin.json"))) {
    $PSScriptRoot
  } else {
    $null
  }

  if ($RepoUrl -or -not $SourceDir) {
    if (-not $RepoUrl) {
      throw "plugin.json not found locally. Please pass -RepoUrl <github-repo-url>."
    }
    $TempDir = Join-Path ([System.IO.Path]::GetTempPath()) ("turbo-mode-install-" + [Guid]::NewGuid().ToString("N"))
    Write-Host "[turbo-mode] Cloning $RepoUrl ..."
    git clone --depth 1 $RepoUrl $TempDir | Out-Null
    $SourceDir = $TempDir
  }

  New-Item -ItemType Directory -Force -Path $PluginsRoot | Out-Null

  # Preserve existing runtime state if upgrading
  $ExistingState = $null
  $StateFile = Join-Path $TargetDir "state.json"
  if (Test-Path $StateFile) {
    $ExistingState = Get-Content $StateFile -Raw -Encoding UTF8
  }

  # Prefer native `agy plugin install` if available; otherwise install directly
  $AgyCmd = Get-Command agy -ErrorAction SilentlyContinue
  if ($AgyCmd) {
    Write-Host "[turbo-mode] Installing via agy plugin install ..."
    & $AgyCmd.Source plugin install $SourceDir
    if ($LASTEXITCODE -ne 0) {
      throw "agy plugin install failed with exit code $LASTEXITCODE"
    }
  } else {
    Write-Host "[turbo-mode] Installing to $TargetDir ..."
    New-Item -ItemType Directory -Force -Path $TargetDir | Out-Null
    foreach ($item in @("plugin.json", "hooks.json", "README.md", "LICENSE", "assets", "scripts", "skills")) {
      $src = Join-Path $SourceDir $item
      if (Test-Path $src) {
        Copy-Item -Path $src -Destination (Join-Path $TargetDir $item) -Recurse -Force
      }
    }
  }

  if ($ExistingState -and (Test-Path $TargetDir)) {
    [System.IO.File]::WriteAllText($StateFile, $ExistingState, (New-Object System.Text.UTF8Encoding($false)))
  }

  $InstalledCtl = Join-Path $TargetDir "scripts\turbo_ctl.py"
  if ($AgyCmd -and (Test-Path $TargetDir)) {
    Write-Host "[turbo-mode] Validating plugin ..."
    & $AgyCmd.Source plugin validate --strict $TargetDir
  }
  if (Test-Path $InstalledCtl) {
    python $InstalledCtl status
  }

  Write-Host "[turbo-mode] Done! Use /turbo eco|fast|max|nuke, /turbo limit <N>, /turbo status, or /turbo off."
}
finally {
  if ($TempDir -and (Test-Path $TempDir)) {
    Remove-Item -Recurse -Force $TempDir -ErrorAction SilentlyContinue
  }
}
