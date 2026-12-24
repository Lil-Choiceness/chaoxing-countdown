#requires -Version 5.1
<#
.SYNOPSIS
  demo 模式冒烟测试：启动 app.py 截图并检查退出码/产物（不联网）。

.DESCRIPTION
  等价于手工执行：
    .venv\Scripts\python.exe app.py --demo --screenshot shots\smoke_demo.png
    .venv\Scripts\python.exe app.py --demo --mini --screenshot shots\smoke_mini.png
  并断言：退出码 0、PNG 存在且大小合理、迷你模式高度 < 150。
  app.py 不存在时直接报错退出（先等 UI 交付）。

.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\smoke_test.ps1
#>
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$Python      = Join-Path $ProjectRoot '.venv\Scripts\python.exe'
$App         = Join-Path $ProjectRoot 'app.py'
$ShotsDir    = Join-Path $ProjectRoot 'shots'

if (-not (Test-Path -LiteralPath $Python)) {
    Write-Error "解释器不存在：$Python"
    exit 1
}
if (-not (Test-Path -LiteralPath $App)) {
    Write-Error "app.py 不存在：$App（UI 尚未交付，无法冒烟测试）"
    exit 1
}
if (-not (Test-Path -LiteralPath $ShotsDir)) {
    New-Item -ItemType Directory -Path $ShotsDir | Out-Null
}

function Get-PngSize {
    param([string]$Path)
    try {
        Add-Type -AssemblyName System.Drawing -ErrorAction Stop
        $img = [System.Drawing.Image]::FromFile($Path)
        try { return @($img.Width, $img.Height) }
        finally { $img.Dispose() }
    }
    catch {
        return $null  # 读不到尺寸时跳过尺寸断言，仅做大小检查
    }
}

$failed = 0

function Invoke-DemoCase {
    param(
        [string]$Name,
        [string[]]$AppArgs,
        [string]$OutFile,
        [int]$MinBytes,
        [scriptblock]$SizeCheck
    )
    Write-Host "===== $Name ====="
    Push-Location $ProjectRoot
    try {
        & $Python 'app.py' @AppArgs 2>&1 | ForEach-Object { Write-Host "  $_" }
        $code = $LASTEXITCODE
    }
    finally {
        Pop-Location
    }
    $path = Join-Path $ProjectRoot $OutFile
    $size = if (Test-Path -LiteralPath $path) { (Get-Item -LiteralPath $path).Length } else { 0 }

    Write-Host "  退出码 : $code"
    Write-Host "  截图   : $OutFile ($size 字节)"
    if ($code -ne 0) {
        Write-Host "  [FAIL] 退出码非 0" -ForegroundColor Red
        return $false
    }
    if ($size -le $MinBytes) {
        Write-Host "  [FAIL] 截图缺失或过小（≤ $MinBytes 字节）" -ForegroundColor Red
        return $false
    }
    $dims = Get-PngSize -Path $path
    if ($null -ne $dims) {
        Write-Host "  尺寸   : $($dims[0])x$($dims[1])"
        if ($null -ne $SizeCheck -and -not (& $SizeCheck $dims)) {
            return $false
        }
    }
    else {
        Write-Host '  [WARN] 无法读取 PNG 尺寸，跳过尺寸断言'
    }
    Write-Host '  [OK]' -ForegroundColor Green
    return $true
}

$case1 = Invoke-DemoCase -Name '主窗 demo 截图' `
    -AppArgs @('--demo', '--screenshot', 'shots/smoke_demo.png') `
    -OutFile 'shots\smoke_demo.png' -MinBytes 10240 `
    -SizeCheck { param($dims) if ($dims[0] -lt 300 -or $dims[1] -lt 400) {
                    Write-Host "  [FAIL] 主窗尺寸过小：$($dims[0])x$($dims[1])，应 ≥300x400" -ForegroundColor Red
                    return $false }; return $true }
if (-not $case1) { $failed++ }

$case2 = Invoke-DemoCase -Name '迷你模式 demo 截图' `
    -AppArgs @('--demo', '--mini', '--screenshot', 'shots/smoke_mini.png') `
    -OutFile 'shots\smoke_mini.png' -MinBytes 2048 `
    -SizeCheck { param($dims) if ($dims[1] -ge 150) {
                    Write-Host "  [FAIL] 迷你模式高度 $($dims[1]) 应 < 150" -ForegroundColor Red
                    return $false }; return $true }
if (-not $case2) { $failed++ }

if ($failed -gt 0) {
    Write-Host "冒烟测试失败：$failed 项" -ForegroundColor Red
    exit 1
}
Write-Host '冒烟测试通过：demo 主窗 + 迷你模式均正常截图并退出。' -ForegroundColor Green
exit 0
