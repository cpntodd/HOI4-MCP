# setup.ps1 — One-time setup for the HOI4 MCP Server (Windows PowerShell)
# REC-001: First-class Windows setup instructions.
#
# Run from PowerShell:
#   powershell -ExecutionPolicy Bypass -File scripts/setup.ps1

$ErrorActionPreference = "Stop"

Write-Host "=========================================" -ForegroundColor Cyan
Write-Host " HOI4 MCP Server — Setup (Windows)" -ForegroundColor Cyan
Write-Host "=========================================" -ForegroundColor Cyan
Write-Host ""

# ------------------------------------------------------------------
# Find Python 3.10+
# ------------------------------------------------------------------
$Python = $null

# Prefer 'python3', then 'python'
foreach ($cmd in @("python3", "python")) {
    try {
        $ver = & $cmd --version 2>&1
        if ($LASTEXITCODE -eq 0 -and $ver -match "Python (\d+)\.(\d+)") {
            $major = [int]$matches[1]
            $minor = [int]$matches[2]
            if ($major -ge 3) {
                $Python = $cmd
                break
            }
        }
    } catch {
        # Not found, try next
    }
}

# Fallback: check py launcher
if (-not $Python) {
    try {
        $ver = & py --version 2>&1
        if ($LASTEXITCODE -eq 0) {
            $Python = "py"
        }
    } catch {}
}

if (-not $Python) {
    Write-Host "ERROR: Python 3.10+ is required but not found." -ForegroundColor Red
    Write-Host "Install from https://www.python.org/downloads/ and ensure it is on your PATH."
    exit 1
}

$pyVer = & $Python --version 2>&1
Write-Host "[OK] Found $Python ($pyVer)" -ForegroundColor Green

# ------------------------------------------------------------------
# Install the package
# ------------------------------------------------------------------
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectDir = Split-Path -Parent $ScriptDir

Write-Host ""
Write-Host "Installing hoi4-mcp-server..." -ForegroundColor Yellow
Push-Location $ProjectDir
try {
    & $Python -m pip install -e . 2>&1 | Select-Object -Last 1
    Write-Host "[OK] hoi4-mcp-server installed!" -ForegroundColor Green
} finally {
    Pop-Location
}

# ------------------------------------------------------------------
# Auto-detect vanilla HOI4 path
# ------------------------------------------------------------------
$VanillaPath = $null
$Candidates = @(
    "$env:ProgramFiles\Steam\steamapps\common\Hearts of Iron IV",
    "${env:ProgramFiles(x86)}\Steam\steamapps\common\Hearts of Iron IV",
    "$env:USERPROFILE\Documents\Paradox Interactive\Hearts of Iron IV",
    "D:\SteamLibrary\steamapps\common\Hearts of Iron IV",
    "E:\SteamLibrary\steamapps\common\Hearts of Iron IV"
)

foreach ($c in $Candidates) {
    if (Test-Path $c) {
        $VanillaPath = $c
        break
    }
}

if ($VanillaPath) {
    Write-Host ""
    Write-Host "Vanilla HOI4 found at: $VanillaPath" -ForegroundColor Green
    Write-Host ""
    $build = Read-Host "Build vanilla database now? This takes 1-2 minutes. [Y/n]"
    if ($build -eq "" -or $build -eq "Y" -or $build -eq "y") {
        Write-Host "Building vanilla database..." -ForegroundColor Yellow
        & $Python -m hoi4_mcp.db.vanilla_index --vanilla-path $VanillaPath
        Write-Host "[OK] Vanilla database built!" -ForegroundColor Green
    }
} else {
    Write-Host ""
    Write-Host "Vanilla HOI4 not auto-detected." -ForegroundColor Yellow
    Write-Host "To build the vanilla database manually:"
    Write-Host "  index-vanilla --vanilla-path `"C:\Path\To\Hearts of Iron IV`""
}

Write-Host ""
Write-Host "=========================================" -ForegroundColor Cyan
Write-Host " Setup complete!" -ForegroundColor Green
Write-Host "=========================================" -ForegroundColor Cyan
Write-Host ""
Write-Host "Next steps:"
Write-Host "  1. Configure your MCP client (see docs/SETUP.md)"
Write-Host "  2. Reload your editor"
Write-Host "  3. Start using HOI4-MCP tools with your AI assistant"
